"""Exercise the route labels published in the user's Threshing checklist."""
import random
import unittest
from itertools import product

from dragonbot.checklist import ROUTES, accepted_route_is_complete, reviewable_choices, select_stage, sighting_guidance
from dragonbot.core import StoryPositionError
from dragonbot.review import review_body
from dragonbot.threshing_guide import FIRST_SIGHTINGS, GUIDE, SCENES


GUIDE_GROUPS = (
    ('alone', 'Alone'),
    ('one', 'One squadmate'),
    ('two', 'Two squadmates'),
    ('one-leave', 'One squadmate'),
    ('two-leave', 'Two squadmates'),
)
GUIDE_DIRECTIONS = ('east', 'west')
GUIDE_CADETS = ('smaller', 'bigger')
COMPANION_DIRECTIONS = (
    'Talk them into going east',
    'Go west together',
    'Leave your squadmate',
)
SOLO_DIRECTIONS = (
    'East toward the roar',
    'West toward the smell',
    'Head toward the center of the forest',
)
ASSESS = 'Stop and size it up'
CADET_CHOICES = ('Take on the smaller cadet', 'Charge the bigger cadet anyway')
AFTERMATH = ('Let your squadmate get revenge', 'Leave them for the dragons', 'Finish them yourself')
TREE = 'Find the tallest tree and climb for a better view'


