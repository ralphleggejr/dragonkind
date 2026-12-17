import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from dragonbot.blue_report import (
    begin_blue_round, blue_pending_accounts, blue_target, finish_blue_round,
    record_blue_guide_event, record_blue_result,
)
from dragonbot.core import load_state


ACCOUNTS = [f'account{i}@example.com' for i in range(1, 4)]
RECIPIENT = 'reports@example.com'
NOW = 1797000000
DEATH_EVIDENCE = {
    'source': 'site_countdown', 'context': 'after_confirmed_death', 'death_screen_seen': True,
    'confirmed_at': '2026-12-11T09:00:00-07:00', 'observed_deadline': 1797091200,
}
BOND_EVIDENCE = {'bond_text': 'Bonded with a Blue dragon', 'confirmed_at': '2026-12-11T16:00:00Z'}
BROWN_BOND_EVIDENCE = {**BOND_EVIDENCE, 'bond_text': 'Bonded with a Brown dragon'}


class BlueReport(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.state = {
            'checklist_replay': {'id': 'black-round', 'row': 3, 'accounts': ACCOUNTS.copy()},
            'accounts': {
                account: {'status': 'paused', 'checklist_completed': {'alone/east/smaller': {'ending': 'twin_greens'}}}
                for account in ACCOUNTS
            },
        }
        self.original = deepcopy(self.state)
        self.notify = Mock()
        self.assertTrue(begin_blue_round(self.state, ACCOUNTS))

    def result(self, account, outcome='died', *, target=None):
        evidence = {'blue_bond': BOND_EVIDENCE, 'brown_bond': BROWN_BOND_EVIDENCE}.get(outcome, DEATH_EVIDENCE)
        turn = self.state['blue_round']['number']
        return record_blue_result(self.state, account, outcome, f'{turn}/{account}', evidence, target=target)

    def report(self, now=NOW):
        return finish_blue_round(self.state, self.path, self.notify, RECIPIENT, 60, now)

    def test_start_preserves_roster_order_checklist_and_paused_accounts(self):
        current = self.state['blue_round']
        self.assertEqual(current['number'], 1)
        self.assertTrue(current['id'])
        self.assertEqual(blue_pending_accounts(self.state), ACCOUNTS)
        self.assertFalse(begin_blue_round(self.state, reversed(ACCOUNTS)))
        self.assertIs(self.state['blue_round'], current)
        with self.assertRaisesRegex(RuntimeError, 'original'):
            begin_blue_round(self.state, ACCOUNTS[:-1])
        with self.assertRaisesRegex(RuntimeError, 'distinct'):
            begin_blue_round(self.state, ACCOUNTS + [ACCOUNTS[0]])
        self.assertEqual(self.state['checklist_replay'], self.original['checklist_replay'])
        self.assertEqual(self.state['accounts'], self.original['accounts'])

    def test_emails_one_checklist_even_when_nobody_bonded(self):
        first, *others = ACCOUNTS
        for account in others:
            self.assertTrue(self.result(account))
        self.assertEqual(blue_pending_accounts(self.state), [first])
        self.assertFalse(self.report())
        self.notify.assert_not_called()
        self.assertTrue(self.result(first, 'orange_death'))
        self.assertTrue(self.report())
        subject, body = self.notify.call_args.args
        self.assertEqual(subject, 'Dragonkind Blue Dragon round 1 checklist')
        self.assertEqual(body.splitlines(), ['Goal progress — Blue 0/2, Brown 0/1.', '',
                                             f'[ ] {first} — Died at the Orange dragon',
                                             *(f'[ ] {account} — Died before bonding' for account in others)])
        self.assertEqual(self.notify.call_args.kwargs, {'recipient': RECIPIENT})
        self.assertEqual(self.state['blue_round']['number'], 2)
        self.assertEqual(blue_pending_accounts(self.state), ACCOUNTS)
        archive, = load_state(self.path)['blue_round_history']
        self.assertEqual(archive['number'], 1)
        self.assertEqual(archive['results'][first]['outcome'], 'orange_death')
        self.assertEqual(self.state['checklist_replay'], self.original['checklist_replay'])
        self.assertEqual(self.state['accounts'], self.original['accounts'])
        self.assertFalse(self.report())
        self.notify.assert_called_once()

    def test_manual_blue_counts_once_and_keeps_peer_progress_across_restarts(self):
        manual, first, second = ACCOUNTS
        self.assertTrue(self.result(first))
        current = self.state['blue_round']
        peer_result = deepcopy(current['results'][first])
        peer_review = {'account': second, 'blue_round_id': current['id']}
        self.state['blue_review'] = peer_review
        self.state['blue_round_history'] = [{'id': 'prior-round'}]
        self.assertTrue(begin_blue_round(self.state, [first, second], manual_blue_bonds=[manual]))
        self.assertFalse(begin_blue_round(self.state, [first, second], manual_blue_bonds=[manual]))
        self.assertEqual(self.state['blue_review'], peer_review)
        self.assertEqual(self.state['blue_round_history'], [{'id': 'prior-round'}])
        self.assertEqual(current['results'], {first: peer_result})
        self.assertEqual(blue_pending_accounts(self.state), [second])
        self.assertEqual(blue_target(self.state, second), 'blue')
        self.assertFalse(self.result(manual, 'blue_bond'))
        self.state.pop('blue_review')
        self.assertTrue(self.result(second))
        self.assertTrue(self.report())
        self.assertIn('Blue 1/2', self.notify.call_args.args[1])
        self.assertNotIn(manual, self.notify.call_args.args[1])
        self.state = load_state(self.path)
        self.assertFalse(begin_blue_round(self.state, [first, second], manual_blue_bonds=[manual]))
        self.assertEqual(blue_pending_accounts(self.state), [first, second])
        self.assertTrue(self.result(first, 'blue_bond'))
        self.assertEqual(blue_target(self.state, second), 'brown')
        self.assertTrue(self.result(second, 'brown_bond'))
        self.assertTrue(self.report())
        self.assertIn('Blue 2/2', self.notify.call_args.args[1])
        self.assertEqual(set(self.state['blue_bonds']), {first})
        self.assertFalse(begin_blue_round(self.state, [first, second], manual_blue_bonds=[manual]))
        self.assertEqual(blue_pending_accounts(self.state), [])

    def test_start_with_manual_blue_allows_only_the_named_roster_change(self):
        manual, first, second = ACCOUNTS
        before = deepcopy(self.state)
        with self.assertRaises(RuntimeError):
            begin_blue_round(self.state, [second], manual_blue_bonds=[manual])
        with self.assertRaises(RuntimeError):
            begin_blue_round(self.state, ACCOUNTS, manual_blue_bonds=[manual])
        self.assertEqual(self.state, before)
        state = {'accounts': {}}
        self.assertTrue(begin_blue_round(state, [first, second], manual_blue_bonds=[manual]))
        self.assertEqual(blue_pending_accounts(state), [first, second])
        self.assertEqual(blue_target(state, first), 'blue')
        self.assertTrue(record_blue_result(state, second, 'blue_bond', 'new', BOND_EVIDENCE))
        self.assertEqual(blue_target(state, first), 'brown')

    def test_failed_delivery_persists_results_and_retries_after_restart(self):
        event = {'account': ACCOUNTS[0], 'stage': 'meadow', 'source': 'openai', 'status': 'unresolved'}
        self.assertTrue(record_blue_guide_event(self.state, **event))
        for account in ACCOUNTS:
            self.assertTrue(self.result(account))
        current_id = self.state['blue_round']['id']

        def fail_delivery(*args, **kwargs):
            stored = load_state(self.path)['blue_round']
            self.assertEqual(stored['id'], current_id)
            self.assertEqual(stored['report_retry_at'], NOW + 60)
            self.assertEqual(set(stored['results']), set(ACCOUNTS))
            raise OSError('SMTP unavailable')

        self.notify.side_effect = fail_delivery
        self.assertFalse(self.report())
        self.state = load_state(self.path)
        self.assertFalse(begin_blue_round(self.state, ACCOUNTS))
        self.assertEqual(blue_pending_accounts(self.state), [])
        self.assertEqual(self.state['blue_round']['guide_events'], [event])
        self.assertFalse(self.report(now=NOW + 59))
        self.notify.assert_called_once()
        self.notify.side_effect = None
        self.assertTrue(self.report(now=NOW + 60))
        self.assertEqual(self.notify.call_count, 2)
        self.assertEqual(self.notify.call_args_list[0], self.notify.call_args_list[1])
        stored = load_state(self.path)
        self.assertEqual(stored['blue_round']['number'], 2)
        self.assertEqual(stored['blue_round_history'][0]['id'], current_id)
        self.assertEqual(stored['blue_round_history'][0]['guide_events'], [event])
        self.assertNotIn('report_retry_at', stored['blue_round_history'][0])

    def test_choice_lookups_include_verified_selections_and_unresolved_consultations(self):
        first, second = ACCOUNTS[:2]
        self.assertTrue(record_blue_guide_event(self.state, first, 'red_valley_bonding', 'guide',
                                               'selected', 'Leave the Red'))
        self.assertFalse(record_blue_guide_event(self.state, first, 'red_valley_bonding', 'guide',
                                                'selected', '  Leave the Red '))
        self.assertTrue(record_blue_guide_event(self.state, first, 'meadow', 'openai', 'unresolved'))
        self.assertFalse(record_blue_guide_event(self.state, first, 'meadow', 'openai', 'unresolved'))
        self.assertTrue(record_blue_guide_event(self.state, second, 'blue_dragon_mount', 'openai',
                                               'selected', 'Move slowly forward'))
        for account in ACCOUNTS:
            self.assertTrue(self.result(account))
        self.assertTrue(self.report())
        _, body = self.notify.call_args.args
        self.assertEqual(body.splitlines()[-5:], [
            '', 'Choice lookups',
            f'- {first} — red valley bonding — Used PDF guide to select “Leave the Red”.',
            f'- {first} — meadow — OpenAI could not verify a choice.',
            f'- {second} — blue dragon mount — Used OpenAI to select “Move slowly forward”.',
        ])
        stored = load_state(self.path)
        self.assertNotIn('guide_events', stored['blue_round'])
        self.assertEqual(len(stored['blue_round_history'][0]['guide_events']), 3)

    def test_guide_events_require_an_unfinished_participant_and_valid_evidence(self):
        first = ACCOUNTS[0]
        self.assertFalse(record_blue_guide_event(self.state, 'other@example.com', 'meadow', 'guide', 'unresolved'))
        self.assertFalse(record_blue_guide_event(self.state, first, 'meadow', 'email', 'unresolved'))
        self.assertFalse(record_blue_guide_event(self.state, first, 'meadow', 'openai', 'selected'))
        self.assertFalse(record_blue_guide_event(self.state, first, 'meadow', 'openai', 'unresolved', 'Guess'))
        self.assertTrue(self.result(first))
        self.assertFalse(record_blue_guide_event(self.state, first, 'meadow', 'openai', 'unresolved'))
        self.assertNotIn('guide_events', self.state['blue_round'])

    def test_confirmed_bonds_are_retired_even_without_cooldowns(self):
        first, second, third = ACCOUNTS
        current_id = self.state['blue_round']['id']
        self.assertTrue(self.result(first, 'blue_bond'))
        self.assertTrue(self.result(second))
        self.assertTrue(self.result(third))
        self.assertTrue(self.report())
        _, body = self.notify.call_args.args
        self.assertIn('Goal progress — Blue 1/2, Brown 0/1.', body)
        self.assertIn(f'[x] {first} — Bonded with Blue', body)
        self.state = load_state(self.path)
        self.assertFalse(begin_blue_round(self.state, ACCOUNTS))
        self.assertEqual(blue_pending_accounts(self.state), [second, third])
        bond = self.state['blue_bonds'][first]
        self.assertEqual(bond['round_id'], current_id)
        self.assertEqual(bond['evidence'], BOND_EVIDENCE)
        self.assertFalse(self.result(first))

        self.assertEqual(blue_target(self.state, third), 'blue')
        self.assertTrue(self.result(second, 'blue_bond'))
        self.assertEqual(blue_target(self.state, third), 'brown')
        self.assertTrue(self.result(third))
        self.assertTrue(self.report())
        self.state = load_state(self.path)
        self.assertFalse(begin_blue_round(self.state, ACCOUNTS))
        self.assertEqual(blue_pending_accounts(self.state), [third])
        self.assertEqual(blue_target(self.state, third), 'brown')

        self.assertTrue(self.result(third, 'brown_bond'))
        self.assertTrue(self.report())
        _, body = self.notify.call_args.args
        self.assertIn('Goal progress — Blue 2/2, Brown 1/1.', body)
        self.assertIn(f'[x] {third} — Bonded with Brown', body)
        self.state = load_state(self.path)
        self.assertFalse(begin_blue_round(self.state, ACCOUNTS))
        self.assertEqual(self.state['blue_round']['accounts'], [])
        self.assertEqual(blue_pending_accounts(self.state), [])
        self.assertEqual(set(self.state['blue_bonds']), {first, second})
        self.assertEqual(self.state['brown_bonds'][third]['evidence'], BROWN_BOND_EVIDENCE)
        self.assertFalse(self.report())
        self.assertEqual(self.notify.call_count, 3)

    def test_two_distinct_current_round_bonds_change_remaining_target(self):
        first, second, third = ACCOUNTS
        self.assertFalse(self.result(third, 'brown_bond'))
        self.assertTrue(self.result(first, 'blue_bond'))
        self.assertEqual(blue_target(self.state, third), 'blue')
        self.assertTrue(self.result(second, 'blue_bond'))
        self.assertEqual(blue_target(self.state, third), 'brown')
        self.assertFalse(self.result(third, 'blue_bond'))
        self.assertTrue(self.result(third, 'brown_bond'))
        self.notify.side_effect = OSError('SMTP unavailable')
        self.assertFalse(self.report())
        self.state = load_state(self.path)
        self.assertEqual(blue_pending_accounts(self.state), [])
        self.assertEqual(self.state['blue_round']['results'][third]['outcome'], 'brown_bond')
        self.notify.side_effect = None
        self.assertTrue(self.report(now=NOW + 60))
        self.assertEqual(set(self.state['blue_bonds']), {first, second})
        self.assertEqual(set(self.state['brown_bonds']), {third})

    def test_duplicate_account_credit_does_not_change_target(self):
        first, _, third = ACCOUNTS
        self.assertTrue(self.result(first, 'blue_bond'))
        result = self.state['blue_round']['results'][first]
        self.state['blue_bonds'] = {first: {'round_id': 'older-round', **result}}
        self.assertEqual(blue_target(self.state, third), 'blue')

    def test_saved_blue_route_can_finish_after_target_changes(self):
        first, second, third = ACCOUNTS
        self.assertTrue(self.result(first, 'blue_bond'))
        self.assertTrue(self.result(second, 'blue_bond'))
        self.assertEqual(blue_target(self.state, third), 'brown')
        self.assertFalse(self.result(third, 'blue_bond', target='brown'))
        self.assertTrue(self.result(third, 'blue_bond', target='blue'))
        self.assertTrue(self.report())
        self.assertIn('Goal progress — Blue 2/2, Brown 0/1.', self.notify.call_args.args[1])
        self.assertEqual(set(self.state['blue_bonds']), set(ACCOUNTS))
        self.assertEqual(self.state['blue_round']['accounts'], [])

    def test_unverified_death_missing_bond_and_duplicate_outcome_are_rejected(self):
        first, second = ACCOUNTS[:2]
        self.assertFalse(record_blue_result(self.state, first, 'died', 'death',
                                            {**DEATH_EVIDENCE, 'death_screen_seen': False}))
        self.assertFalse(record_blue_result(self.state, first, 'orange_death', 'death',
                                            {**DEATH_EVIDENCE, 'observed_deadline': 0}))
        self.assertFalse(record_blue_result(self.state, first, 'blue_bond', 'bond', DEATH_EVIDENCE))
        self.assertFalse(record_blue_result(self.state, first, 'blue_bond', 'bond',
                                            {**BOND_EVIDENCE, 'confirmed_at': '2026-12-11T16:00:00'}))
        self.assertEqual(blue_pending_accounts(self.state), ACCOUNTS)
        self.assertTrue(record_blue_result(self.state, first, 'died', 'death', DEATH_EVIDENCE))
        self.assertFalse(record_blue_result(self.state, second, 'died', 'death', DEATH_EVIDENCE))
        self.assertFalse(self.result(first, 'blue_bond'))
        self.assertEqual(self.state['blue_round']['results'][first]['outcome'], 'died')


if __name__ == '__main__':
    unittest.main()
