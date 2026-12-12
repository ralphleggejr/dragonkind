import unittest

from dragonbot.core import StoryPositionError
from dragonbot.review import ChoiceReviewRequired, new_review, review_body, review_scope


ACCOUNT = 'reader@example.test'
REASON = 'Route option requires review'
STATE = {'blue_round': {'id': 'round-1'}, 'checklist_replay': {'id': 'replay-1', 'row': 0}}


def bond_choice(attempt):
    return ChoiceReviewRequired(StoryPositionError(REASON), attempt, 'brown_dragon_chase',
                                ['Mount the Brown’s tail', 'Shout at it to stop'],
                                expected=('Mount the Brown’s tail',), allowed=[1])


class ReviewTargetTests(unittest.TestCase):
    def test_brown_review_keeps_attempt_menu_and_round_binding(self):
        choice = bond_choice({'id': 'attempt-1', 'target': 'brown'})
        review = new_review(STATE, ACCOUNT, REASON, None, choice, 300, blue_mode=True)

        self.assertEqual(review_scope(STATE, True), {'blue_round_id': 'round-1'})
        self.assertEqual(review['blue_round_id'], 'round-1')
        self.assertEqual(review['attempt_id'], 'attempt-1')
        self.assertEqual(review['stage'], choice.stage)
        self.assertEqual(review['options'], choice.options)
        self.assertEqual(review['allowed'], [1])
        self.assertEqual(review['target'], 'brown')
        body = review_body(review)
        self.assertIn('Expected route: Brown Dragon', body)
        self.assertIn('Reply with CHOOSE', body)

    def test_generic_brown_failure_includes_the_caller_selected_target(self):
        review = new_review(STATE, ACCOUNT, REASON, None, None, 300, blue_mode=True, target='brown')

        self.assertEqual(review['target'], 'brown')
        self.assertIn('Bond target is Brown Dragon.', review_body(review))
        self.assertIn('Reply RETRY', review_body(review))

    def test_legacy_blue_review_defaults_to_blue(self):
        choice = bond_choice({'id': 'attempt-1'})
        review = new_review(STATE, ACCOUNT, REASON, None, choice, 300, blue_mode=True)

        self.assertEqual(review.pop('target'), 'blue')
        self.assertIn('Expected route: Blue Dragon', review_body(review))

    def test_checklist_handoff_prefers_the_saved_checklist_route_in_the_body(self):
        choice = ChoiceReviewRequired(StoryPositionError(REASON),
                                      {'id': 'attempt-1', 'route': ['alone', 'east', 'smaller']},
                                      'scream', ['Investigate the scream', 'Ignore the scream'])
        review = new_review(STATE, ACCOUNT, REASON, None, choice, 300, blue_mode=True, target='brown')

        self.assertEqual(review['replay_id'], 'replay-1')
        self.assertIn('Expected route: alone/east/smaller', review_body(review))
