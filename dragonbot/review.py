"""Persist a route failure for an email reply or a timed retry."""
from secrets import token_hex

from .checklist import alternatives, fingerprint, reviewable_choices, route_key, sighting_guidance
from .core import StoryPositionError


REMINDER_SECONDS = 3600


class ChoiceReviewRequired(StoryPositionError):
    def __init__(self, error, attempt, stage, options, *, expected=None, allowed=None):
        super().__init__(str(error))
        self.attempt = attempt
        self.stage = stage
        self.options = options
        self.expected = expected
        self.allowed = allowed


def review_key(blue_mode):
    return 'blue_review' if blue_mode else 'route_review'


def review_scope(state, blue_mode):
    if blue_mode:
        current = state.get('blue_round')
        return {'blue_round_id': current['id']} if current else {}
    current = state.get('checklist_replay')
    return {'replay_id': current['id'], 'row': current['row']} if current else {}


def new_review(state, account, reason, details, choice, retry_at, blue_mode=False, *, target=None, observed_options=()):
    review = {'token': token_hex(16), 'account': account, 'reason': reason,
              'details': details, **review_scope(state, blue_mode),
              'options': [], 'allowed': [], 'next_email_at': 0, 'retry_without_reply_at': retry_at}
    if blue_mode:
        attempt = choice.attempt if choice else state.get('accounts', {}).get(account, {}).get('blue_attempt') or {}
        review['target'] = target or attempt.get('target', 'blue')
        review['incident'] = {'attempt_id': attempt.get('id'), 'stage': choice.stage if choice else attempt.get('stage'),
                              'options': sorted(fingerprint(choice.options if choice else observed_options))}
    if choice:
        attempt = choice.attempt
        review.update(attempt_id=attempt['id'], stage=choice.stage, options=choice.options)
        if choice.expected is not None:
            review.update(expected=choice.expected, allowed=choice.allowed)
        else:
            # A saved checklist story can finish during the transition to Blue mode.
            review.update(review_scope(state, False))
            review.update(route=attempt['route'], allowed=reviewable_choices(choice.stage, attempt['route'], choice.options))
    return review


def same_blue_review(previous, current):
    if not previous or 'incident' not in previous:
        return False
    fields = ('account', 'blue_round_id', 'reason', 'target', 'incident', 'replay_id', 'row', 'route')
    if any(previous.get(field) != current.get(field) for field in fields):
        return False
    return (tuple(previous.get('expected', ())) == tuple(current.get('expected', ()))
            and _allowed_labels(previous) == _allowed_labels(current))


def _allowed_labels(review):
    return sorted(fingerprint(review['options'][index - 1] for index in review['allowed']))


def renew_review_mail(review):
    """Issue a new mail challenge after the Sent mailbox's UID generation changes."""
    review.update(token=token_hex(16), next_email_at=0)
    review.pop('notice_count', None)
    review.pop('reply_cursor', None)


def review_body(review):
    lines = [f"Account: {review['account']}", f"Error: {review['reason']}",
             'The runner will retry this account in one hour if you do not reply. Site cooldowns still apply.']
    target_name = 'Brown Dragon' if review.get('target') == 'brown' else 'Blue Dragon'
    if review.get('stage'):
        stage, route = review['stage'], review.get('route')
        options = review['expected'] if 'expected' in review else alternatives(stage, route)
        if options and isinstance(options[0], tuple):
            options = tuple(group[0] for group in options)
        name = route_key(route) if route else target_name
        lines.extend(('', f'Expected route: {name}', f'Expected stage: {stage}',
                      f'Expected action: {" / ".join(options)}', 'Options on the page:'))
        guidance = sighting_guidance(route, review['options']) if route and stage == 'sighting' else ()
        for index, label in enumerate(review['options'], 1):
            outcome = guidance[index - 1].get('outcome') if guidance else None
            suffix = f' — Guide: {outcome}' if outcome else ''
            if index not in review['allowed']:
                suffix += ' (unavailable for approval)'
            lines.append(f'{index}. {label}{suffix}')
    elif 'blue_round_id' in review:
        lines.extend(('', f'Bond target is {target_name}.'))
    if review['details']:
        lines.extend(('', review['details']))
    if review['allowed']:
        lines.extend(('', 'Which option matches the expected action? Reply with CHOOSE followed by its number '
                      '(for example, CHOOSE 2) on the first line.'))
    lines.extend(('', 'Reply RETRY on the first line if the issue has been fixed and the page should be checked again.'))
    return '\n'.join(lines)