class GuideRoutes(unittest.TestCase):
    def setUp(self):
        self.shuffle = random.Random(418).shuffle

    def assert_choice(self, stage, plan, menu, wanted):
        labels = list(menu)
        self.shuffle(labels)
        self.assertEqual(labels[select_stage(stage, plan, labels)], wanted)

    def test_all_twenty_prerequisites_follow_the_guide_in_order(self):
        scenarios = list(product(GUIDE_GROUPS, GUIDE_DIRECTIONS, GUIDE_CADETS))
        self.assertEqual(ROUTES, tuple((company, direction, cadet)
                                      for (company, _), direction, cadet in scenarios))
        for (company, company_label), direction, cadet in scenarios:
            plan = (company, direction, cadet)
            with self.subTest(plan=plan):
                self.assert_choice('company', plan, ('Alone', 'One squadmate', 'Two squadmates'),
                                   company_label)
                if company.endswith('-leave'):
                    self.assert_choice('departure', plan, COMPANION_DIRECTIONS, 'Leave your squadmate')
                directions = COMPANION_DIRECTIONS if company in ('one', 'two') else SOLO_DIRECTIONS
                direction_label = directions[GUIDE_DIRECTIONS.index(direction)]
                self.assert_choice('direction', plan, directions, direction_label)
                self.assert_choice('scream', plan, ('Check on the scream', 'Keep walking'),
                                   'Check on the scream')
                self.assert_choice('help', plan, ('Help your squadmate', 'Keep moving'),
                                   'Help your squadmate')
                self.assert_choice('assess', plan, (ASSESS, 'Charge the smaller cadet', CADET_CHOICES[1]),
                                   ASSESS)
                self.assert_choice('cadet', plan, CADET_CHOICES, CADET_CHOICES[GUIDE_CADETS.index(cadet)])
                self.assert_choice('bullies', plan, AFTERMATH, AFTERMATH[0])
                self.assert_choice('fork', plan, ('East', 'West', 'Deeper into the forest'),
                                   'Deeper into the forest')
                self.assert_choice('tree', plan, (TREE, 'Head to the valley'), TREE)

    def test_credit_accepts_direct_scream_and_still_requires_route_choices(self):
        for (company, company_label), direction, cadet in product(GUIDE_GROUPS, GUIDE_DIRECTIONS, GUIDE_CADETS):
            plan = (company, direction, cadet)
            directions = COMPANION_DIRECTIONS if company in ('one', 'two') else SOLO_DIRECTIONS
            choices = [('company', company_label)]
            if company.endswith('-leave'):
                choices.append(('departure', 'Leave your squadmate'))
            choices.extend([
                ('direction', directions[GUIDE_DIRECTIONS.index(direction)]),
                ('sighting', 'Lower your eyes'),
                ('scream', 'Check on the scream'),
                ('help', 'Help your squadmate'),
                ('assess', ASSESS),
                ('cadet', CADET_CHOICES[GUIDE_CADETS.index(cadet)]),
                ('bullies', AFTERMATH[1]),
                ('fork', 'West'),
                ('tree', TREE),
                ('post_tree', 'Climb down slowly to pursue the green'),
                ('tree_encounter', 'Lower your eyes but keep your body neutral, letting them decide'),
            ])
            accepted = [{'stage': stage, 'label': label} for stage, label in choices]
            with self.subTest(plan=plan):
                self.assertTrue(accepted_route_is_complete(plan, accepted))
                for required in ('direction', 'sighting', 'scream', 'assess', 'cadet', 'tree'):
                    self.assertFalse(accepted_route_is_complete(
                        plan, [entry for entry in accepted if entry['stage'] != required]))

    def test_contextual_directions_require_keeping_companions(self):
        for direction in GUIDE_DIRECTIONS:
            for company in ('alone', 'one-leave', 'two-leave'):
                with self.subTest(company=company, direction=direction), self.assertRaises(StoryPositionError):
                    select_stage('direction', (company, direction, 'smaller'), COMPANION_DIRECTIONS)

    def test_immediate_charge_is_not_an_assessment(self):
        for charge in ('Charge the smaller cadet', 'Charge the bigger cadet', CADET_CHOICES[1]):
            with self.subTest(charge=charge), self.assertRaises(StoryPositionError):
                select_stage('assess', ('alone', 'east', 'bigger'), [charge])

    def test_each_documented_aftermath_and_second_direction_are_accepted(self):
        plan = ('one', 'east', 'smaller')
        for stage, labels in (('bullies', AFTERMATH), ('fork', ('East', 'West', 'Deeper into the forest'))):
            for label in labels:
                with self.subTest(stage=stage, label=label):
                    self.assert_choice(stage, plan, (label, 'Unrelated choice'), label)

    def test_prefers_the_known_hold_still_action_in_the_guide_sighting(self):
        self.assert_choice('sighting', ('one', 'east', 'smaller'), (
            'Back away with eyes down',
            'Hold still with eyes down',
            'Protect your squadmate',
        ), 'Hold still with eyes down')

    def test_squad_sighting_aliases_preserve_the_action_and_existing_preference(self):
        plan = ('two', 'east', 'smaller')
        for choices in (('Retreat and lower your eyes', 'Retreat and keep your eyes on it'),
                        ('Jump behind the nearest boulder', 'Jump onto the nearest boulder')):
            self.assert_choice('sighting', plan, choices[::-1], choices[0])
            with self.assertRaises(StoryPositionError):
                select_stage('sighting', plan, choices[1:])
            brown = 'Lower your eyes and turn to face it'
            self.assert_choice('sighting', plan, (*choices, brown), brown)
            green = 'Hold your ground and lower your eyes'
            self.assert_choice('sighting', plan, (*choices, green), green)

    def test_brown_sighting_with_two_squadmates_helps_the_squadmate(self):
        plan = ('two', 'west', 'smaller')
        unsafe = ('STAND ON YOUR OWN', 'STAY COMPLETELY STILL')
        help_choice = 'HELP YOUR SQUADMATE UP'
        self.assert_choice('sighting', plan, (*unsafe, help_choice), help_choice)
        with self.assertRaises(StoryPositionError):
            select_stage('sighting', plan, unsafe)
        with self.assertRaises(StoryPositionError):
            select_stage('help', plan, (help_choice,))

    def test_reference_has_unique_scene_ids_and_resolvable_branch_links(self):
        self.assertEqual(len(SCENES), len(GUIDE['scenes']))
        self.assertGreaterEqual(len(SCENES), 80)
        for scene in GUIDE['scenes']:
            labels = [option['label'] for option in scene['choices']]
            self.assertTrue(labels or scene.get('prompt') or scene.get('outcome'), scene['id'])
            self.assertEqual(len(set(labels)), len(labels), scene['id'])
            for entry in (scene, *scene['choices']):
                targets = entry.get('next', [])
                for target in [targets] if isinstance(targets, str) else targets:
                    self.assertIn(target, SCENES, scene['id'])
        self.assertEqual(len(GUIDE['routes']), 4)

    def test_reference_sighting_menus_select_documented_surviving_choices(self):
        self.assertEqual(len(FIRST_SIGHTINGS), 12)
        for scene in FIRST_SIGHTINGS:
            with self.subTest(scene=scene['id']):
                outcomes = {option['label']: option['outcome'] for option in scene['choices']}
                menu = list(outcomes)
                self.shuffle(menu)
                plan = (scene['company'], 'west', 'smaller')
                choice = menu[select_stage('sighting', plan, menu)]
                self.assertNotIn('Incinerated', outcomes[choice])

    def test_sighting_guidance_keeps_same_labels_separate_by_company(self):
        menu = ['Meet its gaze', 'Hide behind a tree', 'Lower eyes in respect']
        alone = sighting_guidance(('alone', 'east', 'smaller'), menu)
        with_one = sighting_guidance(('one', 'west', 'smaller'), menu)
        self.assertEqual(alone[1]['outcome'], 'Dragon leaves')
        self.assertEqual(with_one[1]['outcome'], 'Incinerated 50/50?')
        self.assertEqual(sighting_guidance(('two', 'west', 'smaller'), menu), ())
        self.assertEqual(sighting_guidance(('alone', 'east', 'smaller'), menu[:2]), ())

    def test_review_email_uses_the_guide_for_the_complete_live_brown_menu(self):
        route = ('two', 'west', 'smaller')
        options = ['STAY COMPLETELY STILL', 'HELP YOUR SQUADMATE UP', 'STAND ON YOUR OWN']
        allowed = reviewable_choices('sighting', route, options)
        body = review_body({'account': 'reader@example.test', 'reason': 'Sighting required review',
                            'stage': 'sighting', 'route': route, 'options': options,
                            'allowed': allowed, 'details': None})
        self.assertEqual(allowed, [2])
        self.assertIn('2. HELP YOUR SQUADMATE UP — Guide: You survive and go alone', body)
        self.assertIn('1. STAY COMPLETELY STILL — Guide: Incinerated (unavailable for approval)', body)
