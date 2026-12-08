"""Persist a route failure until the owner authorizes the next attempt."""
from secrets import token_hex

from .checklist import alternatives, reviewable_choices, route_key
from .core import StoryPositionError


REMINDER_SECONDS = 3600


class ChoiceReviewRequired(StoryPositionError):
    def __init__(self, error, attempt, stage, options):
        super().__init__(str(error))
        self.attempt = attempt
        self.stage = stage
        self.options = options


def new_review(state, account, reason, details, choice):
    replay = state['checklist_replay']
    review = {'token': token_hex(16), 'account': account, 'reason': reason,
              'details': details, 'replay_id': replay['id'], 'row': replay['row'],
              'options': [], 'allowed': [], 'next_email_at': 0}
    if choice:
        attempt = choice.attempt
        review.update(attempt_id=attempt['id'], route=attempt['route'], stage=choice.stage,
                      options=choice.options,
                      allowed=reviewable_choices(choice.stage, attempt['route'], choice.options))
    return review


def review_body(review):
    lines = [f"Account: {review['account']}", f"Error: {review['reason']}",
             'Waiting for your reply before attempting another account.']
    if review.get('stage'):
        stage, route = review['stage'], review['route']
        options = alternatives(stage, route)
        if isinstance(options[0], tuple):
            options = tuple(group[0] for group in options)
        lines.extend(('', f'Expected route: {route_key(route)}', f'Expected stage: {stage}',
                      f'Expected action: {" / ".join(options)}', 'Options on the page:'))
        lines.extend(f'{i}. {label}' + ('' if i in review['allowed'] else ' (unavailable for approval)')
                     for i, label in enumerate(review['options'], 1))
    if review['details']:
        lines.extend(('', review['details']))
    if review['allowed']:
        lines.extend(('', 'Which option matches the expected action? Reply with CHOOSE followed by its number '
                      '(for example, CHOOSE 2) on the first line.'))
    lines.extend(('', 'Reply RETRY on the first line if the issue has been fixed and the page should be checked again.'))
    return '\n'.join(lines)
