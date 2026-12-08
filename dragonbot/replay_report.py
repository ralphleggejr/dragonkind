"""Verify and report the current replay row before opening the next one."""
from datetime import datetime, timezone

from .checklist import ROUTES, accepted_route_is_complete, recorded_tree_ending, route_key
from .core import save_state
from .replay import REPLAY_ACCOUNT_COUNT


COOLDOWN_SOURCES = {
    'site_countdown': 'site countdown',
    'visible_panel_conservative_fallback': 'visible site cooldown panel with a conservative deadline',
}
REPORT_CHOICES = {
    'company': 'Company',
    'departure': 'Companion departure',
    'direction': 'Initial direction',
    'assess': 'Assessment',
    'cadet': 'Cadet choice',
    'tree': 'Tree choice',
    'post_tree': 'Post-tree choice',
    'tree_encounter': 'Tree encounter',
}


def cooldown_dates(evidence):
    if not isinstance(evidence, dict) or evidence.get('source') not in COOLDOWN_SOURCES:
        return None
    context = evidence.get('context')
    if context == 'already_cooling_on_login':
        if evidence.get('ending_transition_confirmed') is not True:
            return None
    elif context not in ('after_recorded_ending', 'after_confirmed_death'):
        return None
    try:
        confirmed = datetime.fromisoformat(evidence['confirmed_at'].replace('Z', '+00:00'))
        deadline = datetime.fromtimestamp(evidence['observed_deadline'], timezone.utc)
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
        return None
    if confirmed.tzinfo is None or deadline <= confirmed:
        return None
    return confirmed, deadline


def verified_row_credit(record, plan, replay_id):
    """Return the current replay's credit only when its story evidence agrees."""
    plan = tuple(plan)
    if plan not in ROUTES or not isinstance(replay_id, str) or not replay_id:
        return None
    credit = record.get('checklist_completed', {}).get(route_key(plan))
    if not isinstance(credit, dict) or credit.get('replay_id') != replay_id:
        return None
    attempt_id = credit.get('attempt_id')
    accepted = credit.get('accepted')
    if not isinstance(attempt_id, str) or not attempt_id.strip() or not isinstance(accepted, list):
        return None
    if not all(isinstance(entry, dict) and isinstance(entry.get('label'), str) for entry in accepted):
        return None
    if not all('stage' in entry for entry in accepted):
        return None
    if not accepted_route_is_complete(plan, accepted):
        return None
    ending = recorded_tree_ending(accepted)
    if ending is None or credit.get('ending') != ending:
        return None
    if not cooldown_dates(credit.get('cooldown_confirmation')):
        return None
    return credit


def finish_verified_row(state, path, notify, recipient, retry_seconds, now):
    """Send the row report when every account has verified replay credit."""
    replay = state.get('checklist_replay')
    if not replay or replay.get('report_retry_at', 0) > now:
        return False
    row = replay['row']
    accounts = replay['accounts']
    if not 0 <= row < len(ROUTES) or len(accounts) != REPLAY_ACCOUNT_COUNT or len(set(accounts)) != REPLAY_ACCOUNT_COUNT:
        return False

    plan = ROUTES[row]
    credits = {}
    for account in accounts:
        record = state['accounts'].get(account, {})
        credit = verified_row_credit(record, plan, replay['id'])
        if credit is None:
            return False
        credits[account] = credit
    if len({credit['attempt_id'] for credit in credits.values()}) != len(accounts):
        return False

    route = route_key(plan)
    title = f'Dragonkind verified checklist row {row + 1} of {len(ROUTES)} ({route})'
    lines = [title, f'All {len(accounts)} required accounts verified.', f"Replay {replay['id']}"]
    for account, credit in credits.items():
        lines.extend(('', f"{account} (attempt {credit['attempt_id']})"))
        for entry in credit['accepted']:
            if entry['stage'] in REPORT_CHOICES:
                lines.append(f"  {REPORT_CHOICES[entry['stage']]} ({entry['label']})")
        ending = 'twin greens' if credit['ending'] == 'twin_greens' else 'red below the tree'
        lines.append(f'  Verified tree ending ({ending})')
        evidence = credit['cooldown_confirmation']
        confirmed, deadline = cooldown_dates(evidence)
        source = COOLDOWN_SOURCES[evidence['source']]
        lines.append(f'  Cooldown verified at {confirmed.isoformat()} ({source})')
        lines.append(f'  Cooldown deadline {deadline.isoformat()} (UTC)')

    # Store the retry deadline first so a crash during SMTP cannot open the next row.
    replay['report_retry_at'] = now + retry_seconds
    save_state(path, state)
    try:
        notify(title, '\n'.join(lines), recipient=recipient)
    except Exception as error:
        print(f'Checklist row {row + 1} report could not be sent ({type(error).__name__}). '
              'It will be retried.', flush=True)
        return False
    replay['row'] = row + 1
    replay.pop('report_retry_at', None)
    save_state(path, state)
    print(f'Checklist row {row + 1} ({route}) verified for all {len(accounts)} accounts. Report sent.', flush=True)
    return True
