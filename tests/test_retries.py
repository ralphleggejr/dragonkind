from imaplib import IMAP4
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from dragonbot.__main__ import handle_account_failure, poll_route_review, retry_pending_notifications, run_scheduler
from dragonbot.blue_report import begin_blue_round
from dragonbot.core import StoryPositionError, load_state
from dragonbot.retries import (clear_retry_after_success, protected_pause, retryable_failure, schedule_retry)
from dragonbot.review import ChoiceReviewRequired
from dragonbot.review_mail import ReviewMailboxChanged
from dragonbot.runtime import account_deadline, next_attempt

REASON = 'Failure while waiting for the verification email (abort)'


class AutomaticRetries(unittest.TestCase):
    def test_backoff_is_persistent_and_capped_at_four_hours(self):
        record = {'next_run': 0}
        delays = []
        for _ in range(10):
            schedule_retry(record, REASON, 1000)
            delays.append(record['retry_at'] - 1000)
        self.assertEqual(delays, [300, 600, 1200, 2400, 4800, 9600, 14400, 14400, 14400, 14400])
        self.assertEqual(record['retry_attempts'], 10)
        self.assertEqual(record['next_run'], 0)
        self.assertEqual(len(record['retry_history']), 10)

    def test_retry_never_shortens_a_saved_site_cooldown(self):
        record = {'next_run': 20000}
        schedule_retry(record, REASON, 1000)
        self.assertEqual(record['next_run'], 20000)
        self.assertEqual(record['retry_at'], 20000)
        self.assertEqual(account_deadline(record), 20000)
        state = {'accounts': {'retry': record, 'other': {'next_run': 1400}}}
        self.assertEqual(next_attempt(state, ['retry', 'other'], 1000), ('other', 1400))

    def test_known_error_is_retryable_but_shadow_extra_options_and_manual_pauses_are_not(self):
        self.assertTrue(retryable_failure({'status': 'paused', 'reason': REASON}))
        for record in (
            {'status': 'paused', 'reason': 'A story option mentions shadow'},
            {'status': 'paused', 'reason': 'Tree checkpoint has 3 options; expected exactly 2'},
            {'status': 'paused', 'reason': REASON, 'tree_checkpoint_checks': [{'shadow_found': True, 'option_count': 2}]},
            {'status': 'paused', 'reason': REASON, 'tree_checkpoint_checks': [{'shadow_found': False, 'option_count': 3}]},
            {'status': 'paused', 'reason': 'Manual stop', 'pause_kind': 'manual'},
        ):
            self.assertTrue(protected_pause(record))
            self.assertFalse(retryable_failure(record))
        self.assertFalse(retryable_failure({'status': 'paused', 'reason': 'Unclassified manual review'}))

    def test_repeated_error_is_emailed_once_and_success_resets_backoff(self):
        state, now = {'accounts': {'a': {'next_run': 0}}, 'global_pause': False}, [1000]
        with tempfile.TemporaryDirectory() as directory:
            with patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.notify') as mail:
                handle_account_failure(state, 'a', REASON)
                now[0] = 1300
                handle_account_failure(state, 'a', REASON)
                self.assertEqual(mail.call_count, 1)
                record = state['accounts']['a']
                self.assertEqual(record['status'], 'retry_wait')
                self.assertEqual(record['retry_attempts'], 2)
                self.assertEqual(record['retry_at'], 1900)
                self.assertIn('Automatic retry:', mail.call_args.args[1])
                record.update(status='cooldown', next_run=20000)
                clear_retry_after_success(record)
                self.assertNotIn('retry_attempts', record)
                self.assertEqual(record['next_run'], 20000)
                now[0] = 20000
                handle_account_failure(state, 'a', REASON)
                self.assertEqual(mail.call_count, 2)
                self.assertEqual(record['retry_attempts'], 1)
                self.assertFalse(state['global_pause'])

    def test_different_options_with_the_same_error_trigger_a_new_email(self):
        state = {'accounts': {'a': {}}, 'global_pause': False}
        with tempfile.TemporaryDirectory() as directory:
            with patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                 patch('dragonbot.__main__.notify') as mail:
                handle_account_failure(state, 'a', REASON, choices=['One option', 'Two options'])
                handle_account_failure(state, 'a', REASON, choices=['Two options', 'One option'])
                mail.assert_called_once()
                handle_account_failure(state, 'a', REASON, choices=['One option', 'A new option'])
                self.assertEqual(mail.call_count, 2)

    def test_retrying_a_failed_error_email_does_not_pause_or_reschedule_the_account(self):
        state, now = {'accounts': {'a': {'next_run': 0}}, 'global_pause': False}, [1000]
        with tempfile.TemporaryDirectory() as directory:
            with patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.notify', side_effect=[RuntimeError(), None]) as mail:
                handle_account_failure(state, 'a', REASON)
                now[0] = 1300
                retry_pending_notifications(state, ['a'])
                self.assertEqual(mail.call_count, 2)
                self.assertEqual(mail.call_args_list[0], mail.call_args_list[1])
                self.assertEqual(state['accounts']['a']['status'], 'retry_wait')
                self.assertEqual(state['accounts']['a']['retry_attempts'], 1)
                self.assertEqual(state['accounts']['a']['retry_at'], 1300)

    def test_old_global_mail_abort_resumes_other_accounts_and_retries_without_reset(self):
        state = {'accounts': {
            'finished': {'status': 'cooldown', 'next_run': 20000},
            'failed': {'status': 'paused', 'reason': REASON, 'pause_scope': 'global', 'next_run': 0},
            'remaining': {'status': 'pending', 'next_run': 0}}, 'global_pause': True}
        now, played = [1000], []
        def attempt(engine, route, saved, account, headless):
            played.append((account, now[0]))
            saved['accounts'][account].update(status='cooldown', next_run=now[0] + 14400)
            clear_retry_after_success(saved['accounts'][account])
        def wait(seconds):
            if len(played) == 2:
                raise StopIteration
            now[0] += seconds
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': list(state['accounts'])}), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.time.sleep', side_effect=wait), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=attempt), patch('dragonbot.__main__.notify'):
                with self.assertRaises(StopIteration):
                    run_scheduler()
                saved = load_state(path)
                self.assertEqual(played, [('remaining', 1000), ('failed', 1300)])
                self.assertEqual(saved['accounts']['finished']['next_run'], 20000)
                self.assertEqual(saved['accounts']['failed']['next_run'], 15700)
                self.assertNotIn('retry_attempts', saved['accounts']['failed'])
                self.assertFalse(saved['global_pause'])

    def test_failed_account_does_not_block_the_rest_and_summary_includes_pending_retry(self):
        state = {'accounts': {'failed': {'next_run': 0}, 'remaining': {'next_run': 0}}, 'global_pause': False}
        now, played = [1000], []
        def attempt(engine, route, saved, account, headless):
            played.append((account, now[0]))
            if len(played) == 1:
                raise IMAP4.abort('fixture disconnect')
            saved['accounts'][account].update(status='cooldown', next_run=now[0] + 14400)
            clear_retry_after_success(saved['accounts'][account])
        def wait(seconds):
            if len(played) == 3:
                raise StopIteration
            now[0] += seconds
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps(state))
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.configuration', return_value={'accounts': list(state['accounts'])}), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.time.sleep', side_effect=wait), \
                 patch('playwright.sync_api.sync_playwright'), \
                 patch('dragonbot.__main__.run_account', side_effect=attempt), \
                 patch('dragonbot.__main__.notify') as mail:
                with self.assertRaises(StopIteration):
                    run_scheduler()
                self.assertEqual(played, [('failed', 1000), ('remaining', 1000), ('failed', 1300)])
                mail.assert_called_once()
                self.assertIn('error; retry scheduled', mail.call_args.args[0])

    def test_nine_account_replay_retries_the_failed_account_after_an_hour(self):
        accounts = [f'acct{index}@example.com' for index in range(9)]
        for expected_answer in ('timeout_retry', 'retry'):
            with self.subTest(expected_answer=expected_answer), tempfile.TemporaryDirectory() as directory:
                played, now = [], [1000]

                def attempt(engine, route, saved, account, headless):
                    played.append((account, now[0]))
                    if len(played) == 1:
                        raise IMAP4.abort('fixture disconnect')
                    self.assertEqual(saved['route_review']['answer'], expected_answer)
                    saved['accounts'][account].update(status='cooldown', next_run=20000)

                def wait(seconds):
                    if len(played) == 2:
                        raise StopIteration
                    now[0] += seconds

                def reply(token, sender, option_count, notice_count):
                    return 'retry' if expected_answer == 'retry' and now[0] >= 4600 else None

                path = Path(directory) / 'state.json'
                with patch('dragonbot.__main__.STATE', path), \
                     patch('dragonbot.__main__.configuration', return_value={'accounts': accounts}), \
                     patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                     patch('dragonbot.__main__.time.sleep', side_effect=wait), \
                     patch('playwright.sync_api.sync_playwright'), \
                     patch('dragonbot.__main__.run_account', side_effect=attempt), \
                     patch('dragonbot.__main__.read_review_reply', side_effect=reply), \
                     patch('dragonbot.__main__.notify') as mail:
                    with self.assertRaises(StopIteration):
                        run_scheduler()
                self.assertEqual(played, [(accounts[0], 1000), (accounts[0], 4600)])
                mail.assert_called_once()
                self.assertIn('retry this account in one hour', mail.call_args.args[1])
                self.assertEqual(load_state(path)['checklist_replay']['row'], 0)

    def test_review_timeout_survives_restart_and_preserves_site_cooldown(self):
        state = {'accounts': {'a': {'next_run': 20000}}, 'global_pause': False,
                 'checklist_replay': {'id': 'fixture', 'row': 8}}
        now = [1000]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.read_review_reply', side_effect=IMAP4.abort), \
                 patch('dragonbot.__main__.notify', side_effect=[OSError(), None]) as mail:
                handle_account_failure(state, 'a', REASON)
                state = load_state(path)
                review = state['route_review']
                now[0] = 1299
                poll_route_review(state, review, now[0])
                mail.assert_called_once()
                now[0] = 1300
                poll_route_review(state, review, now[0])
                self.assertEqual(mail.call_count, 2)
                state = load_state(path)
                review = state['route_review']
                self.assertEqual(review['retry_without_reply_at'], 4900)
                poll_route_review(state, review, 4899)
                self.assertNotIn('answer', review)
                poll_route_review(state, review, 4900)
                self.assertEqual(load_state(path)['route_review']['answer'], 'timeout_retry')
                self.assertEqual(account_deadline(state['accounts']['a']), 20000)

    def test_unsent_review_times_out_if_smtp_stays_unavailable(self):
        state = {'accounts': {'a': {}}, 'global_pause': False,
                 'checklist_replay': {'id': 'fixture', 'row': 8}}
        with tempfile.TemporaryDirectory() as directory:
            with patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.notify', side_effect=OSError()), \
                 patch('dragonbot.__main__.read_review_reply') as read_reply:
                handle_account_failure(state, 'a', REASON)
                review = state['route_review']
                poll_route_review(state, review, 4599)
                self.assertNotIn('answer', review)
                poll_route_review(state, review, 4600)
                self.assertEqual(review['answer'], 'timeout_retry')
                read_reply.assert_not_called()

    def test_old_review_uses_the_saved_reminder_deadline_and_respects_a_protected_pause(self):
        review = {'account': 'a', 'token': 'abc', 'notice_count': 1, 'next_email_at': 4600,
                  'options': [], 'allowed': []}
        state = {'accounts': {'a': {}}, 'route_review': review, 'global_pause': False}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None):
                poll_route_review(state, review, 4599)
                self.assertNotIn('answer', review)
                self.assertEqual(load_state(path)['route_review']['retry_without_reply_at'], 4600)
                state['accounts']['a'].update(status='paused', reason='A story option mentions shadow')
                poll_route_review(state, review, 4600)
                self.assertNotIn('answer', review)
                self.assertNotIn('retry_at', state['accounts']['a'])

    def test_blue_timed_retries_keep_one_review_until_the_incident_changes(self):
        account, now = 'owner@example.test', [1000]
        state = {'accounts': {account: {'next_run': 4800}}, 'global_pause': False}
        begin_blue_round(state, [account])
        state['accounts'][account]['blue_attempt'] = {'id': 'attempt-1', 'round_id': state['blue_round']['id'],
                                                     'stage': 'injured_cadet', 'accepted': []}
        choices = ['First option', 'Second option']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), \
                 patch('dragonbot.__main__.time.time', side_effect=lambda: now[0]), \
                 patch('dragonbot.__main__.read_review_reply', return_value=None), \
                 patch('dragonbot.__main__.notify') as mail:
                handle_account_failure(state, account, REASON, choices=choices, blue_mode=True)
                token = state['blue_review']['token']
                poll_route_review(state, state['blue_review'], 4600)
                self.assertEqual(state['blue_review']['answer'], 'timeout_retry')
                self.assertEqual(account_deadline(state['accounts'][account]), 4800)
                now[0] = 4800
                state = load_state(path)
                handle_account_failure(state, account, REASON, choices=choices[::-1], blue_mode=True)
                mail.assert_called_once()
                self.assertEqual(state['blue_review']['token'], token)
                self.assertNotIn('answer', state['blue_review'])
                self.assertEqual(state['blue_review']['retry_without_reply_at'], 8400)
                poll_route_review(state, state['blue_review'], 8399)
                self.assertNotIn('answer', state['blue_review'])
                poll_route_review(state, state['blue_review'], 8400)
                self.assertEqual(state['blue_review']['answer'], 'timeout_retry')

                now[0] = 8400
                handle_account_failure(state, account, REASON, choices=['First option', 'New option'], blue_mode=True)
                self.assertNotEqual(state['blue_review']['token'], token)
                self.assertEqual(mail.call_count, 2)

    def test_blue_repeat_keeps_email_option_numbers_and_reply_cursor_after_restart(self):
        account = 'owner@example.test'
        state = {'accounts': {account: {}}, 'global_pause': False}
        begin_blue_round(state, [account])
        attempt = {'id': 'attempt-1', 'round_id': state['blue_round']['id'], 'stage': 'injured_cadet'}
        state['accounts'][account]['blue_attempt'] = attempt
        error = StoryPositionError('Injured cadet choice needs review')
        labels = ['Help the cadet', 'Leave the cadet']
        choice = ChoiceReviewRequired(error, attempt, attempt['stage'], labels,
                                      expected=('Leave them to die',), allowed=[2])
        cursor = {'uid_validity': '12', 'uid': 17}
        newer_cursor = {'uid_validity': '12', 'uid': 24}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            with patch('dragonbot.__main__.STATE', path), patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.notify') as mail, \
                 patch('dragonbot.__main__.read_review_reply', side_effect=[(2, cursor), None, ('retry', newer_cursor)]) as read:
                handle_account_failure(state, account, str(error), choice_review=choice, blue_mode=True)
                review = state['blue_review']
                poll_route_review(state, review, 1000)
                self.assertEqual(review['answer'], 2)
                self.assertEqual(review['reply_cursor'], cursor)

                state = load_state(path)
                attempt = state['accounts'][account]['blue_attempt']
                reordered = ChoiceReviewRequired(error, attempt, attempt['stage'], labels[::-1],
                                                  expected=('Leave them to die',), allowed=[1])
                handle_account_failure(state, account, str(error), choice_review=reordered, blue_mode=True)
                review = state['blue_review']
                self.assertEqual(review['options'], labels)
                self.assertEqual(review['allowed'], [2])
                poll_route_review(state, review, 1001)
                self.assertEqual(read.call_args.kwargs['after'], cursor)
                self.assertNotIn('answer', review)
                poll_route_review(state, review, 1002)
                self.assertEqual(review['answer'], 'retry')
                self.assertEqual(review['reply_cursor'], newer_cursor)
                mail.assert_called_once()

    def test_blue_review_renews_the_challenge_if_gmail_resets_its_uid_generation(self):
        account = 'owner@example.test'
        state = {'accounts': {account: {}}, 'global_pause': False}
        begin_blue_round(state, [account])
        with tempfile.TemporaryDirectory() as directory:
            with patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
                 patch('dragonbot.__main__.time.time', return_value=1000), \
                 patch('dragonbot.__main__.notify') as mail, \
                 patch('dragonbot.__main__.read_review_reply', side_effect=ReviewMailboxChanged):
                handle_account_failure(state, account, REASON, blue_mode=True)
                review = state['blue_review']
                previous_token = review['token']
                review['reply_cursor'] = {'uid_validity': '12', 'uid': 17}
                poll_route_review(state, review, 1001)

                self.assertNotIn('reply_cursor', review)
                self.assertNotIn('answer', review)
                self.assertNotEqual(review['token'], previous_token)
                self.assertEqual(mail.call_count, 2)


if __name__ == '__main__':
    unittest.main()
