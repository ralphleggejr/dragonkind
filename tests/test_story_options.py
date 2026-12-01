import json
import tempfile
import unittest
from pathlib import Path

from dragonbot.story_options import StoryOptionHistory


class OptionHistory(unittest.TestCase):
    def test_keeps_exact_choice_groups_and_deduplicates_reorders_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'story-options.json'
            route = 'alone/east/smaller'
            first = {'text': 'Investigate the scream', 'painted': True, 'control': 'choice-0'}
            second = {'text': 'Keep walking', 'painted': False, 'control': 'choice-1'}
            StoryOptionHistory(path).record('scream', route, [first, second])

            restarted = StoryOptionHistory(path)
            restarted.record('scream', route, [second, first])
            restarted.record('scream', route, [first, {**second, 'painted': True}])
            restarted.record(None, None, [{'text': 'Unrecorded option', 'painted': True}])

            scenes = json.loads(path.read_text())['scenes']
            self.assertEqual(len(scenes), 3)
            self.assertEqual(scenes[0]['stage'], 'scream')
            self.assertEqual(scenes[0]['route'], route)
            self.assertTrue(scenes[0]['recorded_at'])
            self.assertEqual(scenes[0]['options'], [
                {'text': 'Investigate the scream', 'visible': True},
                {'text': 'Keep walking', 'visible': False},
            ])
            self.assertTrue(scenes[1]['options'][1]['visible'])
            self.assertIsNone(scenes[2]['stage'])
