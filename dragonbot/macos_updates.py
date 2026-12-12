"""Allow one authenticated Gmail account to request the native Mac update."""
import os
import re
import secrets
import subprocess
import time
from email import policy
from email.errors import MessageError
from email.parser import BytesParser
from pathlib import Path

from dotenv import dotenv_values

from .core import load_state, save_state
from .mail import highwater, inbox, notify
from .review_mail import _has_address
from .runtime import AlreadyRunningError, state_lock


SENDER = 'rjl9.code@gmail.com'
LABEL = 'com.dragonkind.dragonbot.email-updates'
STATE_NAME = 'mac-email-update.json'
SERVICE = ('/bin/bash', 'scripts/service-mac.sh')
PULL = ('/usr/bin/git', 'pull', '--ff-only', 'origin', 'main')
MAX_REPLIES = 20
START_ATTEMPTS = 3
DRAIN_LEASE_SECONDS = 300


def update_agent_definition(project):
    return {
        'Label': LABEL,
        'ProgramArguments': [str(project / '.venv/bin/python'), '-u', '-m', 'dragonbot.macos_updates'],
        'WorkingDirectory': str(project),
        'RunAtLoad': True,
        'StartInterval': 60,
        'StandardOutPath': str(project / 'data/mac-email-update.log'),
        'StandardErrorPath': str(project / 'data/mac-email-update.log'),
    }


def update_password(project):
    return (dotenv_values(project / '.env', interpolate=False).get('UPDATE_MAIL_PASSWORD') or '').replace(' ', '').strip()


def update_requested(runner_state):
    path = Path(runner_state).with_name(STATE_NAME)
    if not path.exists():
        return False
    state = load_state(path)
    checked_at = state.get('drain_checked_at', 0)
    return state.get('phase') == 'draining' and checked_at + DRAIN_LEASE_SECONDS > time.time()


def _uid_validity(client):
    value = client.uid_validity
    if isinstance(value, bytes):
        value = value.decode('ascii')
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+', value):
        raise RuntimeError('Could not verify the Gmail Sent mailbox UID validity')
    return value


def _subject(token):
    return f'[Dragonkind update {token}]'


def _message_id(token):
    return f'<dragonkind-mac-update-{token}@dragonkind.local>'


def _is_update_reply(raw, token):
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        if message.defects or not all(_has_address(message, field, SENDER) for field in ('From', 'To')):
            return False
        parents = message.get_all('In-Reply-To', [])
        subjects = message.get_all('Subject', [])
        if (len(parents) != 1 or str(parents[0]).strip() != _message_id(token) or len(subjects) != 1
                or not re.fullmatch(rf'(?i:Re:)\s*{re.escape(_subject(token))}', str(subjects[0]).strip())):
            return False
        body = message.get_body(preferencelist=('plain',))
        if body is None or body.defects:
            return False
        first_line = next((line.strip() for line in body.get_content().splitlines() if line.strip()), '')
        return first_line == 'UPDATE'
    except (LookupError, MessageError, ValueError):
        return False


def _received_update(client, challenge):
    token = challenge['token']
    after = challenge['after_uid']
    if not re.fullmatch(r'[0-9a-f]{32}', token) or _uid_validity(client) != challenge['uid_validity']:
        return False
    status, data = client.uid('search', None, 'UID', f'{after + 1}:*', 'SUBJECT', f'"{token}"')
    if status != 'OK':
        raise RuntimeError('Could not search Gmail Sent for an update reply')
    newer = [uid for uid in (data[0] or b'').split() if int(uid) > after]
    for uid in sorted(newer, key=int, reverse=True)[:MAX_REPLIES]:
        status, parts = client.uid('fetch', uid, '(BODY.PEEK[])')
        if status != 'OK':
            raise RuntimeError('Could not fetch an update reply from Gmail Sent')
        raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
        if raw is not None and _is_update_reply(raw, token):
            return True
    return False


