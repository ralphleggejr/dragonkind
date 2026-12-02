"""Start a verification replay without discarding the prior local checklist."""
from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from .checklist import ROUTES, accepted_progress_matches


REPLAY_ACCOUNT_COUNT = 9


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
