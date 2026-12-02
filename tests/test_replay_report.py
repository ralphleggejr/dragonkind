import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from dragonbot.checklist import ROUTES, alternatives, route_key, stages
from dragonbot.core import load_state, save_state
from dragonbot.replay import begin_replay, resume_archived_story
from dragonbot.replay_report import finish_verified_row, verified_row_credit


REPLAY = 'current-replay'
PLAN = ROUTES[0]
ROUTE = route_key(PLAN)
RECIPIENT = 'rljr.code@gmail.com'
NOW = 1796200000
ACCOUNTS = tuple(f'account{i}@example.com' for i in range(1, 10))


def replay_credit(attempt_id, ending='twin_greens'):
    accepted = []
    for stage in stages(PLAN):
        options = alternatives(stage, PLAN)
        if stage in ('sighting', 'bullies', 'fork'):
            options = options[0]
        elif stage in ('post_tree', 'tree_encounter'):
            options = options[ending == 'spicy_tree_red']
        accepted.append({'stage': stage, 'label': options[0]})
    return {'replay_id': REPLAY, 'attempt_id': attempt_id, 'accepted': accepted,
            'ending': ending, 'cooldown_confirmation': {
                'source': 'site_countdown', 'context': 'after_recorded_ending',
                'confirmed_at': '2026-12-02T06:00:00-07:00', 'observed_deadline': 1796220000}}


