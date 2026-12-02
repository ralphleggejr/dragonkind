"""Start a verification replay without discarding the prior local checklist."""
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
