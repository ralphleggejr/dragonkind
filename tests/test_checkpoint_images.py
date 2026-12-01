import base64
import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile
import time
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from dragonbot.checkpoint_images import (MAX_IMAGE_BYTES, PNG_HEADER, RETENTION_SECONDS,
    ScreenshotEvidenceError, image_root, prune_checkpoint_images, read_checkpoint_png,
    save_checkpoint_png)
from dragonbot.__main__ import (check_tree_checkpoint, execute_choice, save_failure_screenshot, TreeCheckpointReview)

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


class ImageStorage(unittest.TestCase):
    def test_png_is_atomic_immutable_and_uses_a_portable_basename(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'state.json'
            evidence = save_checkpoint_png(state_path, 'a', PNG)
            self.assertEqual(read_checkpoint_png(evidence, image_root(state_path)), PNG)
            self.assertEqual(evidence['file'], Path(evidence['file']).name)
            self.assertEqual(evidence['sha256'], hashlib.sha256(PNG).hexdigest())
            self.assertEqual(len(list(image_root(state_path).iterdir())), 1)

    def test_changed_or_outside_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'state.json'
            evidence = save_checkpoint_png(state_path, 'a', PNG)
            for filename in ('../.env', '/tmp/outside.png', None):
                with self.assertRaises(ScreenshotEvidenceError):
                    read_checkpoint_png({**evidence, 'file': filename}, image_root(state_path))
            (image_root(state_path) / evidence['file']).write_bytes(PNG + b'changed')
            with self.assertRaises(ScreenshotEvidenceError):
                read_checkpoint_png(evidence, image_root(state_path))

    def test_oversized_capture_is_not_saved_or_passed_off_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'state.json'
            with self.assertRaises(ScreenshotEvidenceError):
                save_checkpoint_png(state_path, 'a', PNG + bytes(MAX_IMAGE_BYTES))
            self.assertFalse(image_root(state_path).exists())

    def test_retention_preserves_pending_and_latest_error_images(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'state.json'
            images = [save_checkpoint_png(state_path, str(i), PNG) for i in range(4)]
            root = image_root(state_path)
            for image in images:
                os.utime(root / image['file'], (0, 0))
            manual = root / 'my-manual-image.png'
            manual.write_bytes(PNG)
            os.utime(manual, (0, 0))
            state = {'accounts': {
                'a': {'last_error_screenshot': images[0],
                      'error_outbox': [{'attachment': images[1]}]},
                'b': {'last_error_screenshot': images[2]},
            }}
            prune_checkpoint_images(state, root, now=RETENTION_SECONDS + 10)
            self.assertTrue(all((root / image['file']).exists() for image in images[:3]))
            self.assertFalse((root / images[3]['file']).exists())
            self.assertTrue(manual.exists())



class ScreenshotTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        executable = os.environ.get('TEST_CHROMIUM_PATH') or shutil.which('chromium')
        try:
            cls.browser = cls.driver.chromium.launch(executable_path=executable, headless=True,
                                                   args=['--disable-dev-shm-usage'])
        except Exception:
            cls.driver.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.driver.stop()

    def setUp(self):
        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.page.set_default_timeout(1500)
        self.directory = tempfile.TemporaryDirectory()
        self.state_path = Path(self.directory.name) / 'state.json'
        self.state = {'accounts': {'a': {'status': 'active'}}, 'global_pause': False}
        self.page.set_content('''<script>window.selections=0;window.submissions=0</script>
            <p>Account details outside the options</p><div style="height:120px"></div>
            <form id="choices" onsubmit="event.preventDefault();window.submissions++;document.body.innerHTML='Next scene'">
            <input hidden type="radio" name="choice" id="choice-0" onchange="window.selections++">
            <label for="choice-0">Climb down slowly to pursue the green</label>
            <input hidden type="radio" name="choice" id="choice-1">
            <label for="choice-1">Descend quickly in preparation for whatever’s coming your way</label>
            </form><button form="choices" data-choices-submit>Next Scene</button>''')
        self.settings = patch.dict(os.environ, {'LOGIN_FLOW': 'recorded', 'CHOICES_SELECTOR': 'label[for^="choice-"]',
                                               'CHOICE_SUBMIT_SELECTOR': 'button[data-choices-submit]'})
        self.settings.start()
        self.path_patch = patch('dragonbot.__main__.STATE', self.state_path)
        self.path_patch.start()
        self.observation_patch = patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 0)
        self.observation_patch.start()

    def tearDown(self):
        self.observation_patch.stop()
        self.path_patch.stop()
        self.settings.stop()
        self.context.close()
        self.directory.cleanup()

    def prepare(self):
        return check_tree_checkpoint(self.page, self.state, 'a', 'initial')[1]

    def test_full_observation_precedes_selection_and_submission_without_a_screenshot(self):
        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 0.45):
            started = time.monotonic()
            expected = self.prepare()
            self.assertGreaterEqual(time.monotonic() - started, 0.45)
            self.assertNotIn('tree_checkpoint_screenshot', self.state['accounts']['a'])
            observation = self.state['accounts']['a']['tree_checkpoint_observation']
            self.assertTrue(observation['completed'])
            self.assertGreaterEqual(observation['elapsed_seconds'], 0.45)
            with patch.object(self.page, 'screenshot') as capture:
                execute_choice(self.page, self.page.locator('label[for="choice-0"]'),
                    before_action=lambda stage: check_tree_checkpoint(self.page, self.state, 'a', stage, expected))
                capture.assert_not_called()
        self.assertEqual(self.page.evaluate('[window.selections,window.submissions]'), [1, 1])

    def test_late_hidden_third_option_interrupts_observation_without_choosing(self):
        self.page.evaluate('''() => setTimeout(() => document.querySelector('#choices').insertAdjacentHTML('beforeend',
            '<input hidden type=radio name=choice id=choice-2><label hidden for=choice-2>Follow a mysterious trail</label>'), 250)''')
        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 2):
            with self.assertRaisesRegex(TreeCheckpointReview, '3 options'):
                self.prepare()
        observation = self.state['accounts']['a']['tree_checkpoint_observation']
        self.assertFalse(observation['completed'])
        self.assertLess(observation['elapsed_seconds'], 2)
        self.assertEqual(self.state['accounts']['a']['tree_checkpoint_checks'][-1]['visible_count'], 2)
        self.assertEqual(self.page.evaluate('[window.selections,window.submissions]'), [0, 0])
        self.assertNotIn('tree_checkpoint_screenshot', self.state['accounts']['a'])

    def test_shadow_in_existing_label_interrupts_observation_even_with_two_options(self):
        self.page.evaluate('''() => setTimeout(() => document.querySelector('label[for="choice-1"]').textContent='Follow the SHADOW', 250)''')
        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 2):
            with self.assertRaisesRegex(TreeCheckpointReview, 'shadow'):
                self.prepare()
        self.assertFalse(self.state['accounts']['a']['tree_checkpoint_observation']['completed'])
        self.assertEqual(self.state['accounts']['a']['tree_checkpoint_checks'][-1]['option_count'], 2)
        self.assertEqual(self.page.evaluate('[window.selections,window.submissions]'), [0, 0])

    def test_restart_repeats_window_instead_of_reusing_saved_completion(self):
        self.state['accounts']['a']['tree_checkpoint_observation'] = {
            'completed': True, 'elapsed_seconds': 120, 'completed_at': 'old attempt'}
        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 0.35):
            self.prepare()
        observation = self.state['accounts']['a']['tree_checkpoint_observation']
        self.assertGreaterEqual(observation['elapsed_seconds'], 0.35)
        self.assertNotEqual(observation['completed_at'], 'old attempt')

    def test_selection_cannot_bypass_initial_observation(self):
        with self.assertRaisesRegex(TreeCheckpointReview, 'observation window has not completed'):
            check_tree_checkpoint(self.page, self.state, 'a', 'before selection')
        self.assertEqual(self.page.evaluate('[window.selections,window.submissions]'), [0, 0])

    def test_new_second_option_can_reveal_during_observation(self):
        self.page.evaluate("""() => {
            const second = document.querySelector('label[for=choice-1]');
            second.control.remove();
            second.remove();
            setTimeout(() => document.querySelector('#choices').insertAdjacentHTML('beforeend',
                '<input hidden type=radio name=choice id=choice-1><label for=choice-1>Other choice</label>'), 100);
        }""")
        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 0.35):
            expected = self.prepare()
        self.assertEqual(len(expected), 2)
        self.assertTrue(self.state['accounts']['a']['tree_checkpoint_observation']['completed'])

    def test_history_captures_an_option_that_changes_during_observation(self):
        self.page.evaluate("""() => {
            const second = document.querySelector('label[for=choice-1]');
            second.control.remove();
            second.remove();
        }""")
        # Start the changes when the initial snapshot has been passed to the
        # history callback, so the first check reliably sees a one-option group.
        menus = []

        def record_options(options):
            if not menus:
                self.page.evaluate("""() => {
                    setTimeout(() => document.querySelector('#choices').insertAdjacentHTML('beforeend',
                        '<input hidden type=radio name=choice id=choice-1><label for=choice-1>Brief choice</label>'), 100);
                    setTimeout(() => document.querySelector('label[for=choice-1]').textContent='Final choice', 500);
                }""")
            menus.append([option['text'] for option in options])

        with patch('dragonbot.__main__.TREE_OBSERVATION_SECONDS', 0.85):
            check_tree_checkpoint(self.page, self.state, 'a', 'initial', record_options=record_options)
        self.assertIn(['Climb down slowly to pursue the green', 'Brief choice'], menus)
        self.assertIn(['Climb down slowly to pursue the green', 'Final choice'], menus)
        self.assertTrue(self.state['accounts']['a']['tree_checkpoint_observation']['completed'])

    def test_error_png_masks_code_password_and_text_fields(self):
        self.page.set_content(
            '<input id="code" value="SECRET-CODE"><input type="password" value="SECRETPASSWORD">'
            '<input type="text" value="SECRET-TEXT"><textarea>SECRET-TEXTAREA</textarea>'
        )
        original = self.page.screenshot

        def photograph(**kwargs):
            self.assertEqual(kwargs['animations'], 'allow')
            self.assertEqual(kwargs['mask'][0].count(), 4)
            return original(**kwargs)

        with patch.object(self.page, 'screenshot', side_effect=photograph):
            evidence = save_failure_screenshot(self.page, 'a', preserve_animations=True)
        data = read_checkpoint_png(evidence, image_root(self.state_path))
        width, height = struct.unpack('>II', data[16:24])
        self.assertGreater(width, 200)
        self.assertGreater(height, 15)
