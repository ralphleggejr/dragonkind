import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dragonbot.__main__ import (TREE_REPORT_TO, alert, discard_routine_reports,
                                handle_account_failure, retry_pending_notifications)
from dragonbot.core import load_state


class ErrorNotifications(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.state = {'accounts': {}, 'global_pause': False}
        settings = patch('dragonbot.__main__.STATE', self.path)
        settings.start()
        self.addCleanup(settings.stop)

    def test_old_routine_outbox_discarded_but_protected_error_retried(self):
        self.state.update(tree_report_outbox=[{'subject': 'Old rotation'}],
                          deferred_tree_reports=[{'subject': 'Old successful run'}],
                          reporting_rotation={'accounts': ['a']})
        self.state['accounts'].update(
            a={'status': 'cooldown', 'next_run': 123, 'notification_pending': True},
            b={'status': 'paused', 'reason': 'Tree checkpoint has 3 options',
               'notification_pending': True, 'notification_urgent': True,
               'notification_recipient': 'old@example.org'})
        with patch('dragonbot.__main__.notify') as send:
            discard_routine_reports(self.state)
            retry_pending_notifications(self.state, ['a', 'b'])
        saved = load_state(self.path)
        self.assertNotIn('tree_report_outbox', saved)
        self.assertNotIn('deferred_tree_reports', saved)
        self.assertNotIn('reporting_rotation', saved)
        self.assertEqual(saved['accounts']['a']['next_run'], 123)
        self.assertEqual(saved['accounts']['b']['status'], 'paused')
        send.assert_called_once()
        self.assertIn('3 options', send.call_args.args[1])
        self.assertEqual(send.call_args.kwargs['recipient'], TREE_REPORT_TO)

    def test_separate_errors_survive_restart_and_retry(self):
        with patch('dragonbot.__main__.notify', side_effect=[RuntimeError(), None, None]) as send, \
             patch('dragonbot.__main__.time.time', return_value=1000) as clock:
            handle_account_failure(self.state, 'a', 'A recoverable error')
            alert(self.state, 'a', 'A post-tree story option mentions shadow', global_pause=False)
            self.assertEqual(send.call_count, 2)
            saved = load_state(self.path)
            self.assertEqual(saved['accounts']['a']['status'], 'paused')
            self.assertFalse(saved['global_pause'])
            clock.return_value += 300
            retry_pending_notifications(saved, ['a'])
            self.assertEqual(send.call_count, 3)
            self.assertEqual(send.call_args_list[0], send.call_args_list[2])
            self.assertFalse(load_state(self.path)['accounts']['a']['notification_pending'])

    def test_shadow_attaches_masked_evidence_before_delivery(self):
        attachment = {'file': 'fixture.png', 'name': 'dragonkind-error.png'}
        with patch('dragonbot.__main__.save_failure_screenshot', return_value=attachment) as capture, \
             patch('dragonbot.__main__.read_checkpoint_png'), patch('dragonbot.__main__.notify') as send, \
             patch('builtins.print') as log:
            alert(self.state, 'a', 'A post-tree story option mentions shadow', page='fixture page',
                  global_pause=False, preserve_animations=True)
        capture.assert_called_once_with('fixture page', 'a', preserve_animations=True)
        self.assertTrue(any('SMTP accepted the notification for a' in call.args[0]
                            for call in log.call_args_list))
        self.assertEqual(send.call_args.kwargs['attachments'], [attachment])
        self.assertEqual(load_state(self.path)['accounts']['a']['last_error_screenshot'], attachment)
