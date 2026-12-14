import os
import re
from email import policy
from email.errors import MessageError
from email.parser import BytesParser

from .mail import inbox


MAX_REPLY_MESSAGES = 20
TOKEN_PATTERN = re.compile(r'[0-9a-f]{24,128}')
CHOICE_PATTERN = re.compile(r'CHOOSE[ \t]+([1-9][0-9]*)', re.ASCII | re.IGNORECASE)


class ReviewMailboxChanged(RuntimeError):
    """Saved reply UIDs no longer identify messages in the Sent mailbox."""


def review_message_id(token, number):
    return f'<dragonkind-review-{token}-{number}@dragonkind.local>'


def _has_address(message, header, address):
    matches = message.get_all(header, [])
    if len(matches) != 1 or matches[0].defects:
        return False
    addresses = matches[0].addresses
    return len(addresses) == 1 and addresses[0].addr_spec.casefold() == address.casefold()


def _reply_command(raw, token, sender, option_count, notice_count):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if not _has_address(message, 'From', sender) or not _has_address(message, 'To', sender):
        return None

    subjects = message.get_all('Subject', [])
    marker = f'[Dragonkind review {token}]'
    if len(subjects) != 1 or not re.fullmatch(
        rf'(?:(?i:Re:)[ \t]*)?{re.escape(marker)}',
        str(subjects[0]).strip(),
    ):
        return None
    parent_ids = message.get_all('In-Reply-To', [])
    if len(parent_ids) != 1:
        return None
    parent = re.fullmatch(rf'<dragonkind-review-{token}-([1-9][0-9]{{0,8}})@dragonkind\.local>',
                         str(parent_ids[0]).strip())
    if parent is None or int(parent[1]) > notice_count:
        return None

    body = message.get_body(preferencelist=('plain',))
    if body is None:
        return None
    line = next((line.strip() for line in body.get_content().splitlines() if line.strip()), '')
    if line.upper() == 'RETRY':
        return 'retry'
    match = CHOICE_PATTERN.fullmatch(line)
    if match is None or len(match[1]) > len(str(option_count)):
        return None
    choice = int(match[1])
    return choice if choice <= option_count else None


def read_review_reply(token, sender, option_count, notice_count, *, after=None, with_cursor=False):
    """Read the newest valid self-addressed command from the authenticated Sent folder."""
    if not TOKEN_PATTERN.fullmatch(token):
        raise ValueError('Invalid review token')
    if sender.casefold() != os.environ['MAIL_USER'].casefold():
        raise ValueError('Review replies must use the authenticated mail account')
    with inbox(sent=True) as client:
        boundary = 0
        validity = None
        if with_cursor or after is not None:
            validity = client.uid_validity
            if isinstance(validity, bytes):
                validity = validity.decode('ascii')
            if not isinstance(validity, str) or not re.fullmatch(r'[0-9]+', validity):
                raise RuntimeError('Could not verify the review mailbox UID validity')
            if after is not None:
                if after['uid_validity'] != validity:
                    raise ReviewMailboxChanged('The review mailbox UID validity changed')
                boundary = after['uid']
        criteria = ('UID', f'{boundary + 1}:*') if boundary else ()
        status, matches = client.uid('search', None, *criteria, 'SUBJECT', f'"{token}"')
        if status != 'OK':
            raise RuntimeError('Review inbox search failed')
        uids = sorted((matches[0] or b'').split(), key=int, reverse=True) if matches else []
        for uid in (uid for uid in uids[:MAX_REPLY_MESSAGES] if int(uid) > boundary):
            status, parts = client.uid('fetch', uid, '(BODY.PEEK[])')
            if status != 'OK':
                raise RuntimeError('Review inbox fetch failed')
            raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
            if raw is not None:
                try:
                    command = _reply_command(raw, token, sender, option_count, notice_count)
                except (LookupError, MessageError, ValueError):
                    continue
                if command is not None:
                    return (command, {'uid_validity': validity, 'uid': int(uid)}) if with_cursor else command
    return None