def _run(project, command):
    print(f'Running {" ".join(command)}', flush=True)
    environment = {key: value for key, value in os.environ.items() if key != 'UPDATE_MAIL_PASSWORD'}
    environment['GIT_TERMINAL_PROMPT'] = '0'
    try:
        return subprocess.run(command, cwd=project, env=environment, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(command, 1, '', '')


def _apply_update(project, runner_state, path, state):
    if state['phase'] == 'draining':
        try:
            with state_lock(runner_state):
                pull = _run(project, PULL)
                failure = ''
                if pull.returncode:
                    failure = f'Git pull failed (exit {pull.returncode}).'
                else:
                    stop = _run(project, (*SERVICE, 'stop'))
                    if stop.returncode:
                        failure = f'Service stop failed (exit {stop.returncode}).'
                state.update(phase='starting', failure=failure)
                save_state(path, state)
        except AlreadyRunningError:
            state['drain_checked_at'] = time.time()
            save_state(path, state)
            return None  # The runner still owns the browser or has yet to observe the request.

    confirmed = False
    start = _run(project, (*SERVICE, 'start'))
    if start.returncode:
        status_text = f'Service start failed (exit {start.returncode}).'
    else:
        status = _run(project, (*SERVICE, 'status'))
        if status.returncode:
            status_text = f'Service status failed (exit {status.returncode}).'
        else:
            lines = [line for line in status.stdout.splitlines()
                     if re.fullmatch(r'(?:state|pid|last exit code) = [a-z0-9 ()-]+', line)]
            service_state = lines[0] if lines else ''
            confirmed = service_state == 'state = running' or (
                service_state == 'state = not running' and 'last exit code = 0' in lines)
            status_text = '\n'.join(lines) if confirmed else 'Service start returned, but the runner is not running.'
    if not confirmed:
        state['start_attempts'] = state.get('start_attempts', 0) + 1
        if state['start_attempts'] < START_ATTEMPTS:
            print(f'{status_text} Retrying the restart on the next check.', flush=True)
            save_state(path, state)
            return None
    revision = _run(project, ('/usr/bin/git', 'rev-parse', '--short', 'HEAD')).stdout.strip()
    prefix = state['failure'] or 'Git pull completed.'
    if re.fullmatch(r'[0-9a-f]{7,40}', revision):
        prefix += f' Current build is {revision}.'
    return f'{prefix}\n{status_text}'


def check_for_email_update(project, password):
    runner_state = project / 'data/state.json'
    path = runner_state.with_name(STATE_NAME)
    credentials = (SENDER, password)
    state = load_state(path) if path.is_file() else {}
    if state.get('phase') in ('draining', 'starting'):
        report = _apply_update(project, runner_state, path, state)
        if report is None:
            return
        print(report, flush=True)
        state = {'report': report}
        save_state(path, state)

    if not password:
        print('Email update helper needs UPDATE_MAIL_PASSWORD in the local .env.', flush=True)
        return

    challenge = state.get('challenge')
    with inbox(sent=True, credentials=credentials) as client:
        if challenge is None or _uid_validity(client) != challenge['uid_validity']:
            challenge = {'token': secrets.token_hex(16), 'after_uid': highwater(client),
                         'uid_validity': _uid_validity(client)}
            state['challenge'] = challenge
            save_state(path, state)
        elif challenge.get('sent'):
            if _received_update(client, challenge):
                save_state(path, {'phase': 'draining', 'drain_checked_at': time.time()})
                print('Accepted an update reply. Waiting for the runner to close its browser.', flush=True)
            return

    token = challenge['token']
    report = state.get('report', 'Dragonkind email updates are ready.')
    notify(_subject(token), f'{report}\n\nTo update the Mac runner, reply with UPDATE on the first line.',
           recipient=SENDER, message_id=_message_id(token), credentials=credentials)
    challenge['sent'] = True
    save_state(path, state)


def main():
    project = Path(__file__).resolve().parent.parent
    password = update_password(project)
    try:
        with state_lock(project / 'data' / STATE_NAME, lock_name='mac-email-update.lock'):
            check_for_email_update(project, password)
    except AlreadyRunningError:
        return
    except Exception as error:
        print(f'Email update check failed ({type(error).__name__}). It will be checked again.', flush=True)


if __name__ == '__main__':
    main()