class ReplayReport(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.state = {
            'checklist_replay': {'id': REPLAY, 'row': 0, 'accounts': list(ACCOUNTS)},
            'accounts': {
                account: {'checklist_completed': {ROUTE: replay_credit(account)}}
                for account in ACCOUNTS
            },
        }
        self.notify = Mock()

    def report(self, now=NOW):
        return finish_verified_row(self.state, self.path, self.notify, RECIPIENT, 60, now)

    def test_reports_every_account_and_opens_next_row_after_sending(self):
        first, second = ACCOUNTS[:2]
        self.state['accounts'][second]['checklist_completed'][ROUTE] = replay_credit(
            second, 'spicy_tree_red')

        def confirm_pending_saved_before_send(*args, **kwargs):
            replay = load_state(self.path)['checklist_replay']
            self.assertEqual(replay['row'], 0)
            self.assertEqual(replay['report_retry_at'], NOW + 60)

        self.notify.side_effect = confirm_pending_saved_before_send
        self.assertTrue(self.report())
        replay = load_state(self.path)['checklist_replay']
        self.assertEqual(replay['row'], 1)
        self.assertNotIn('report_retry_at', replay)
        self.notify.assert_called_once()
        subject, body = self.notify.call_args.args
        self.assertIn('row 1 of 20', subject)
        self.assertIn(ROUTE, subject)
        self.assertIn('All 9 required accounts verified.', body)
        self.assertEqual(self.notify.call_args.kwargs, {'recipient': RECIPIENT})
        for value in (first, second, 'Assessment (Pause to assess', 'Initial direction (Head east',
                      'Cadet choice (Engage the smaller cadet)', 'Verified tree ending (twin greens)',
                      'Verified tree ending (red below the tree)', 'Cooldown verified', 'site countdown'):
            self.assertIn(value, body)
        self.assertFalse(self.report())
        self.notify.assert_called_once()

    def test_failed_delivery_retries_after_deadline_without_advancing(self):
        self.notify.side_effect = OSError('SMTP unavailable')
        self.assertFalse(self.report())
        self.state = load_state(self.path)
        replay = self.state['checklist_replay']
        self.assertEqual(replay['row'], 0)
        self.assertEqual(replay['report_retry_at'], NOW + 60)
        self.assertFalse(self.report(NOW + 59))
        self.notify.assert_called_once()
        self.notify.side_effect = None
        self.assertTrue(self.report(NOW + 60))
        self.assertEqual(self.notify.call_count, 2)
        self.assertEqual(load_state(self.path)['checklist_replay']['row'], 1)

    def test_incomplete_stale_or_duplicate_credit_blocks_report(self):
        first, second = ACCOUNTS[:2]
        del self.state['accounts'][second]
        self.assertFalse(self.report())
        credits = self.state['accounts'][second] = {'checklist_completed': {ROUTE: replay_credit(first)}}
        self.assertFalse(self.report())
        credits['checklist_completed'][ROUTE].update(attempt_id=second, replay_id='earlier-replay')
        self.assertFalse(self.report())
        self.notify.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_row_credit_rejects_wrong_choices_and_invalid_cooldown_evidence(self):
        for failure in ('opposite direction', 'missing assessment', 'wrong branch',
                        'no site evidence', 'cooldown predates confirmation', 'cooldown-only login'):
            with self.subTest(failure=failure):
                credit = replay_credit('attempt')
                evidence = credit['cooldown_confirmation']
                if failure == 'opposite direction':
                    credit['accepted'][1]['label'] = 'Head west toward the scent'
                elif failure == 'missing assessment':
                    credit['accepted'] = [entry for entry in credit['accepted'] if entry['stage'] != 'assess']
                elif failure == 'wrong branch':
                    credit['ending'] = 'spicy_tree_red'
                elif failure == 'no site evidence':
                    evidence['source'] = 'local_schedule'
                elif failure == 'cooldown predates confirmation':
                    evidence['observed_deadline'] = 1
                else:
                    evidence['context'] = 'already_cooling_on_login'
                record = {'checklist_completed': {ROUTE: credit}}
                self.assertIsNone(verified_row_credit(record, PLAN, REPLAY))

    def test_accepts_visible_site_panel_when_ending_transition_was_recorded(self):
        credit = replay_credit('attempt')
        credit['cooldown_confirmation'].update(
            source='visible_panel_conservative_fallback', context='already_cooling_on_login',
            ending_transition_confirmed=True)
        record = {'checklist_completed': {ROUTE: credit}}
        self.assertIs(verified_row_credit(record, PLAN, REPLAY), credit)


    def test_initial_replay_archives_once_and_preserves_deadlines_and_pauses(self):
        first = ACCOUNTS[0]
        prior_credit = replay_credit(first)
        prior_attempt = {'id': 'old-attempt', 'route': ['one', 'east', 'smaller']}
        account_record = {'status': 'paused', 'pause_scope': 'account', 'next_run': NOW + 60,
                          'retry_at': NOW + 120, 'checklist_completed': {ROUTE: prior_credit},
                          'checklist_attempt': prior_attempt}
        state = {'accounts': {first: account_record}}
        self.assertTrue(begin_replay(state, ACCOUNTS))
        replay = state['checklist_replay']
        self.assertEqual(replay['row'], 0)
        self.assertEqual(replay['prior_progress'][first], {
            'checklist_completed': {ROUTE: prior_credit}, 'checklist_attempt': prior_attempt})
        self.assertEqual(account_record, {'status': 'paused', 'pause_scope': 'account',
                                         'next_run': NOW + 60, 'retry_at': NOW + 120})
        self.assertFalse(begin_replay(state, ACCOUNTS))
        self.assertIs(state['checklist_replay'], replay)

    def test_scheduler_runs_only_unverified_accounts_until_ninth_credit_and_report(self):
        from dragonbot.__main__ import run_scheduler

        first, last = ACCOUNTS[0], ACCOUNTS[-1]
        self.state['accounts'][last] = {}
        save_state(self.path, self.state)
        events = []

        def run_account(_playwright, _route, state, account, headless):
            row = state['checklist_replay']['row']
            events.append(('run', account, row))
            if row == 1:
                raise KeyboardInterrupt
            state['accounts'][account].update(
                status='cooldown', next_run=NOW + 60,
                checklist_completed={ROUTE: replay_credit(account)})

        def send_report(subject, body, recipient):
            events.append(('email', recipient, load_state(self.path)['checklist_replay']['row']))
            self.assertIn(last, body)

        with patch('dragonbot.__main__.STATE', self.path), \
             patch('dragonbot.__main__.configuration', return_value={'accounts': list(ACCOUNTS)}), \
             patch('dragonbot.__main__.time.time', return_value=NOW), \
             patch('dragonbot.__main__.time.sleep', side_effect=KeyboardInterrupt), \
             patch('playwright.sync_api.sync_playwright'), \
             patch('dragonbot.__main__.run_account', side_effect=run_account), \
             patch('dragonbot.__main__.notify', side_effect=send_report):
            with self.assertRaises(KeyboardInterrupt):
                run_scheduler()
        self.assertEqual(events, [('run', last, 0), ('email', RECIPIENT, 0), ('run', first, 1)])
        self.assertEqual(load_state(self.path)['checklist_replay']['row'], 1)


    def test_cooldown_confirmed_after_replay_start_retires_the_archived_story(self):
        from dragonbot.checklist import accept_choice, start_attempt

        account = ACCOUNTS[0]
        attempt = start_attempt({})
        accept_choice(attempt, 'company', 'Enter the valley alone')
        replay = self.state['checklist_replay']
        replay.update(started_at='2026-12-02T00:00:00+00:00',
                      prior_progress={account: {'checklist_attempt': attempt}})
        record = {'last_cooldown_confirmation': {'confirmed_at_epoch': 1796220000}}
        self.assertIsNone(resume_archived_story(record, replay, account))
        self.assertNotIn('checklist_attempt', record)
