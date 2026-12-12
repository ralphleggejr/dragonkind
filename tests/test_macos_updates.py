import os
import subprocess
import tempfile
import time
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import MagicMock, patch

from dragonbot.__main__ import run_scheduler, wait_for_reply_with_browser
from dragonbot.core import load_state, save_state
from dragonbot.mail import inbox, notify
from dragonbot.macos_updates import (DRAIN_LEASE_SECONDS, PULL, SENDER, SERVICE, STATE_NAME, _is_update_reply,
                                    _message_id, _subject, check_for_email_update, update_requested)
from dragonbot.runtime import state_lock


def reply(token, *, sender=SENDER, recipient=SENDER, command='UPDATE', parent=None):
    message = EmailMessage()
    message['From'] = sender
    message['To'] = recipient
    message['Subject'] = 'Re: ' + _subject(token)
    message['In-Reply-To'] = parent or _message_id(token)
    message.set_content(command + '\n\n> Text quoted from the invitation.')
    return message.as_bytes()


class MacUpdates(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='Dragonkind Mac ')
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.runner = self.project / 'data/state.json'
        self.path = self.runner.with_name(STATE_NAME)
        self.password = 'test-app-password'
        self.client = MagicMock(uid_validity=b'27')
        self.client.__enter__.return_value = self.client
        for name, replacement in (('inbox', self.client), ('notify', None), ('_run', None)):
            mock = patch(f'dragonbot.macos_updates.{name}', return_value=replacement)
            setattr(self, 'commands' if name == '_run' else name, mock.start())
            self.addCleanup(mock.stop)

    def check(self):
        check_for_email_update(self.project, self.password)

    def test_exact_reply_checks_sender_recipient_parent_and_plain_command(self):
        token = 'a' * 32
        self.assertTrue(_is_update_reply(reply(token), token))
        for kwargs in (
            {'sender': 'rljr.code@gmail.com'}, {'recipient': 'other@example.com'},
            {'parent': '<older-notice@example.com>'}, {'command': '> UPDATE'},
            {'command': 'UPDATE && hostname'}, {'command': 'git pull --ff-only origin main'},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertFalse(_is_update_reply(reply(token, **kwargs), token))
        self.assertFalse(_is_update_reply(reply(token), 'b' * 32))

    def test_mail_transport_uses_the_update_account_even_with_other_runner_credentials(self):
        credentials = (SENDER, self.password)
        settings = {'MAIL_USER': 'rljr.code@gmail.com', 'MAIL_PASSWORD': 'runner-password',
                    'IMAP_HOST': 'other.example.com', 'SMTP_HOST': 'other.example.com'}
        with patch.dict(os.environ, settings), patch('dragonbot.mail.imaplib.IMAP4_SSL') as imap, \
             patch('dragonbot.mail.smtplib.SMTP') as smtp, \
             patch('dragonbot.mail.sent_mailbox', return_value='[Gmail]/Sent Mail'):
            imap.return_value.select.return_value = ('OK', [])
            imap.return_value.response.return_value = ('UIDVALIDITY', [b'27'])
            with inbox(sent=True, credentials=credentials):
                pass
            notify('Mac update', 'Reply with UPDATE.', recipient=SENDER, credentials=credentials)
        smtp_session = smtp.return_value.__enter__.return_value
        self.assertEqual(imap.call_args.args, ('imap.gmail.com',))
        self.assertEqual(smtp.call_args.args, ('smtp.gmail.com', 587))
        imap.return_value.login.assert_called_once_with(*credentials)
        imap.return_value.select.assert_called_once_with('[Gmail]/Sent Mail', readonly=True)
        smtp_session.login.assert_called_once_with(*credentials)
        message = smtp_session.send_message.call_args.args[0]
        self.assertEqual(message['From'], SENDER)
        self.assertEqual(message['To'], SENDER)

    def test_update_waits_for_runner_then_executes_fixed_sequence_and_sends_result(self):
        self.client.uid.return_value = ('OK', [b'2 9'])
        self.check()
        token = load_state(self.path)['challenge']['token']
        self.inbox.assert_called_once_with(sent=True, credentials=(SENDER, self.password))
        self.assertEqual(self.notify.call_args.kwargs['recipient'], SENDER)
        self.assertEqual(self.notify.call_args.kwargs['credentials'], (SENDER, self.password))

        self.client.uid.return_value = ('OK', [b'9'])
        self.check()
        self.assertFalse(update_requested(self.runner))
        self.client.uid.side_effect = [('OK', [b'9 10 11']), ('OK', [(b'11', reply(token, sender='rljr.code@gmail.com'))]),
                                       ('OK', [(b'10', reply(token))])]
        self.check()
        self.assertTrue(update_requested(self.runner))
        self.commands.assert_not_called()
        save_state(self.runner, {'accounts': {'a': {'status': 'cooldown', 'next_run': 42}}})
        original = self.runner.read_bytes()
        with state_lock(self.runner):
            self.check()
        self.commands.assert_not_called()

        def command_result(project, command):
            if command == (*SERVICE, 'start'):
                self.assertFalse(update_requested(self.runner))
                with state_lock(self.runner):
                    pass  # Fast-starting runner can already acquire its lock.
            stdout = ('state = running\npid = 123\n' if command == (*SERVICE, 'status') else
                      'aabbccd' if command[-1] == 'HEAD' else '')
            return subprocess.CompletedProcess(command, 0, stdout, '')

        self.commands.side_effect = command_result
        self.client.uid.side_effect = None
        self.client.uid.return_value = ('OK', [b'9 10 11'])
        self.check()
        self.assertEqual([call.args[1] for call in self.commands.call_args_list], [PULL, (*SERVICE, 'stop'),
            (*SERVICE, 'start'), (*SERVICE, 'status'), ('/usr/bin/git', 'rev-parse', '--short', 'HEAD')])
        self.assertEqual(self.runner.read_bytes(), original)
        self.assertIn('aabbccd', self.notify.call_args.args[1])
        self.assertIn('state = running', self.notify.call_args.args[1])
        self.assertNotEqual(load_state(self.path)['challenge']['token'], token)

    def test_pull_failure_skips_stop_restores_runner_and_retries_only_email(self):
        save_state(self.path, {'phase': 'draining'})
        self.commands.side_effect = [subprocess.CompletedProcess(PULL, 1, '', 'do not email this'),
                                subprocess.CompletedProcess(SERVICE, 0, '', ''),
                                subprocess.CompletedProcess(SERVICE, 0, 'state = running', ''),
                                subprocess.CompletedProcess(PULL, 0, 'abcabcd', '')]
        self.client.uid.return_value = ('OK', [b''])
        self.notify.side_effect = OSError
        with self.assertRaises(OSError):
            self.check()
        self.assertEqual([call.args[1] for call in self.commands.call_args_list][:3],
                         [PULL, (*SERVICE, 'start'), (*SERVICE, 'status')])
        self.assertIn('Git pull failed', self.notify.call_args.args[1])
        self.assertNotIn('do not email this', self.notify.call_args.args[1])
        first_message_id = self.notify.call_args.kwargs['message_id']
        self.commands.reset_mock()
        self.notify.side_effect = None
        self.check()
        self.commands.assert_not_called()
        self.assertEqual(self.notify.call_args.kwargs['message_id'], first_message_id)

    def test_sent_uid_validity_change_creates_new_invitation(self):
        self.client.uid.return_value = ('OK', [b'1'])
        self.check()
        token = load_state(self.path)['challenge']['token']
        self.client.uid_validity = b'28'
        self.check()
        self.assertNotEqual(load_state(self.path)['challenge']['token'], token)
        self.assertFalse(update_requested(self.runner))

    def test_expired_drain_signal_allows_a_local_restart(self):
        save_state(self.path, {'phase': 'draining', 'drain_checked_at': time.time() - DRAIN_LEASE_SECONDS - 1})
        self.assertFalse(update_requested(self.runner))

    def test_transient_service_start_failure_preserves_restart_request_without_pulling_again(self):
        save_state(self.path, {'phase': 'starting', 'failure': ''})
        self.client.uid.return_value = ('OK', [b''])
        self.commands.side_effect = [subprocess.CompletedProcess(SERVICE, 1, '', ''),
                                     subprocess.CompletedProcess(SERVICE, 0, '', ''),
                                     subprocess.CompletedProcess(SERVICE, 0, 'state = running\npid = 123', ''),
                                     subprocess.CompletedProcess(PULL, 0, 'abcabcd', '')]
        self.check()
        self.assertEqual(load_state(self.path)['phase'], 'starting')
        self.notify.assert_not_called()
        self.check()
        self.assertEqual([call.args[1] for call in self.commands.call_args_list][:3],
                         [(*SERVICE, 'start'), (*SERVICE, 'start'), (*SERVICE, 'status')])
        self.assertIn('state = running', self.notify.call_args.args[1])

    def test_scheduler_finishes_current_account_before_draining(self):
        accounts = ['first@example.com', 'second@example.com']
        played = []

        def play_one(_engine, _route, state, account, **_settings):
            played.append(account)
            state['accounts'][account] = {'status': 'cooldown', 'next_run': 3600}
            save_state(self.path, {'phase': 'draining', 'drain_checked_at': time.time()})

        with patch('dragonbot.__main__.STATE', self.runner), \
             patch('dragonbot.__main__.configuration', return_value={'accounts': accounts, 'blue_mode': True}), \
             patch('playwright.sync_api.sync_playwright') as engine, \
             patch('dragonbot.__main__.run_account', side_effect=play_one), \
             patch('dragonbot.__main__.time.sleep', side_effect=AssertionError('should drain before sleeping')):
            run_scheduler()
        self.assertEqual(played, accounts[:1])
        engine.return_value.__exit__.assert_called_once()
        self.assertEqual(load_state(self.runner)['accounts'][accounts[0]]['next_run'], 3600)

    def test_open_review_is_left_saved_when_the_runner_drains(self):
        save_state(self.path, {'phase': 'draining', 'drain_checked_at': time.time()})
        page = MagicMock()
        page.is_closed.return_value = False
        account = 'first@example.com'
        review = {'account': account, 'stage': 'red_valley_bonding', 'expected': ['Is not your dragon, leave']}
        state = {'blue_review': review}
        with patch('dragonbot.__main__.STATE', self.runner), patch('dragonbot.__main__.poll_route_review') as poll, \
             patch('dragonbot.__main__.story_control_snapshot', return_value=[]), \
             patch('dragonbot.__main__.blue_menu_snapshot') as inspect_menu:
            self.assertFalse(wait_for_reply_with_browser(page, {'blue_mode': True}, state, account))
        self.assertEqual(state['blue_review'], review)
        poll.assert_not_called()
        inspect_menu.assert_called_once()
        page.remove_listener.assert_called_once()
