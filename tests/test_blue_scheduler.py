import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from dragonbot.__main__ import REQUIRED, configuration, handle_account_failure, poll_route_review, run_scheduler
from dragonbot.blue_report import begin_blue_round, blue_target, record_blue_result
from dragonbot.core import load_state
from dragonbot.replay import CHECKLIST_SHADOW_REASON, release_saved_checklist_shadows
from dragonbot.retries import protected_pause
from dragonbot.review import new_review


BLUE_ACCOUNTS = ['10249southlawncir@gmail.com', 'ralphlegge.code@gmail.com', 'leggefamilyco@gmail.com']


class BlueSchedulerTests(unittest.TestCase):
    def test_saved_closed_orange_session_releases_rotation_and_preserves_deadlines(self):
        self.check_saved_session_retry('orange_result', 'orange_dragon_approach', 'Run. This was a mistake',
                                       'following the story route', 'story_diagnostic')

    def test_saved_post_login_closure_releases_rotation_and_preserves_deadlines(self):
        self.check_saved_session_retry('blue_dragon_watch_response', 'blue_dragon_advance_response',
                                       'Hold glare and watch', 'checking the story start or cooldown panel',
                                       'login_diagnostic')

    def check_saved_session_retry(self, stage, prior_stage, label, phase, diagnostic):
        waiting, closed, ready = BLUE_ACCOUNTS
        state = {'accounts': {waiting: {'status': 'cooldown', 'next_run': 5000},
                              ready: {'status': 'cooldown', 'next_run': 900}}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        reason = f'Failure while {phase} (TargetClosedError)'
        attempt = {'id': 'saved', 'round_id': state['blue_round']['id'], 'stage': stage,
                   'accepted': [{'stage': prior_stage, 'label': label}]}
        state['accounts'][closed] = {'status': 'retry_wait', 'reason': reason, 'blue_attempt': attempt,
                                     diagnostic: {'available': False}, 'retry_attempts': 1,
                                     'retry_at': 1300, 'next_run': 1500}
        state['blue_review'] = new_review(state, closed, reason, '', None, 4600, blue_mode=True)
        state['blue_review']['notice_count'] = 1
        played = []

        def run_one(engine, route, saved, account, headless):
            played.append(account)
            saved['accounts'][account].update(status='cooldown', next_run=6000)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': BLUE_ACCOUNTS, 'blue_mode': True}), \
                 patch('dragonbot.__main__.time.time', return_value=1400) as clock, \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=run_one), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None) as read_reply:
                with self.assertRaises(StopIteration):
                    run_scheduler()
                self.assertEqual(played, [ready])
                saved = load_state(path)
                self.assertNotIn('blue_review', saved)
                self.assertEqual(saved['accounts'][closed]['retry_at'], 1300)
                self.assertEqual(saved['accounts'][closed]['next_run'], 1500)
                self.assertEqual(saved['accounts'][closed]['blue_attempt']['accepted'], attempt['accepted'])
                self.assertEqual(saved['blue_round']['results'], {})
                clock.return_value = 1500
                with self.assertRaises(StopIteration):
                    run_scheduler()
                self.assertEqual(played, [ready, closed])
                read_reply.assert_not_called()

    def test_lost_session_during_unconfirmed_orange_submission_still_requires_review(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        attempt = {'id': 'orange', 'round_id': state['blue_round']['id'], 'stage': 'orange_dragon_approach',
                   'accepted': [], 'pending': {'stage': 'orange_dragon_approach', 'options': ['run', 'stay']}}
        state['accounts'][account] = {'blue_attempt': attempt, 'story_diagnostic': {'available': False}}
        with tempfile.TemporaryDirectory() as directory, patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.notify') as notify:
            handle_account_failure(state, account, 'Failure while following the story route (TargetClosedError)',
                                   blue_mode=True)
            notify.assert_called_once()
        self.assertEqual(state['blue_review']['account'], account)
        self.assertIn('pending', attempt)

    def test_post_login_retry_requires_a_lost_page_and_no_pending_submission(self):
        account = BLUE_ACCOUNTS[1]
        for error, diagnostic, pending in (
            ('TimeoutError', {'available': False}, False),
            ('TargetClosedError', {'path': '/rotunda'}, False),
            ('TargetClosedError', {'available': False}, True),
        ):
            with self.subTest(error=error, diagnostic=diagnostic, pending=pending):
                state = {'accounts': {}, 'global_pause': False}
                begin_blue_round(state, [account])
                attempt = {'id': 'saved', 'stage': 'blue_dragon_watch_response', 'round_id': state['blue_round']['id']}
                if pending:
                    attempt['pending'] = {'stage': attempt['stage'], 'options': ['speak first', 'do nothing']}
                state['accounts'][account] = {'blue_attempt': attempt, 'login_diagnostic': diagnostic}
                reason = f'Failure while checking the story start or cooldown panel ({error})'
                with patch('dragonbot.__main__.save_state'), patch('dragonbot.__main__.notify') as notify:
                    handle_account_failure(state, account, reason, blue_mode=True)
                notify.assert_called_once()
                self.assertEqual(state['blue_review']['reason'], reason)
                self.assertNotIn('post_login_session_retried', attempt)

    def test_restart_while_waiting_for_orange_death_keeps_the_normal_retry(self):
        account = BLUE_ACCOUNTS[2]
        state = {'accounts': {account: {'status': 'active'}}, 'global_pause': False}
        begin_blue_round(state, [account])
        state['accounts'][account]['blue_attempt'] = {
            'id': 'saved', 'round_id': state['blue_round']['id'], 'stage': 'orange_result',
            'accepted': [{'stage': 'orange_dragon_approach', 'label': 'Run. This was a mistake'}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': [account], 'blue_mode': True}), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None), \
                 patch('dragonbot.__main__.notify') as notify:
                with self.assertRaises(StopIteration):
                    run_scheduler()
            saved = load_state(path)
        notify.assert_not_called()
        self.assertNotIn('blue_review', saved)
        self.assertEqual(saved['accounts'][account]['retry_at'], 1300)
        self.assertEqual(saved['blue_round']['results'], {})

    def test_saved_red_first_sighting_retries_with_live_guide_wording(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        attempt = {'id': 'sighting-attempt', 'stage': 'first_sighting', 'round_id': round_id,
                   'accepted': [{'stage': 'alone_direction', 'label': 'Head toward the center of the forest'}]}
        record = {'status': 'retry_wait', 'next_run': 3000, 'retry_at': 4000, 'blue_attempt': attempt}
        review = {'account': account, 'attempt_id': attempt['id'], 'blue_round_id': round_id, 'target': 'blue',
                  'stage': 'first_sighting', 'expected': ['Lower eyes and hold still', 'Lower eyes in respect'],
                  'reason': ('Failure while following the story route '
                             '(ChoiceReviewRequired; Expected one Blue route option at first sighting, found 0)'),
                  'options': ['SHOW YOUR BRAVERY BY MEETING ITS GAZE', 'LOWER YOUR EYES IN RESPECT',
                              'HIDE BEHIND A TREE'],
                  'allowed': [], 'notice_count': 1, 'token': 'old-sighting', 'retry_without_reply_at': 4000}
        state['accounts'][account] = record
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.read_review_reply', return_value=None):
            poll_route_review(state, review, 1000)
        self.assertEqual(review['answer'], 'retry')
        self.assertEqual(record['retry_at'], 3000)

    def test_saved_orange_link_timeout_rechecks_once_and_respects_cooldown(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        reason = 'Failure while following the story route (TimeoutError)'
        round_id = state['blue_round']['id']
        attempt = {'id': 'orange', 'stage': 'orange_result', 'round_id': round_id,
                   'accepted': [{'stage': 'orange_dragon_approach', 'label': 'Run. This was a mistake'}]}
        rows = [{'tag': 'BUTTON', 'text': 'Continue', 'painted': False},
                {'tag': 'BUTTON', 'text': 'BACK', 'painted': True},
                {'tag': 'A', 'text': 'CONTINUE', 'painted': True}]
        record = {'status': 'retry_wait', 'next_run': 3000, 'reason': reason, 'blue_attempt': attempt,
                  'story_diagnostic': {'path': '/play', 'controls': rows}}
        review = {'account': account, 'blue_round_id': round_id, 'reason': reason,
                  'incident': {'attempt_id': 'orange', 'stage': 'orange_result'},
                  'options': [], 'allowed': [], 'notice_count': 1, 'token': 'old',
                  'retry_without_reply_at': 4000}
        state['accounts'][account] = record
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory, patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                patch('dragonbot.__main__.read_review_reply', return_value=None):
            rows[0]['painted'] = True
            poll_route_review(state, review, 1000)
            self.assertNotIn('answer', review)
            rows[0]['painted'] = False
            poll_route_review(state, review, 1000)
            self.assertEqual(review.pop('answer'), 'retry')
            self.assertEqual(record['retry_at'], 3000)
            poll_route_review(state, review, 1001)
            self.assertNotIn('answer', review)

    def test_legacy_entry_narrative_review_retries_once_after_verifying_saved_menu(self):
        account = BLUE_ACCOUNTS[0]
        reason = ('Failure while following the story route '
                  '(StoryPositionError; The documented narrative page changed before Continue)')
        labels = ['Enter the valley with two of your squadmates', 'Enter the valley alone',
                  'Enter the valley with one of your squadmates']
        continuation = {'tag': 'BUTTON', 'text': 'CONTINUE', 'painted': True}
        choices = [{'tag': 'LABEL', 'text': label, 'painted': False} for label in labels]
        diagnostic = {'path': '/play', 'controls': [continuation, *choices]}
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        attempt = {'id': 'entry-attempt', 'stage': 'enter_threshing', 'round_id': round_id, 'accepted': []}
        record = {'status': 'retry_wait', 'next_run': 3000, 'retry_at': 4000, 'reason': reason,
                  'blue_attempt': attempt, 'story_diagnostic': diagnostic}
        review = {'account': account, 'blue_round_id': round_id, 'target': 'blue', 'reason': reason,
                  'options': [], 'allowed': [], 'notice_count': 1, 'token': 'old-entry-review',
                  'retry_without_reply_at': 4000}
        state['accounts'][account] = record
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None):
                diagnostic['controls'].append({'tag': 'LABEL', 'text': 'Follow the Shadow', 'painted': False})
                poll_route_review(state, review, 1000)
                self.assertNotIn('answer', review)
                diagnostic['controls'].pop()
                choices[0]['painted'] = True
                poll_route_review(state, review, 1000)
                self.assertNotIn('answer', review)
                choices[0]['painted'] = False
                poll_route_review(state, review, 1000)
                saved = load_state(path)
                self.assertEqual(saved['blue_review']['answer'], 'retry')
                restored_record = saved['accounts'][account]
                self.assertEqual(restored_record['retry_at'], 3000)
                self.assertTrue(restored_record['blue_attempt']['entry_narrative_rechecked'])
                saved['blue_review'].pop('answer')
                poll_route_review(saved, saved['blue_review'], 1000)
                self.assertNotIn('answer', saved['blue_review'])

    def test_default_configuration_leaves_one_account_for_brown(self):
        settings = dict.fromkeys(REQUIRED, 'test')
        with patch.dict(os.environ, settings, clear=True):
            blue = configuration()
            self.assertTrue(blue['blue_mode'])
            self.assertEqual(blue['accounts'], BLUE_ACCOUNTS[2:])
            self.assertEqual(blue['manual_blue_bonds'], BLUE_ACCOUNTS[:2])
            self.assertEqual(len(blue['shadow_release_accounts']), 9)
            with patch.dict(os.environ, {'DRAGONKIND_MODE': 'checklist'}):
                checklist = configuration()
        self.assertNotIn('blue_mode', checklist)
        self.assertEqual(len(checklist['accounts']), 9)
        self.assertIn(BLUE_ACCOUNTS[0], checklist['accounts'])

    def test_upgrade_retires_manual_blue_before_rechecking_closed_login(self):
        retired, ready, waiting = BLUE_ACCOUNTS
        route = {'blue_mode': True, 'accounts': [ready, waiting], 'manual_blue_bonds': [retired]}
        reason = 'Failure while checking the story start or cooldown panel (TargetClosedError)'
        state = {'accounts': {ready: {'status': 'cooldown', 'next_run': 900},
                              waiting: {'status': 'cooldown', 'next_run': 2000}}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        state['blue_round']['number'] = 11
        attempt = {'id': 'saved', 'round_id': round_id, 'stage': 'blue_dragon_watch_response',
                   'accepted': [{'stage': 'blue_dragon_advance_response', 'label': 'Hold glare and watch'}]}
        state['accounts'][retired] = {'status': 'retry_wait', 'blue_attempt': attempt, 'retry_at': 600,
                                      'retry_attempts': 2, 'reason': reason, 'login_diagnostic': {'available': False}}
        state['blue_review'] = new_review(state, retired, reason, '', None, 4600, blue_mode=True)
        state['blue_review']['notice_count'] = 1
        played = []

        def run_one(engine, route, saved, account, headless):
            played.append((account, blue_target(saved, account)))
            saved['accounts'][account].update(status='cooldown', next_run=6000)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.configuration', return_value=route), \
                 patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=run_one), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None) as read_reply, \
                 patch('dragonbot.__main__.notify') as notify:
                for _ in range(2):
                    with self.assertRaises(StopIteration):
                        run_scheduler()
                read_reply.assert_not_called()
                notify.assert_not_called()
            saved = load_state(path)
        self.assertEqual(played, [(ready, 'blue')])
        self.assertNotIn('blue_review', saved)
        self.assertEqual(saved['blue_round']['accounts'], [ready, waiting])
        self.assertEqual(saved['blue_round']['number'], 11)
        self.assertEqual(saved['blue_round']['id'], round_id)
        self.assertEqual(saved['accounts'][waiting], state['accounts'][waiting])
        self.assertEqual(saved['accounts'][retired]['status'], 'blue_bonded')
        self.assertNotIn('blue_attempt', saved['accounts'][retired])
        self.assertNotIn('retry_at', saved['accounts'][retired])
        self.assertEqual(saved['manual_blue_bonds'][retired]['prior_attempt'], attempt)

    def test_second_manual_blue_releases_review_and_runs_only_brown_after_cooldown(self):
        first, second, last = BLUE_ACCOUNTS
        state = {'accounts': {last: {'status': 'cooldown', 'next_run': 1500}}, 'global_pause': False}
        begin_blue_round(state, [second, last], manual_blue_bonds=[first])
        attempt = {'id': 'saved', 'round_id': state['blue_round']['id'], 'stage': 'blue_dragon_spine_response'}
        reason = 'Failure while loading the page (TimeoutError)'
        state['accounts'][second] = {'status': 'retry_wait', 'reason': reason, 'retry_at': 900,
                                     'retry_attempts': 4, 'blue_attempt': attempt}
        state['blue_review'] = new_review(state, second, reason, '', None, 4600, blue_mode=True)
        state['blue_review']['notice_count'] = 1

        def bond(_engine, _route, saved, account, headless):
            evidence = {'bond_text': 'You bonded with a Brown dragon.', 'confirmed_at': '2026-12-18T10:00:00-07:00'}
            self.assertTrue(record_blue_result(saved, account, 'brown_bond', 'brown', evidence))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch.dict(os.environ, dict.fromkeys(REQUIRED, 'test'), clear=True), \
                 patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.time.time', return_value=1000) as clock, \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=bond) as play, \
                 patch('dragonbot.__main__.read_review_reply', return_value=None) as read_reply, \
                 patch('dragonbot.__main__.notify') as notify:
                with self.assertRaises(StopIteration):
                    run_scheduler()
                play.assert_not_called()
                saved = load_state(path)
                self.assertNotIn('blue_review', saved)
                self.assertNotIn('retry_at', saved['accounts'][second])
                self.assertEqual(saved['manual_blue_bonds'][first], state['manual_blue_bonds'][first])
                self.assertEqual(saved['manual_blue_bonds'][second]['prior_attempt'], attempt)
                self.assertEqual(saved['blue_round']['accounts'], [last])
                self.assertEqual(saved['accounts'][last], state['accounts'][last])
                self.assertEqual(blue_target(saved, last), 'brown')

                clock.return_value = 1500
                run_scheduler()
                run_scheduler()  # Restart after the final report.
                read_reply.assert_not_called()
                play.assert_called_once()
                self.assertEqual(play.call_args.args[3], last)
                notify.assert_called_once()
                self.assertIn('Goal progress — Blue 2/2, Brown 1/1.', notify.call_args.args[1])
            self.assertEqual(load_state(path)['blue_round']['accounts'], [])

    def test_scheduler_reports_an_unsuccessful_round_for_exactly_the_three_accounts(self):
        checklist_accounts = json.loads(Path('route.json').read_text())['accounts']
        replay = {'id': 'checklist', 'row': 12, 'accounts': checklist_accounts}
        untouched = next(account for account in checklist_accounts if account not in BLUE_ACCOUNTS)
        prior_review = {'account': untouched, 'replay_id': replay['id'], 'row': replay['row']}
        prior_record = {'status': 'active', 'checklist_attempt': {'id': 'untouched-attempt'}}
        state = {'accounts': {untouched: prior_record}, 'global_pause': False,
                 'checklist_replay': replay, 'route_review': prior_review}
        evidence = {'source': 'site_countdown', 'context': 'after_confirmed_death', 'death_screen_seen': True,
                    'confirmed_at': datetime.fromtimestamp(1000, timezone.utc).isoformat(), 'observed_deadline': 15400}
        played = []

        def run_one(engine, route, saved, account, headless):
            played.append(account)
            saved['accounts'][account] = {'status': 'cooldown', 'next_run': 15400}
            self.assertTrue(record_blue_result(saved, account, 'orange_death', f'attempt-{account}', evidence))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': BLUE_ACCOUNTS, 'blue_mode': True}), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=run_one), \
                 patch('dragonbot.__main__.notify') as notify:
                with self.assertRaises(StopIteration):
                    run_scheduler()
            saved = load_state(path)
        self.assertEqual(played, BLUE_ACCOUNTS)
        self.assertEqual(saved['checklist_replay'], replay)
        self.assertEqual(saved['route_review'], prior_review)
        self.assertEqual(saved['accounts'][untouched], prior_record)
        self.assertEqual(saved['blue_round']['number'], 2)
        notify.assert_called_once()
        self.assertIn('Goal progress — Blue 0/2, Brown 0/1.', notify.call_args.args[1])

    def test_blue_error_uses_the_existing_timed_email_review_in_its_own_scope(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False, 'route_review': {'account': 'other@example.com'}}
        begin_blue_round(state, BLUE_ACCOUNTS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.notify') as notify:
                handle_account_failure(state, account, 'Blue menu changed', blue_mode=True, configured_accounts=BLUE_ACCOUNTS)
            saved = load_state(path)
        review = saved['blue_review']
        self.assertEqual(review['blue_round_id'], saved['blue_round']['id'])
        self.assertEqual(review['retry_without_reply_at'], 4600)
        self.assertEqual(saved['route_review'], {'account': 'other@example.com'})
        self.assertIn('retry this account in one hour', notify.call_args.args[1])

    def test_third_account_switches_to_brown_before_reporting_the_round(self):
        targets = []

        def bond(_engine, _route, state, account, headless):
            target = blue_target(state, account)
            targets.append((account, target))
            evidence = {'bond_text': f'You bonded with a {target.title()} dragon.',
                        'confirmed_at': '2026-12-12T20:00:00+00:00'}
            self.assertTrue(record_blue_result(state, account, f'{target}_bond', account, evidence))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': BLUE_ACCOUNTS, 'blue_mode': True}), \
                 patch('playwright.sync_api.sync_playwright'), patch('dragonbot.__main__.run_account', side_effect=bond), \
                 patch('dragonbot.__main__.notify') as notify:
                run_scheduler()
            saved = load_state(path)
        self.assertEqual(targets, list(zip(BLUE_ACCOUNTS, ['blue', 'blue', 'brown'])))
        self.assertEqual(set(saved['blue_bonds']), set(BLUE_ACCOUNTS[:2]))
        self.assertEqual(set(saved['brown_bonds']), {BLUE_ACCOUNTS[2]})
        notify.assert_called_once()
        self.assertIn('Goal progress — Blue 2/2, Brown 1/1.', notify.call_args.args[1])

    def test_retargets_a_saved_blue_confirmation_review_with_a_verified_brown_exit(self):
        first, second, account = BLUE_ACCOUNTS
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        evidence = {'bond_text': 'You bonded with a Blue dragon.', 'confirmed_at': '2026-12-12T20:00:00+00:00'}
        for peer in (first, second):
            self.assertTrue(record_blue_result(state, peer, 'blue_bond', peer, evidence))
        stage = 'blue_dragon_bonding'
        attempt = {'id': 'old-blue-attempt', 'round_id': round_id, 'stage': stage}
        record = {'status': 'retry_wait', 'next_run': 3000, 'retry_at': 4000, 'blue_attempt': attempt}
        state['accounts'][account] = record
        review = {'account': account, 'blue_round_id': round_id, 'attempt_id': attempt['id'], 'stage': stage,
                  'expected': ['Absolutely, Blue Dragon'], 'allowed': [1], 'notice_count': 1, 'token': 'old-review',
                  'options': ['Absolutely, Blue Dragon', 'Change to Orange', 'Change to Brown'],
                  'reason': 'The live menu differs from the menu approved by email', 'retry_without_reply_at': 4000}
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.read_review_reply', return_value=None):
            poll_route_review(state, review, 1000)
        self.assertEqual(review['answer'], 'retry')
        self.assertEqual(record['retry_at'], 3000)

    def test_recovers_old_red_departure_review_only_with_the_recorded_refusal_and_meadow(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        stage = 'red_valley_departure'
        attempt = {'id': 'legacy-attempt', 'round_id': round_id, 'stage': stage, 'accepted': []}
        record = {'status': 'retry_wait', 'next_run': 3000, 'retry_at': 4000, 'blue_attempt': attempt}
        state['accounts'][account] = record
        menu = ['Approach the Brown Dragon', 'Approach the Orange Dragon']
        review = {'account': account, 'blue_round_id': round_id, 'attempt_id': attempt['id'], 'stage': stage,
                  'expected': ['That was close'], 'options': menu, 'allowed': [], 'notice_count': 1,
                  'token': 'old-review', 'retry_without_reply_at': 4000,
                  'reason': 'Failure while following the story route (ChoiceReviewRequired; '
                            'Expected one Blue route option at red valley departure, found 0)'}
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.read_review_reply', return_value=None):
            poll_route_review(state, review, 1000)
            self.assertNotIn('answer', review)
            attempt['accepted'] = [{'stage': 'red_valley_bonding', 'label': 'Is not your dragon, leave'}]
            review['options'] = [*menu, 'Follow the shadow']
            poll_route_review(state, review, 1000)
            self.assertNotIn('answer', review)
            review['options'] = menu
            poll_route_review(state, review, 1000)
        self.assertEqual(review['answer'], 'retry')
        self.assertEqual(record['retry_at'], 3000)

    def test_upgrade_clears_nine_saved_shadow_pauses_but_schedules_only_blue_accounts(self):
        all_accounts = json.loads(Path('route.json').read_text())['accounts']
        untouched = next(account for account in all_accounts if account not in BLUE_ACCOUNTS)
        now = datetime.now(timezone.utc).timestamp()
        state = {'accounts': {}, 'global_pause': False,
                 'checklist_replay': {'id': 'checklist', 'row': 20, 'accounts': all_accounts}}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        for account in all_accounts:
            state['accounts'][account] = {
                'status': 'paused', 'reason': CHECKLIST_SHADOW_REASON, 'pause_scope': 'account',
                'next_run': now + 3600 if account == untouched else 0,
                'tree_checkpoint_checks': [{'shadow_found': True, 'option_count': 3}],
                'checklist_completed': {'one-leave/west/bigger': {'ending': 'twin_greens'}},
                'checklist_attempt': {'id': f'checklist-attempt-{account}'},
            }
        played = []

        def run_one(engine, route, saved, account, headless):
            played.append(account)
            self.assertFalse(protected_pause(saved['accounts'][account]))
            saved['accounts'][account].update(status='cooldown', next_run=now + 14400)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': BLUE_ACCOUNTS, 'blue_mode': True,
                       'shadow_release_accounts': all_accounts}), \
                 patch('dragonbot.__main__.time.time', return_value=now), \
                 patch('dragonbot.__main__.time.sleep', side_effect=StopIteration), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=run_one), \
                 patch('dragonbot.__main__.notify') as notify:
                with self.assertRaises(StopIteration):
                    run_scheduler()
            saved = load_state(path)
        self.assertEqual(played, BLUE_ACCOUNTS)
        self.assertEqual(saved['blue_round']['id'], round_id)
        self.assertEqual(saved['checklist_replay'], state['checklist_replay'])
        self.assertEqual(set(saved['released_checklist_shadows']['accounts']), set(all_accounts))
        self.assertEqual(saved['accounts'][untouched]['next_run'], now + 3600)
        self.assertEqual(saved['accounts'][untouched]['status'], 'cooldown')
        for account in all_accounts:
            self.assertFalse(protected_pause(saved['accounts'][account]))
            self.assertEqual(saved['accounts'][account]['checklist_completed'], state['accounts'][account]['checklist_completed'])
            self.assertEqual(saved['accounts'][account]['checklist_attempt'], state['accounts'][account]['checklist_attempt'])
        notify.assert_not_called()

    def test_release_archives_only_obsolete_shadow_alerts_and_runs_once(self):
        old_alert = {'subject': 'Dragonkind protected choice is still paused',
                     'body': f'Reason: {CHECKLIST_SHADOW_REASON}', 'retry_at': 10}
        other_alert = {'subject': 'Dragonkind error; retry scheduled', 'body': 'Something else', 'retry_at': 20}
        old_shadow = {'status': 'paused', 'reason': CHECKLIST_SHADOW_REASON,
                      'notification_pending': True, 'notification_retry_at': 10, 'error_outbox': [old_alert, other_alert]}
        blue_shadow = {'status': 'paused', 'reason': 'A Blue route story option mentions shadow'}
        state = {'accounts': {'old': old_shadow, 'blue': blue_shadow}}
        self.assertTrue(release_saved_checklist_shadows(state, ['old', 'blue']))
        self.assertEqual(old_shadow['error_outbox'], [other_alert])
        self.assertEqual(old_shadow['notification_retry_at'], 20)
        self.assertEqual(state['released_checklist_shadows']['accounts']['old']['error_outbox'], [old_alert])
        self.assertEqual(blue_shadow['status'], 'paused')
        old_shadow.update(status='paused', reason=CHECKLIST_SHADOW_REASON)
        self.assertFalse(release_saved_checklist_shadows(state, ['old', 'blue']))
        self.assertTrue(protected_pause(old_shadow))

    def test_new_guide_rechecks_a_saved_blue_matcher_hold_but_preserves_cooldown(self):
        account = BLUE_ACCOUNTS[0]
        state = {'accounts': {}, 'global_pause': False}
        begin_blue_round(state, BLUE_ACCOUNTS)
        round_id = state['blue_round']['id']
        stage = 'red_valley_bonding'
        attempt = {'id': 'blue-attempt', 'round_id': round_id, 'stage': stage}
        record = {'status': 'retry_wait', 'next_run': 3000, 'retry_at': 4000, 'blue_attempt': attempt}
        state['accounts'][account] = record
        menu = [
            'THERE’S NO WAY THIS IS YOUR DRAGON AND YOU NEED TO GET OUT OF HERE',
            'THIS IS YOUR DRAGON AND IT’S TIME TO START BONDING',
        ]
        review = {'account': account, 'blue_round_id': round_id, 'attempt_id': attempt['id'],
                  'stage': stage, 'expected': ['Is not your dragon, leave'], 'options': menu,
                  'reason': 'Failure while following the story route (ChoiceReviewRequired; '
                            'Expected one Blue route option at red valley bonding, found 0)',
                  'notice_count': 1, 'retry_without_reply_at': 4000, 'allowed': [], 'token': 'old-review'}
        state['blue_review'] = review
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None):
                review['options'] = menu[:1]
                poll_route_review(state, review, 1000)
                self.assertNotIn('answer', review)
                review['options'] = menu
                attempt['pending'] = {'stage': stage, 'options': menu}
                poll_route_review(state, review, 1000)
                self.assertNotIn('answer', review)
                attempt.pop('pending')
                record.update(status='paused', reason='A Blue route story option mentions shadow')
                poll_route_review(state, review, 1000)
                self.assertNotIn('answer', review)
                record.pop('reason')
                record['status'] = 'retry_wait'
                poll_route_review(state, review, 1000)
            saved = load_state(path)
        self.assertEqual(saved['blue_review']['answer'], 'retry')
        self.assertEqual(saved['accounts'][account]['retry_at'], 3000)
        self.assertEqual(saved['accounts'][account]['blue_attempt'], attempt)
