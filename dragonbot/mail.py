import imaplib
import os
import re
import smtplib
import ssl
import time
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from .core import DEFAULT_CODE_REGEX, extract_code
from .checkpoint_images import MAX_TOTAL_BYTES, ScreenshotEvidenceError, read_checkpoint_png
from pathlib import Path


MAILBOX_LIST_PATTERN = re.compile(rb'^\(([^)]*)\) (?:NIL|"(?:\\.|[^"\\])*") (.+)$', re.IGNORECASE)


def sent_mailbox(client):
    status, entries = client.list()
    if status != 'OK':
        raise RuntimeError('Cannot list mailboxes for review replies')
    for entry in entries:
        description = entry[0] if isinstance(entry, tuple) else entry
        match = MAILBOX_LIST_PATTERN.fullmatch(description) if description else None
        if match is not None and br'\sent' in match[1].lower().split():
            if isinstance(entry, tuple):
                return b'"' + entry[1].replace(b'\\', b'\\\\').replace(b'"', b'\\"') + b'"'
            return match[2]
    raise RuntimeError('Cannot find the Sent mailbox for review replies')


class InboxConnection:
    def __init__(self, *, sent=False, credentials=None):
        self.sent = sent
        self.credentials = credentials
        self.client = self.connect(sent=sent, credentials=credentials)
        try:
            self.uid_validity = self.validity(self.client)
        except Exception:
            self.discard(self.client)
            raise

    @staticmethod
    def discard(client):
        try:
            client.shutdown()
        except Exception:
            pass

    @classmethod
    def connect(cls, *, sent=False, credentials=None):
        client = imaplib.IMAP4_SSL(
            'imap.gmail.com' if credentials else os.environ.get('IMAP_HOST', 'imap.gmail.com'),
            ssl_context=ssl.create_default_context() if sent else None,
            timeout=30,
        )
        try:
            client.login(*(credentials or (os.environ['MAIL_USER'], os.environ['MAIL_PASSWORD'])))
            mailbox = sent_mailbox(client) if sent else 'INBOX'
            status, _ = client.select(mailbox, readonly=True)
            if status != 'OK':
                folder = 'Sent mailbox for review replies' if sent else 'verification inbox'
                raise RuntimeError(f'Cannot select {folder}')
            return client
        except Exception:
            cls.discard(client)
            raise

    @staticmethod
    def validity(client):
        _, data = client.response('UIDVALIDITY')
        return data[0] if data and isinstance(data[0], (bytes, str)) else None

    def reconnect(self):
        self.discard(self.client)
        replacement = self.connect(sent=self.sent, credentials=self.credentials)
        try:
            valid = self.uid_validity is not None and self.validity(replacement) == self.uid_validity
        except Exception:
            self.discard(replacement)
            raise
        if not valid:
            self.discard(replacement)
            raise RuntimeError('Inbox UID validity changed; a fresh code request is required')
        self.client = replacement

    def __getattr__(self, name):
        return getattr(self.client, name)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        try:
            self.client.logout()
        except (imaplib.IMAP4.error, OSError):
            self.discard(self.client)


def inbox(*, sent=False, credentials=None):
    return InboxConnection(sent=sent, credentials=credentials)


def highwater(client):
    status, data = client.uid('search', None, 'ALL')
    if status != 'OK':
        raise RuntimeError('Cannot read inbox UIDs')
    return max((int(x) for x in data[0].split()), default=0)


def wait_code(client, after, account):
    pattern = os.environ.get('MFA_CODE_REGEX') or DEFAULT_CODE_REGEX
    if re.compile(pattern).groups != 1:
        raise RuntimeError('MFA_CODE_REGEX must contain exactly one capture group')
    deadline = time.monotonic() + int(os.environ.get('MFA_TIMEOUT_SECONDS', '600'))
    reconnects = 0
    while time.monotonic() < deadline:
        try:
            client.noop()
            status, data = client.uid('search', None, f'UID {after + 1}:*')
            if status != 'OK':
                raise RuntimeError('Inbox search failed')
            for uid in data[0].split():
                if int(uid) <= after:
                    continue
                status, parts = client.uid('fetch', uid, '(BODY.PEEK[])')
                if status != 'OK':
                    raise RuntimeError('Inbox fetch failed')
                raw = next(item[1] for item in parts if isinstance(item, tuple))
                message = BytesParser(policy=policy.default).parsebytes(raw)
                code = extract_code(message, account, os.environ['MFA_ORIGINAL_SENDER'], pattern)
                if code:
                    return code
        except (imaplib.IMAP4.abort, ConnectionError, OSError):
            if reconnects >= 3 or time.monotonic() >= deadline:
                raise RuntimeError('Verification inbox connection dropped repeatedly') from None
            reconnects += 1
            print(f'Verification inbox disconnected; reconnecting ({reconnects}/3).', flush=True)
            client.reconnect()
            continue
        time.sleep(5)
    raise RuntimeError('Timed out waiting for a matching forwarded verification email')


def notify(subject, body, recipient=None, attachments=None, attachment_root=None, message_id=None, *, credentials=None):
    sender, password = credentials or (os.environ['MAIL_USER'], os.environ['MAIL_PASSWORD'])
    message = EmailMessage()
    message['From'] = sender
    message['To'] = recipient or os.environ.get('NOTIFY_TO', 'rljr.code@gmail.com')
    message['Subject'] = subject
    if message_id is not None:
        message['Message-ID'] = message_id
    message.set_content(body)
    total = 0
    root = Path(attachment_root) if attachment_root is not None else Path('data/checkpoint-screenshots')
    for attachment in attachments or []:
        data = read_checkpoint_png(attachment, root)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise ScreenshotEvidenceError('Checkpoint images exceed the total email attachment size limit')
        message.add_attachment(data, maintype='image', subtype='png', filename=attachment['name'])
    host = 'smtp.gmail.com' if credentials else os.environ.get('SMTP_HOST', 'smtp.gmail.com')
    with smtplib.SMTP(host, 587, timeout=30) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(sender, password)
        server.send_message(message)
