import os
import ssl
import unittest
from email.message import EmailMessage
from unittest.mock import MagicMock, call, patch

from dragonbot.mail import notify
from dragonbot.review_mail import MAX_REPLY_MESSAGES, ReviewMailboxChanged, read_review_reply, review_message_id


TOKEN = 'ab' * 16
SENDER = 'owner@example.com'
SUBJECT = f'[Dragonkind review {TOKEN}]'
MESSAGE_ID = f'<dragonkind-review-{TOKEN}-1@dragonkind.local>'


def reply(body, sender='Owner <Owner@example.com>', recipient=SENDER,
          subject=f'Re: {SUBJECT}', in_reply_to=MESSAGE_ID, subtype='plain'):
    message = EmailMessage()
    message['From'] = sender
    message['To'] = recipient
    message['Subject'] = subject
    if in_reply_to is not None:
        message['In-Reply-To'] = in_reply_to
    message.set_content(body, subtype=subtype)
    return message.as_bytes()


class ReviewMailTests(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client.list.return_value = ('OK', [br'(\HasNoChildren) "/" "INBOX"',
                                                br'(\HasNoChildren \Sent) "/" "[Gmail]/Sent Mail"'])
        self.client.select.return_value = ('OK', [b'4'])
        self.client.response.return_value = ('UIDVALIDITY', [b'123'])
        settings = patch.dict(os.environ, {'MAIL_USER': SENDER, 'MAIL_PASSWORD': 'test'})
        connection = patch('dragonbot.mail.imaplib.IMAP4_SSL', return_value=self.client)
        self.addCleanup(settings.stop)
        self.addCleanup(connection.stop)
        settings.start()
        self.connection = connection.start()

    def messages(self, *messages):
        by_uid = {str(index).encode(): message for index, message in enumerate(messages, start=1)}

        def respond(command, *args):
            if command == 'search':
                return 'OK', [b' '.join(by_uid)]
            return 'OK', [(b'BODY[]', by_uid[args[0]])]

        self.client.uid.side_effect = respond

    def test_uses_readonly_sent_mail_and_returns_newest_valid_reply(self):
        self.messages(reply('RETRY'), reply('\n\nchoose 2\n\n> Account: account@example.com'), reply('Thanks'))

        self.assertEqual(read_review_reply(TOKEN, SENDER, 3, 1), 2)
        tls = self.connection.call_args.kwargs['ssl_context']
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
        self.client.select.assert_called_once_with(b'"[Gmail]/Sent Mail"', readonly=True)
        self.assertEqual(self.client.uid.call_args_list, [
            call('search', None, 'SUBJECT', f'"{TOKEN}"'),
            call('fetch', b'3', '(BODY.PEEK[])'),
            call('fetch', b'2', '(BODY.PEEK[])'),
        ])
        self.client.logout.assert_called_once()

    def test_cursor_skips_accepted_and_earlier_replies_but_accepts_a_new_reply(self):
        self.messages(reply('RETRY'), reply('CHOOSE 2'), reply('Thanks'))
        command, cursor = read_review_reply(TOKEN, SENDER, 3, 1, with_cursor=True)
        self.assertEqual(command, 2)
        self.assertEqual(cursor, {'uid_validity': '123', 'uid': 2})

        self.client.uid.reset_mock()
        self.assertIsNone(read_review_reply(TOKEN, SENDER, 3, 1, after=cursor, with_cursor=True))
        self.assertEqual(self.client.uid.call_args_list, [
            call('search', None, 'UID', '3:*', 'SUBJECT', f'"{TOKEN}"'),
            call('fetch', b'3', '(BODY.PEEK[])'),
        ])

        self.messages(reply('RETRY'), reply('CHOOSE 2'), reply('Thanks'), reply('RETRY'))
        self.assertEqual(read_review_reply(TOKEN, SENDER, 3, 1, after=cursor, with_cursor=True),
                         ('retry', {'uid_validity': '123', 'uid': 4}))

    def test_cursor_from_another_uid_generation_is_rejected_before_search(self):
        with self.assertRaises(ReviewMailboxChanged):
            read_review_reply(TOKEN, SENDER, 3, 1, after={'uid_validity': '122', 'uid': 5}, with_cursor=True)
        self.client.uid.assert_not_called()

    def test_ignores_wrong_author_wrong_subject_forward_and_quoted_commands(self):
        self.messages(
            reply('CHOOSE 1', sender='owner@example.com.evil.test'),
            reply('CHOOSE 1', sender='owner@example.com, someone@example.com'),
            reply('CHOOSE 1', recipient='someone@example.com'),
            reply('CHOOSE 1', subject=f'Re: [Dragonkind review {TOKEN}01]'),
            reply('CHOOSE 1', in_reply_to=None),
            reply('CHOOSE 1', in_reply_to=review_message_id('cd' * 16, 1)),
            reply('CHOOSE 1', subject=f'Fwd: {SUBJECT}'),
            reply('On Tuesday, the owner wrote:\n> CHOOSE 1'),
            reply('> CHOOSE 1'),
            reply('Account: account@example.com\n\nRETRY', subject=SUBJECT),
            reply('CHOOSE 1', subtype='html'),
        )

        self.assertIsNone(read_review_reply(TOKEN, SENDER, 3, 1))

    def test_ignores_out_of_range_reply_and_accepts_retry(self):
        self.messages(reply(' Retry '), reply('CHOOSE 0'), reply('CHOOSE 4'), reply('CHOOSE 9999999999999'))

        self.assertEqual(read_review_reply(TOKEN, SENDER, 3, 1), 'retry')
        self.assertEqual(read_review_reply(TOKEN, SENDER, 0, 1), 'retry')

    def test_accepts_a_reply_to_a_sent_reminder_only(self):
        self.messages(reply('CHOOSE 2', in_reply_to=review_message_id(TOKEN, 2)))

        self.assertIsNone(read_review_reply(TOKEN, SENDER, 3, 1))
        self.assertEqual(read_review_reply(TOKEN, SENDER, 3, 2), 2)

    def test_validates_token_before_opening_inbox(self):
        with self.assertRaisesRegex(ValueError, 'Invalid review token'):
            read_review_reply(f'{TOKEN}" ALL', SENDER, 3, 1)
        self.connection.assert_not_called()

    def test_rejects_a_reply_address_outside_the_authenticated_account(self):
        with self.assertRaisesRegex(ValueError, 'authenticated mail account'):
            read_review_reply(TOKEN, 'different@example.com', 3, 1)
        self.connection.assert_not_called()

    def test_does_not_fall_back_to_inbox_when_sent_is_missing(self):
        self.client.list.return_value = ('OK', [br'(\HasNoChildren) "/" "INBOX"'])

        with self.assertRaisesRegex(RuntimeError, 'find the Sent mailbox'):
            read_review_reply(TOKEN, SENDER, 3, 1)

        self.client.select.assert_not_called()
        self.client.uid.assert_not_called()
        self.client.shutdown.assert_called_once()

    def test_alert_carries_the_review_message_id_used_for_reply_matching(self):
        with patch('dragonbot.mail.smtplib.SMTP') as smtp:
            notify(SUBJECT, 'Choose a route option.', recipient=SENDER, message_id=review_message_id(TOKEN, 1))

        sent = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(sent['Message-ID'], MESSAGE_ID)

    def test_bounds_message_fetches(self):
        self.messages(reply('CHOOSE 1'), *[reply('No command')] * MAX_REPLY_MESSAGES)

        self.assertIsNone(read_review_reply(TOKEN, SENDER, 3, 1))
        self.assertEqual(self.client.uid.call_count, 1 + MAX_REPLY_MESSAGES)
