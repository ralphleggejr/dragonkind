import unittest

from dragonbot.blue_route import (BLUE_START, BLUE_TERMINALS, BlueChoice, blue_candidates, blue_expected,
                                 blue_review_candidates, choose_blue, recognized_blue_menu)
from dragonbot.core import StoryPositionError
from dragonbot.threshing_guide import GUIDE, SCENES


class BlueRouteTests(unittest.TestCase):
    def follow_guide_menus(self, stage, scene_ids):
        actions = []
        for scene in scene_ids:
            labels = [choice['label'] for choice in SCENES[scene]['choices']]
            chosen = choose_blue(stage, labels)
            self.assertEqual(chosen.label, labels[chosen.choice_index])
            actions.append(chosen.label)
            stage = chosen.next_stage
        return stage, actions

    def test_both_complete_solo_center_recipes_follow_the_guide(self):
        routes = {route['id']: route for route in GUIDE['routes']}
        for recipe, sighting, branch in (
            ('blue_optimised_brown_ignore', 'brown_sighting_a', ('injured_cadet',)),
            ('blue_optimised_red_assess', 'red_sighting_a',
             ('bully', 'bully_tactics', 'bully_target', 'bully_aftermath', 'fork_in_the_road')),
        ):
            with self.subTest(recipe=recipe):
                stage, actions = self.follow_guide_menus(BLUE_START, (
                    'enter_threshing', 'alone_direction', sighting, 'scream', *branch, 'fork_in_the_forest',
                ))
                self.assertEqual(actions, routes[recipe]['steps'])
                self.assertEqual(stage, 'red_valley_bonding')

    def test_blue_preference_then_all_documented_bonding_choices(self):
        stage, actions = self.follow_guide_menus('red_valley_bonding', (
            'red_valley_bonding', 'red_valley_departure', 'meadow', 'blue_dragon_bonding',
            'blue_dragon_approach', 'blue_dragon_cadet', 'blue_dragon_advance_response',
            'blue_dragon_watch_response', 'blue_dragon_spine_response', 'blue_dragon_purpose', 'blue_dragon_mount',
        ))
        self.assertEqual(actions, [
            'Is not your dragon, leave', 'That was close', 'Approach the Blue', 'Absolutely, Blue Dragon',
            'Hold glare and advance', 'Do nothing', 'Hold glare and watch', 'Straighten your spine',
            'Launch yourself right', 'Bring down an empire', 'Move slowly forward',
        ])
        self.assertEqual(stage, 'blue_result')
        self.assertIn(stage, BLUE_TERMINALS)
        self.assertEqual(blue_expected(stage), ())

    def test_orange_fallback_requires_a_corroborated_meadow(self):
        for labels in (
            ['Approach the Orange'], ['Approach the Orange', 'Approach Blue cautiously'],
            ['Approach the Brown', 'Approach the Orange', 'Approach Blue cautiously'],
        ):
            with self.subTest(labels=labels), self.assertRaises(StoryPositionError):
                choose_blue('meadow', labels)

        orange = choose_blue('meadow', ['Approach the Orange Dragon', 'Approach the Brown Dragon'])
        self.assertEqual(orange, BlueChoice('Approach the Orange Dragon', 'orange_dragon_bonding', 0))
        stage, actions = self.follow_guide_menus(orange.next_stage, ('orange_dragon_bonding', 'orange_dragon_approach'))
        self.assertEqual(actions, ['Absolutely sure Orange', 'Run, this was a mistake'])
        self.assertEqual(stage, 'orange_result')
        self.assertIn(stage, BLUE_TERMINALS)

    def test_blue_preference_ignores_orange_but_holds_on_duplicate_blue_actions(self):
        labels = ['Approach the Brown Dragon', 'Approach the Orange Dragon', 'Approach Blue']
        self.assertEqual(blue_candidates('meadow', labels), [BlueChoice('Approach Blue', 'blue_dragon_bonding', 2)])
        self.assertEqual(choose_blue('meadow', ['Approach the Blue']).next_stage, 'blue_dragon_bonding')
        for labels in (['Approach Blue'], ['Approach the Blue', 'Approach Blue', 'Approach the Orange']):
            with self.subTest(labels=labels), self.assertRaises(StoryPositionError):
                choose_blue('meadow', labels)

    def test_recognizes_observed_variants_and_optional_walk(self):
        stage = choose_blue('alone_direction', ['Head east toward the roar', 'Head toward the center of the forest']).next_stage
        brown = choose_blue(stage, [
            'Run and hope it didn’t see you', 'Lower your eyes and hold still', 'Lower your eyes and turn to face it',
        ])
        self.assertEqual(brown.choice_index, 1)
        stage = choose_blue(brown.next_stage, ['Head deeper into the forest']).next_stage
        self.assertEqual(choose_blue(stage, ['Investigate the scream',
                                           'Keep walking. The cadets are just as dangerous as the dragons today']).next_stage,
                         'injured_cadet')
        self.assertEqual(choose_blue('bully_aftermath', ['End the lives of the bullies yourself']).next_stage,
                         'fork_in_the_road')
        self.assertEqual(choose_blue('fork_in_the_forest', ['Continue toward the center of the valley']).next_stage,
                         'red_valley_bonding')

    def test_rejects_incomplete_or_unrelated_sightings_and_wrong_route_choices(self):
        for stage, labels in (
            ('first_sighting', ['Lower eyes in respect']),
            ('first_sighting', ['Lower eyes in respect', 'Run', 'Approach confidently']),
            ('first_sighting', ['Run', 'Lower eyes and face it', 'Lower eyes and face it']),
            ('first_sighting', ['Lower eyes and retreat', 'Hide behind a boulder', 'Approach confidently']),
            ('brown_after_sighting', ['Investigate the scream']),
            ('injured_cadet', ['Take their weapons', 'Keep going', 'Use their belt as tourniquet']),
            ('red_after_sighting', ['Ignore the scream']),
            ('bully_target', ['Ignore Dagger']),
            ('bully_aftermath', ['The Dragons will sort it']),
            ('fork_in_the_forest', ['…Is that a shadow?', 'Climb the tallest tree']),
            ('blue_dragon_cadet', ['Do nothing', 'Straighten your spine', 'Speak first']),
            ('blue_dragon_mount', ['Do not move slowly forward', 'Seize chance to mount']),
        ):
            with self.subTest(stage=stage, labels=labels), self.assertRaises(StoryPositionError):
                choose_blue(stage, labels)

    def test_injured_cadet_guide_matches_all_three_live_choices_in_any_order(self):
        menu = [option['aliases'][0] for option in SCENES['injured_cadet']['choices']]
        menu.reverse()
        self.assertTrue(recognized_blue_menu('injured_cadet', menu))
        self.assertEqual(choose_blue('injured_cadet', menu), BlueChoice(menu[1], 'fork_in_the_forest', 1))
        self.assertFalse(recognized_blue_menu('injured_cadet', menu[1:]))
        self.assertFalse(recognized_blue_menu('injured_cadet', ['Follow the shadow', *menu[1:]]))

    def test_review_can_offer_only_the_unmatched_option_in_a_verified_menu(self):
        cases = (
            ('first_sighting', ['Run and hope it didn’t see you', 'Look down and stay motionless',
                                'Lower your eyes and turn to face it'], 'brown_after_sighting', 1),
            ('red_after_sighting', ['Go see who screamed',
                                    'Keep walking. The cadets are just as dangerous as the dragons today'], 'bully', 0),
            ('blue_dragon_mount', ['Hold still', 'Take a careful step forward', 'Seize chance to mount'], 'blue_result', 1),
        )
        for stage, labels, next_stage, index in cases:
            with self.subTest(stage=stage):
                self.assertEqual(blue_review_candidates(stage, labels), [BlueChoice(labels[index], next_stage, index)])
                with self.assertRaises(StoryPositionError):
                    choose_blue(stage, labels)

    def test_review_rejects_ambiguous_unrecognized_and_protected_menus(self):
        for stage, labels in (
            ('first_sighting', ['Run', 'Duck', 'Look down and stay motionless']),
            ('blue_dragon_mount', ['Hold still', 'Take a careful step forward', 'Hold still']),
            ('blue_dragon_mount', ['Hold still', 'Take a careful step forward', 'Seize chance to mount', 'Wait']),
            ('blue_dragon_mount', ['Hold still', 'Seize chance to mount', 'Follow the shadow']),
            ('meadow', ['Approach the Brown', 'Something else']),
            ('red_valley_departure', ['Whew']),
        ):
            with self.subTest(stage=stage, labels=labels):
                self.assertEqual(blue_review_candidates(stage, labels), [])


if __name__ == '__main__':
    unittest.main()
