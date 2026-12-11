"""Start a verification replay without discarding the prior local checklist."""
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from .checklist import ROUTES, accepted_progress_matches
from .retries import clear_retry_after_success


REPLAY_ACCOUNT_COUNT = 9
CHECKLIST_SHADOW_REASON = 'A post-tree story option mentions shadow'
PAUSE_SUBJECTS = {'Dragonkind automation paused', 'Dragonkind protected choice is still paused'}


def release_saved_checklist_shadows(state, accounts):
    """Archive the owner's acknowledged checklist pauses once on the Blue handoff."""
    if 'released_checklist_shadows' in state:
        return False
    released_at = datetime.now().astimezone()
    archive = {}
    for account in accounts:
        record = state['accounts'].get(account, {})
        if (record.get('status') != 'paused' or record.get('reason') != CHECKLIST_SHADOW_REASON
                or record.get('pause_kind') in ('manual', 'unexpected_options')):
            continue

        saved = {'status': record['status'], 'reason': record['reason']}
        for field in ('pause_scope', 'pause_kind', 'protected_reminder_at', 'tree_checkpoint_checks',
                      'tree_checkpoint_observation', 'tree_checkpoint_screenshot', 'tree_checkpoint_screenshot_error',
                      'notification_details'):
            if field in record:
                saved[field] = record.pop(field)
        if record.get('last_error_screenshot'):
            saved['last_error_screenshot'] = record['last_error_screenshot']

        old_notices = []
        pending = []
        for notice in record.get('error_outbox', []):
            if notice.get('subject') in PAUSE_SUBJECTS and CHECKLIST_SHADOW_REASON in notice.get('body', ''):
                old_notices.append(notice)
            else:
                pending.append(notice)
        if old_notices:
            saved['error_outbox'] = old_notices
            record['error_outbox'] = pending
        if pending:
            record.update(notification_pending=True, notification_retry_at=min(notice['retry_at'] for notice in pending))
        elif record.get('notification_subject', 'Dragonkind automation paused') in PAUSE_SUBJECTS:
            for field in ('notification_pending', 'notification_retry_at', 'notification_urgent',
                          'notification_deferred', 'notification_subject', 'notification_body'):
                if field in record:
                    saved[field] = record.pop(field)

        clear_retry_after_success(record)
        record.update(status='cooldown' if record.get('next_run', 0) > released_at.timestamp() else 'pending', step=0)
        archive[account] = saved

    state['released_checklist_shadows'] = {'released_at': released_at.isoformat(), 'accounts': archive}
    return True


def begin_replay(state, accounts):
    """Initialize the shared row once for the nine-account deployment."""
    replay = state.get('checklist_replay')
    if replay is not None:
        if len(accounts) != len(replay['accounts']) or set(accounts) != set(replay['accounts']):
            raise RuntimeError('The active verification replay requires its original nine configured accounts')
        return False
    if len(accounts) != REPLAY_ACCOUNT_COUNT:
        return False
    if len(set(accounts)) != REPLAY_ACCOUNT_COUNT:
        raise RuntimeError('Verification requires nine different accounts')
    prior_progress = {}
    for account in accounts:
        record = state['accounts'].setdefault(account, {})
        old = {key: record.pop(key) for key in ('checklist_completed', 'checklist_attempt') if key in record}
        if old:
            prior_progress[account] = old
    state['checklist_replay'] = {
        'id': uuid4().hex, 'row': 0, 'accounts': list(accounts),
        'started_at': datetime.now().astimezone().isoformat(),
        'prior_progress': prior_progress,
    }
    return True


def replay_route(replay):
    """The verified row, or the original guarded route after the checklist."""
    return ROUTES[replay['row']] if replay['row'] < len(ROUTES) else ROUTES[0]


def attempt_matches_replay(attempt, replay, plan):
    return (attempt is not None and attempt.get('replay_id') == replay['id']
            and tuple(attempt['route']) == plan
            and accepted_progress_matches(plan, attempt['accepted']))


def valid_earlier_story(attempt):
    return (attempt is not None and bool(attempt.get('id'))
            and tuple(attempt.get('route', ())) in ROUTES
            and (attempt.get('entry_confirmed') or bool(attempt.get('accepted')))
            and isinstance(attempt.get('accepted'), list)
            and accepted_progress_matches(tuple(attempt['route']), attempt['accepted']))


def continuing_earlier_story(attempt, replay):
    return valid_earlier_story(attempt) and attempt.get('handoff_for_replay') == replay['id']


def resume_archived_story(record, replay, account):
    """Adopt the saved, pre-replay attempt once, after seeing Continue your story."""
    if (replay['row'] != 0 or record.get('handoff_checked_for_replay') == replay['id']
            or record.get('checklist_attempt') or record.get('checklist_completed')):
        return None
    started = replay.get('started_at')
    if started:
        started_at = datetime.fromisoformat(started).timestamp()
        for key in ('cooldown_confirmation', 'last_cooldown_confirmation'):
            evidence = record.get(key, {})
            if evidence.get('confirmed_at_epoch', 0) >= started_at:
                return None
    saved = replay.get('prior_progress', {}).get(account, {}).get('checklist_attempt')
    if not valid_earlier_story(saved) or saved.get('replay_id') == replay['id']:
        return None
    attempt = deepcopy(saved)
    attempt['handoff_for_replay'] = replay['id']
    record['handoff_checked_for_replay'] = replay['id']
    record['checklist_attempt'] = attempt
    return attempt
