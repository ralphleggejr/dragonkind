"""Track Blue Dragon rounds and report their verified outcomes."""
from datetime import datetime
from uuid import uuid4

from .core import save_state
from .replay_report import cooldown_dates


OUTCOME_LINES = {
    'blue_bond': ('x', 'Bonded with Blue'),
    'orange_death': (' ', 'Died at the Orange dragon'),
    'died': (' ', 'Died before bonding'),
}
GUIDE_SOURCES = {'guide': 'PDF guide', 'openai': 'OpenAI'}


def _new_blue_round(number, accounts):
    return {'id': uuid4().hex, 'number': number, 'accounts': list(accounts), 'results': {}}


def begin_blue_round(state, accounts):
    """Start the Blue rotation once and retain its configured account roster."""
    accounts = list(accounts)
    if not accounts or len(accounts) != len(set(accounts)):
        raise RuntimeError('Blue Dragon rounds require distinct configured accounts')
    current = state.get('blue_round')
    if current is not None:
        original = set(current['accounts']).union(state.get('blue_bonds', {}))
        if set(accounts) != original:
            raise RuntimeError('Blue Dragon rounds require their original configured accounts')
        return False
    state['blue_round'] = _new_blue_round(1, accounts)
    return True


def blue_pending_accounts(state):
    """Return unfinished participants in the current round's account order."""
    current = state.get('blue_round')
    if current is None:
        return []
    bonds = state.get('blue_bonds', {})
    return [account for account in current['accounts']
            if account not in current['results'] and account not in bonds]


def _verified_blue_result(result):
    if not isinstance(result, dict):
        return False
    outcome = result.get('outcome')
    attempt_id = result.get('attempt_id')
    evidence = result.get('evidence')
    if (not isinstance(outcome, str) or outcome not in OUTCOME_LINES
            or not isinstance(attempt_id, str) or not attempt_id.strip() or not isinstance(evidence, dict)):
        return False
    if outcome == 'blue_bond':
        bond_text = evidence.get('bond_text')
        confirmed_at = evidence.get('confirmed_at')
        if not isinstance(bond_text, str) or not bond_text.strip() or not isinstance(confirmed_at, str):
            return False
        try:
            confirmed = datetime.fromisoformat(confirmed_at.replace('Z', '+00:00'))
        except ValueError:
            return False
        return confirmed.tzinfo is not None
    return (evidence.get('death_screen_seen') is True and isinstance(evidence.get('source'), str)
            and cooldown_dates(evidence) is not None)


def record_blue_result(state, account, outcome, attempt_id, evidence):
    """Record a verified bond or a death with confirmed cooldown for this round."""
    current = state.get('blue_round')
    if current is None or account not in blue_pending_accounts(state):
        return False
    result = {'outcome': outcome, 'attempt_id': attempt_id, 'evidence': evidence}
    if not _verified_blue_result(result) or any(
            attempt_id == saved['attempt_id'] for saved in current['results'].values()):
        return False
    result['evidence'] = evidence.copy()
    current['results'][account] = result
    return True


def record_blue_guide_event(state, account, stage, source, status, label=None):
    """Keep each distinct choice lookup for the current Blue round report."""
    if account not in blue_pending_accounts(state) or not isinstance(stage, str) or not stage.strip():
        return False
    if not isinstance(source, str) or source not in GUIDE_SOURCES or status not in ('selected', 'unresolved'):
        return False
    event = {'account': account, 'stage': ' '.join(stage.split()), 'source': source, 'status': status}
    if status == 'selected':
        if not isinstance(label, str) or not label.strip():
            return False
        event['label'] = ' '.join(label.split())
    elif label is not None:
        return False
    events = state['blue_round'].setdefault('guide_events', [])
    if event in events:
        return False
    events.append(event)
    return True


def finish_blue_round(state, path, notify, recipient, retry_seconds, now):
    """Send one report for a complete round, then open the round for remaining accounts."""
    current = state.get('blue_round')
    if current is None or current.get('report_retry_at', 0) > now:
        return False
    accounts = current['accounts']
    results = current['results']
    if not accounts or set(results) != set(accounts) or not all(map(_verified_blue_result, results.values())):
        return False
    if len({result['attempt_id'] for result in results.values()}) != len(accounts):
        return False

    number = current['number']
    successes = [account for account in accounts if results[account]['outcome'] == 'blue_bond']
    title = f'Dragonkind Blue Dragon round {number} checklist'
    lines = [f'{len(successes)} of {len(accounts)} accounts bonded with Blue.', '']
    for account in accounts:
        mark, label = OUTCOME_LINES[results[account]['outcome']]
        lines.append(f'[{mark}] {account} — {label}')
    if current.get('guide_events'):
        lines.extend(('', 'Choice lookups'))
        for event in current['guide_events']:
            source = GUIDE_SOURCES[event['source']]
            stage = event['stage'].replace('_', ' ')
            action = (f'Used {source} to select “{event["label"]}”.' if event['status'] == 'selected'
                      else f'{source} could not verify a choice.')
            lines.append(f'- {event["account"]} — {stage} — {action}')

    current['report_retry_at'] = now + retry_seconds
    save_state(path, state)
    try:
        notify(title, '\n'.join(lines), recipient=recipient)
    except Exception as error:
        print(f'Blue Dragon round {number} report failed ({type(error).__name__}). It will be retried.', flush=True)
        return False

    current.pop('report_retry_at')
    state.setdefault('blue_round_history', []).append(current)
    bonds = state.setdefault('blue_bonds', {})
    for account in successes:
        bonds[account] = {'round_id': current['id'], **results[account]}
    state['blue_round'] = _new_blue_round(number + 1, [account for account in accounts if account not in bonds])
    save_state(path, state)
    print(f'Blue Dragon round {number} report sent. {len(successes)} of {len(accounts)} bonded with Blue.', flush=True)
    return True
