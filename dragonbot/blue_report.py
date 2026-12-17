"""Track Blue Dragon rounds and report their verified outcomes."""
from datetime import datetime
from uuid import uuid4

from .core import save_state
from .replay_report import cooldown_dates
from .retries import clear_retry_after_success, protected_pause


OUTCOME_LINES = {
    'blue_bond': ('x', 'Bonded with Blue'),
    'brown_bond': ('x', 'Bonded with Brown'),
    'orange_death': (' ', 'Died at the Orange dragon'),
    'died': (' ', 'Died before bonding'),
}
BOND_COLORS = {'blue_bond': 'blue', 'brown_bond': 'brown'}
BLUE_BOND_GOAL = 2
BROWN_BOND_GOAL = 1
GUIDE_SOURCES = {'guide': 'PDF guide', 'openai': 'OpenAI'}


def _new_blue_round(number, accounts):
    return {'id': uuid4().hex, 'number': number, 'accounts': list(accounts), 'results': {}}


def _retired_accounts(state):
    return set(state.get('blue_bonds', {})).union(state.get('brown_bonds', {}), state.get('manual_blue_bonds', {}))


def _retire_manual_blue(state, account):
    """Archive an owner's completed attempt separately from browser-confirmed results."""
    current = state['blue_round']
    record = state['accounts'].setdefault(account, {})
    archive = {'recorded_at': datetime.now().astimezone().isoformat(), 'round_id': current['id']}
    if account in current['accounts']:
        current['accounts'].remove(account)
    if account in current['results']:
        archive['prior_result'] = current['results'].pop(account)
    if current.get('guide_events'):
        events = current['guide_events']
        archive['guide_events'] = [event for event in events if event['account'] == account]
        current['guide_events'] = [event for event in events if event['account'] != account]
    if 'blue_attempt' in record:
        archive['prior_attempt'] = record.pop('blue_attempt')
    if state.get('blue_review', {}).get('account') == account:
        state.pop('blue_review')
    if not protected_pause(record):
        clear_retry_after_success(record)
        record.update(status='blue_bonded', step=0)
    state.setdefault('manual_blue_bonds', {})[account] = archive


def begin_blue_round(state, accounts, *, manual_blue_bonds=()):
    """Keep the saved roster intact except for explicitly confirmed manual bonds."""
    accounts = list(accounts)
    if not accounts or len(accounts) != len(set(accounts)):
        raise RuntimeError('Blue Dragon rounds require distinct configured accounts')
    previous = set(state.get('manual_blue_bonds', {}))
    manual = previous.union(manual_blue_bonds)
    if manual.intersection(accounts):
        raise RuntimeError('Manually bonded accounts cannot be active Blue accounts')
    current = state.get('blue_round')
    if current is not None:
        original = set(current['accounts']) | _retired_accounts(state)
        if set(accounts) != original - manual:
            raise RuntimeError('Blue Dragon rounds require their original configured accounts')
    else:
        state['blue_round'] = _new_blue_round(1, accounts)
    for account in manual - previous:
        _retire_manual_blue(state, account)
    return current is None or manual != previous


def blue_pending_accounts(state):
    """Return unfinished participants in the current round's account order."""
    current = state.get('blue_round')
    if current is None:
        return []
    bonds = _retired_accounts(state)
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
    if outcome in BOND_COLORS:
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


def _bonded_accounts(state, color):
    saved = state.get(f'{color}_bonds', {})
    current = (state.get('blue_round') or {}).get('results', {})
    bonded = {account for records in (saved, current) for account, result in records.items()
              if _verified_blue_result(result) and result['outcome'] == f'{color}_bond'}
    if color == 'blue':
        bonded.update(state.get('manual_blue_bonds', {}))
    return bonded


def blue_target(state, account):
    """Assign Brown after two other accounts have confirmed Blue bonds."""
    blue_bonds = _bonded_accounts(state, 'blue') - {account}
    return 'brown' if len(blue_bonds) >= BLUE_BOND_GOAL else 'blue'


def record_blue_result(state, account, outcome, attempt_id, evidence, *, target=None):
    """Record a verified bond or death, honoring an already committed route target."""
    current = state.get('blue_round')
    if current is None or account not in blue_pending_accounts(state):
        return False
    result = {'outcome': outcome, 'attempt_id': attempt_id, 'evidence': evidence}
    if not _verified_blue_result(result) or any(
            attempt_id == saved['attempt_id'] for saved in current['results'].values()):
        return False
    color = BOND_COLORS.get(outcome)
    if color and color != (target if target is not None else blue_target(state, account)):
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
    title = f'Dragonkind Blue Dragon round {number} checklist'
    blue_count = min(len(_bonded_accounts(state, 'blue')), BLUE_BOND_GOAL)
    brown_count = min(len(_bonded_accounts(state, 'brown')), BROWN_BOND_GOAL)
    progress = f'Goal progress — Blue {blue_count}/{BLUE_BOND_GOAL}, Brown {brown_count}/{BROWN_BOND_GOAL}.'
    lines = [progress, '']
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
    for account, result in results.items():
        color = BOND_COLORS.get(result['outcome'])
        if color:
            state.setdefault(f'{color}_bonds', {})[account] = {'round_id': current['id'], **result}
    retired = _retired_accounts(state)
    state['blue_round'] = _new_blue_round(number + 1, [account for account in accounts if account not in retired])
    save_state(path, state)
    print(f'Blue Dragon round {number} report sent. {progress}', flush=True)
    return True
