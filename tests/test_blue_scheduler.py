import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from dragonbot.__main__ import REQUIRED, configuration, handle_account_failure, run_scheduler
from dragonbot.blue_report import begin_blue_round, record_blue_result
from dragonbot.core import load_state


BLUE_ACCOUNTS = ['10249southlawncir@gmail.com', 'ralphlegge.code@gmail.com', 'leggefamilyco@gmail.com']


class BlueSchedulerTests(unittest.TestCase):
    def test_default_configuration_runs_only_the_requested_blue_accounts(self):
        settings = dict.fromkeys(REQUIRED, 'test')
        with patch.dict(os.environ, settings, clear=True):
            blue = configuration()
            self.assertTrue(blue['blue_mode'])
            self.assertEqual(blue['accounts'], BLUE_ACCOUNTS)
            with patch.dict(os.environ, {'DRAGONKIND_MODE': 'checklist'}):
                checklist = configuration()
        self.assertNotIn('blue_mode', checklist)
        self.assertEqual(len(checklist['accounts']), 9)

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
        self.assertIn('0 of 3 accounts bonded with Blue', notify.call_args.args[1])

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
