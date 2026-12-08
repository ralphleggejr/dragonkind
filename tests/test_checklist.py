import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dragonbot.__main__ import confirm_account_cooldown, finish_story_result
from dragonbot.checklist import (COMPANIES, ROUTES, accept_choice, alternatives,
                                 next_route, reviewable_choices, route_key, select_stage, stages, start_attempt)
from dragonbot.core import StoryPositionError, load_state


def example_label(stage, route):
    options = alternatives(stage, route)
    if stage in ('sighting', 'bullies', 'fork', 'post_tree', 'tree_encounter'):
        options = options[0]
    return options[0]


def record_attempt(record, ending=True):
    attempt = start_attempt(record)
    plan = tuple(attempt['route'])
    for stage in stages(plan):
        accept_choice(attempt, stage, example_label(stage, plan))
    if ending:
        attempt['tree_ending_verified'] = True
    return attempt


class Checklist(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.route = json.loads(Path('route.json').read_text())
        self.state = {'accounts': {a: {} for a in self.route['accounts']}, 'global_pause': False}
        self.account = self.route['accounts'][0]
        self.record = self.state['accounts'][self.account]
        for setting in (
            patch('dragonbot.__main__.STATE', self.path),
            patch('dragonbot.__main__.observe_site_cooldown',
                  return_value={'observed_deadline': 14400, 'source': 'test'}),
            patch('builtins.print'),
        ):
            setting.start()
            self.addCleanup(setting.stop)

    def cool(self, account=None, context='after_recorded_ending'):
        confirm_account_cooldown(None, self.route, self.state, account or self.account, context)

    def test_recognizes_wording_variants_without_changing_the_route(self):
        for stage, plan, label in (
            ('company', ('one', 'east', 'smaller'), 'Enter the valley with a single squad mate'),
            ('departure', ('two-leave', 'east', 'smaller'), 'Leave your squad-mates and go alone'),
            ('direction', ('alone', 'east', 'smaller'), 'Go east towards the roar'),
            ('sighting', ROUTES[0], 'Lower your eyes, in respect, and retreat'),
            ('scream', ROUTES[0], 'Check on the scream'),
            ('assess', ROUTES[0], 'Pause and assess the situation'),
            ('cadet', ('alone', 'east', 'bigger'), 'Take on the larger cadet'),
            ('tree', ROUTES[0], 'Climb the tallest tree for a better view'),
            ('post_tree', ROUTES[0], 'Climb down the tree slowly and pursue the green'),
        ):
            with self.subTest(stage=stage, label=label):
                self.assertEqual(select_stage(stage, plan, ['Other choice', label]), 1)

    def test_recognizes_complete_paraphrased_actions(self):
        for stage, plan, label in (
            ('company', ROUTES[0], 'Start Threshing on your own'),
            ('company', ('two', 'east', 'smaller'), 'Start Threshing with both squadmates'),
            ('departure', ('two-leave', 'east', 'smaller'), 'Leave both squadmates behind and press on alone'),
            ('direction', ('two', 'west', 'smaller'), 'Travel west alongside both squadmates'),
            ('direction', ('one', 'west', 'smaller'), 'Follow your squadmate west'),
            ('direction', ('two', 'east', 'smaller'), 'Follow your squad east'),
            ('direction', ROUTES[0], 'Follow the roar east'),
            ('sighting', ROUTES[0], 'Avert your gaze and respectfully back away'),
            ('sighting', ROUTES[0], 'Back away with eyes down'),
            ('scream', ROUTES[0], 'Follow the sound of the scream'),
            ('help', ROUTES[0], 'Go to the aid of your squadmate'),
            ('assess', ROUTES[0], 'Take a moment to size up the scene before acting'),
            ('cadet', ROUTES[1], 'Your squadmate is at risk, so rush the larger opponent despite the dagger'),
            ('bullies', ROUTES[0], 'Let your squadmate get revenge'),
            ('fork', ROUTES[0], 'Continue further into the woods'),
            ('tree', ROUTES[0], 'Climb up the tallest tree to get a better view'),
            ('post_tree', ROUTES[0], 'Descend the tree slowly toward the green dragon'),
            ('tree_encounter', ROUTES[0], 'Lower your gaze and remain neutral'),
        ):
            with self.subTest(stage=stage, label=label):
                self.assertEqual(select_stage(stage, plan, ['Other choice', label]), 1)

    def test_single_companion_direction_does_not_select_departure(self):
        east_labels = ('Convince them to head east instead', 'Persuade your squadmate to travel east',
                       'Talk them into going east instead')
        for east_label in east_labels:
            with self.subTest(label=east_label):
                menu = ['Go west with your squadmate', 'Leave your squadmate', east_label]
                self.assertEqual(select_stage('direction', ('one', 'east', 'smaller'), menu), 2)
                self.assertEqual(select_stage('direction', ('one', 'west', 'smaller'), menu), 0)
                self.assertEqual(select_stage('departure', ('one-leave', 'east', 'smaller'), menu), 1)
                for company in ('alone', 'one-leave', 'two-leave'):
                    with self.assertRaises(StoryPositionError):
                        select_stage('direction', (company, 'east', 'smaller'), menu)
        with self.assertRaises(StoryPositionError):
            select_stage('direction', ('two', 'east', 'smaller'), ['Persuade your squadmate to travel east'])

    def test_squad_direction_wording_applies_to_the_two_companion_route(self):
        menu = ['Leave your squadmates', 'Go east with your squad', 'Convince them to head west instead']
        self.assertEqual(select_stage('direction', ('two', 'east', 'smaller'), menu), 1)
        self.assertEqual(select_stage('direction', ('two', 'west', 'smaller'), menu), 2)
        self.assertEqual(select_stage('departure', ('two-leave', 'east', 'smaller'), menu), 0)
        for company in ('alone', 'one', 'one-leave', 'two-leave'):
            with self.subTest(company=company), self.assertRaises(StoryPositionError):
                select_stage('direction', (company, 'east', 'smaller'), menu)

    def test_green_sighting_requires_both_holding_ground_and_lowering_eyes(self):
        plan = ('one', 'east', 'smaller')
        other_choices = ['Lower your eyes and back away', 'Lunge toward your squadmate to protect them']
        for hold_ground in (
            'Hold your ground and lower your eyes',
            'Lower your eyes and hold your ground',
            'Stand your ground while lowering your gaze',
        ):
            with self.subTest(label=hold_ground):
                self.assertEqual(select_stage('sighting', plan, [*other_choices, hold_ground]), 2)
        for unsafe in (
            'Hold your ground',
            'Hold your ground or lower your eyes',
            'Hold your ground and do not lower your eyes',
        ):
            with self.subTest(label=unsafe), self.assertRaises(StoryPositionError):
                select_stage('sighting', plan, [*other_choices, unsafe])

    def test_bigger_cadet_paraphrases_cannot_bypass_assessment_or_mix_targets(self):
        bigger = 'Your squadmate is at risk, so rush the larger opponent despite the dagger'
        for stage, labels in (
            ('assess', [bigger]),
            ('cadet', ['Your squadmate is at risk, so do not rush the larger cadet']),
            ('cadet', ['Charge the bigger cadet or engage the smaller cadet']),
            ('cadet', [bigger, 'Engage the bigger cadet']),
        ):
            with self.subTest(stage=stage, labels=labels), self.assertRaises(StoryPositionError):
                select_stage(stage, ROUTES[1], labels)

    def test_email_fallback_excludes_conflicting_routes_and_protected_choices(self):
        self.assertEqual(reviewable_choices('direction', ROUTES[0], ['West', 'Go east to the thunder']), [2])
        self.assertEqual(reviewable_choices('direction', ROUTES[8], ['Stay put', 'Keep walking', 'Northeast']), [])
        self.assertEqual(reviewable_choices('direction', ROUTES[8], ['Go south where the east path ends']), [])
        self.assertEqual(reviewable_choices('assess', ROUTES[0], ['Do not assess', 'Attack the cadet', 'Draw your weapon']), [])
        self.assertEqual(reviewable_choices('cadet', ROUTES[0], ['Leave the smaller cadet behind']), [])
        self.assertEqual(reviewable_choices('tree', ROUTES[0], ['Continue to the valley', 'Climb down away from the tree']), [])
        self.assertEqual(reviewable_choices('post_tree', ROUTES[0], ['Climb down slowly to pursue the shadow']), [])
        self.assertEqual(reviewable_choices('post_tree', ROUTES[0], ['Climb down toward the orange dragon']), [])

    def test_near_matches_cannot_reverse_or_ambiguate_the_choice(self):
        for stage, labels in (
            ('company', ['Enter with two squadmates']),
            ('direction', ['Go west toward the scent']),
            ('direction', ['Head east away from the roar']),
            ('sighting', ['Lower your eyes and back away']),
            ('assess', ['Do not pause to assess']),
            ('cadet', ['Charge the smaller cadet']),
            ('cadet', ['Engage the smaller cadet', 'Take on the little cadet']),
            ('tree', ['Climb the tallest tree or go to the valley']),
            ('post_tree', ['Climb down slowly to pursue the shadow']),
            ('post_tree', ['Climb down slowly to pursue the orange dragon']),
            ('post_tree', ['Climb down slowly to pursue the green or head to the valley']),
            ('tree_encounter', ['Lower your eyes but keep your gaze on the blue']),
        ):
            with self.subTest(stage=stage, labels=labels), self.assertRaises(StoryPositionError):
                select_stage(stage, ROUTES[0], labels)

    def test_all_twenty_rows_progress_independently_for_all_nine_accounts(self):
        expected = [(company, direction, cadet) for company in COMPANIES
                    for direction, cadet in [('east', 'smaller'), ('east', 'bigger'),
                                             ('west', 'smaller'), ('west', 'bigger')]]
        for plan in expected:
            for account, record in self.state['accounts'].items():
                self.assertEqual(next_route(record), plan)
                attempt = record_attempt(record)
                labels = {entry['stage']: entry['label'] for entry in attempt['accepted']}
                self.assertEqual('departure' in labels, plan[0].endswith('-leave'))
                self.assertIn(plan[1], labels['direction'].lower())
                self.assertIn(labels['cadet'], alternatives('cadet', plan))
                self.cool(account)
        for record in load_state(self.path)['accounts'].values():
            self.assertEqual(list(record['checklist_completed']), [route_key(plan) for plan in expected])
            self.assertEqual(next_route(record), ROUTES[0])
        self.assertEqual(len({record['checklist_completed']['alone/east/smaller']['attempt_id']
                              for record in self.state['accounts'].values()}), 9)

    def test_completion_requires_attributed_accepted_choices_tree_result_and_cooldown(self):
        self.cool(context='already_cooling_on_login')
        self.assertNotIn('checklist_completed', self.record)
        for change in ('missing_assess', 'charge', 'valley', 'center', 'uncertain', 'no_tree_ending', 'cooldown_only'):
            with self.subTest(change=change):
                attempt = record_attempt(self.record)
                accepted = {row['stage']: row for row in attempt['accepted']}
                context = 'after_recorded_ending'
                if change == 'missing_assess':
                    attempt['accepted'].remove(accepted['assess'])
                elif change == 'charge':
                    accepted['assess']['label'] = 'Charge the other cadet'
                elif change == 'valley':
                    accepted['tree']['label'] = 'Continue to valley center'
                elif change == 'center':
                    accepted['direction']['label'] = 'Head toward the center of the forest'
                elif change == 'uncertain':
                    attempt['pending'] = {'stage': 'tree_encounter', 'options': []}
                elif change == 'no_tree_ending':
                    attempt.pop('tree_ending_verified')
                elif change == 'cooldown_only':
                    context = 'already_cooling_on_login'
                self.cool(context=context)
                self.assertNotIn('checklist_completed', self.record)

    def test_spicy_tree_ending_is_eligible(self):
        attempt = record_attempt(self.record)
        attempt['accepted'][-2]['label'] = "Descend quickly in preparation for whatever's coming your way"
        attempt['accepted'][-1]['label'] = 'Jump now and you can land on its back'
        self.cool()
        row = self.record['checklist_completed']['alone/east/smaller']
        self.assertEqual(row['ending'], 'spicy_tree_red')

    def test_early_result_preserves_site_cooldown_and_reports_unverified_route(self):
        from unittest.mock import Mock

        self.state['checklist_replay'] = {'id': 'fixture', 'row': 0}
        attempt = start_attempt(self.record, replay_id='fixture')
        accept_choice(attempt, 'company', 'Enter the valley alone')
        result = Mock()
        result.get_attribute.return_value = '/rotunda'
        page = Mock(url='https://dragonkind.com/play')
        with patch('dragonbot.__main__.click_transition'), patch('dragonbot.__main__.logout_from_profile'):
            with self.assertRaisesRegex(StoryPositionError, 'ended before the assigned route'):
                finish_story_result(page, self.route, self.state, self.account, result)
        self.assertEqual(self.record['next_run'], 14400)
        self.assertNotIn('checklist_completed', self.record)

    def test_credit_and_cooldown_survive_logout_failure_without_double_credit(self):
        from unittest.mock import Mock

        self.record['next_run'] = 16000
        attempt = record_attempt(self.record, ending=False)
        result = Mock()
        result.get_attribute.return_value = '/rotunda'
        page = Mock(url='https://dragonkind.com/play')
        with patch('dragonbot.__main__.click_transition'), \
             patch('dragonbot.__main__.logout_from_profile', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                finish_story_result(page, self.route, self.state, self.account, result)
        self.state = load_state(self.path)
        self.cool(context='already_cooling_on_login')
        saved = load_state(self.path)['accounts'][self.account]
        self.assertEqual(saved['next_run'], 16000)
        self.assertEqual(list(saved['checklist_completed']), ['alone/east/smaller'])
        row = saved['checklist_completed']['alone/east/smaller']
        self.assertEqual(row['attempt_id'], attempt['id'])
        self.assertEqual(row['cooldown_confirmation']['scheduled_next_run'], 16000)
        self.assertNotIn('checklist_attempt', saved)

    def test_ambiguous_and_unrecognized_choices_fail_closed(self):
        plan = ('two-leave', 'east', 'bigger')
        for stage, labels in (
            ('departure', ['Leave them', 'Leave them to die']),
            ('direction', ['Head east with your squadmates', 'Head west toward the scent']),
            ('cadet', ['Ignore Dagger', 'Ignore the dagger']),
            ('cadet', ['Charge the bigger cadet or engage the smaller cadet']),
            ('tree', ['Continue to the valley center']),
        ):
            with self.subTest(stage=stage), self.assertRaises(StoryPositionError):
                select_stage(stage, plan, labels)
