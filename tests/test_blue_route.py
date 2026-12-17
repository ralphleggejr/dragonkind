import unittest

from dragonbot.blue_route import (BLUE_START, BLUE_TERMINALS, BlueChoice, blue_candidates, blue_expected, blue_guide_fallback,
                                 blue_review_candidates, choose_blue, recognized_blue_menu, recognized_post_red_meadow)
from dragonbot.core import StoryPositionError
from dragonbot.threshing_guide import GUIDE, SCENES


class BlueRouteTests(unittest.TestCase):
    def follow_guide_menus(self, stage, scene_ids, *, target='blue'):
        actions = []
        for scene in scene_ids:
            labels = [choice['label'] for choice in SCENES[scene]['choices']]
            chosen = choose_blue(stage, labels, target=target)
            self.assertEqual(chosen.label, labels[chosen.choice_index])
            actions.append(chosen.label)
            stage = chosen.next_stage
        return stage, actions

    def test_solo_center_recipes_follow_the_guide_and_recorded_fight(self):
        routes = {route['id']: route for route in GUIDE['routes']}
        fight = ('bully', 'bully_tactics', 'bully_target', 'bully_aftermath', 'fork_in_the_road')
        for recipe, target, sighting, branch in (
            ('blue_optimised_brown_ignore', 'brown', 'brown_sighting_a', ('injured_cadet',)),
            ('blue_optimised_brown_investigate', 'blue', 'brown_sighting_a', fight),
            ('blue_optimised_red_assess', 'blue', 'red_sighting_a', fight),
        ):
            with self.subTest(recipe=recipe):
                stage, actions = self.follow_guide_menus(BLUE_START, (
                    'enter_threshing', 'alone_direction', sighting, 'scream', *branch, 'fork_in_the_forest',
                ), target=target)
                expected = routes[recipe]['steps'].copy()
                if recipe == 'blue_optimised_brown_investigate':
                    after_help = expected.index('Help them') + 1
                    expected[after_help:after_help] = ['Assess the situation', 'Engage Smaller Cadet']
                self.assertEqual(actions, expected)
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

    def test_brown_target_uses_highlighted_tail_bonding_path(self):
        stage, actions = self.follow_guide_menus('red_valley_bonding', (
            'red_valley_bonding', 'red_valley_departure', 'meadow', 'brown_dragon_bonding',
            'brown_dragon_confirmation', 'brown_dragon_chase', 'brown_dragon_tail_mount',
            'brown_dragon_tail_response',
        ), target='brown')
        self.assertEqual(actions, [
            'Is not your dragon, leave', 'That was close', 'Approach the Brown', 'Run after the Brown',
            'Your heart is sure.', 'Mount the Brown’s tail', 'Throw your weight', 'You’ll charm it',
        ])
        self.assertIn(stage, BLUE_TERMINALS)
        self.assertEqual(stage, 'brown_result')
        self.assertEqual(blue_expected(stage, target='brown'), ())

    def test_meadow_selects_the_configured_target_and_never_substitutes_for_brown(self):
        orange = 'Approach the Orange'
        brown = 'Approach the Brown'
        blue = 'Approach the Blue'
        self.assertEqual(blue_expected('meadow', target='brown'), (brown,))
        self.assertEqual(choose_blue('meadow', [orange, brown]).label, orange)
        self.assertEqual(choose_blue('meadow', [blue, orange, brown]).label, blue)
        for labels in ([orange, brown], [blue, orange, brown], [brown, blue, orange]):
            self.assertEqual(choose_blue('meadow', labels, target='brown').label, brown)
            self.assertTrue(recognized_blue_menu('meadow', labels, target='brown'))
        for labels in ([blue, orange], [brown], [brown, orange, 'Attack the Blue dragon'],
                       [brown, orange, 'Follow the shadow'], [brown, 'Approach the Brown Dragon', orange]):
            with self.subTest(labels=labels), self.assertRaises(StoryPositionError):
                choose_blue('meadow', labels, target='brown')
        with self.assertRaises(StoryPositionError):
            choose_blue('meadow', [blue, brown, orange, 'Follow the shadow'])

    def test_reworded_blue_confirmation_matches_by_intent_in_any_order(self):
        stage = 'blue_dragon_bonding'
        labels = ['No. I have better odds with the Orange', 'Yes, this is my moment',
                  'Nope. I’d rather live bonded to a Brown than die pursuing a Blue']
        self.assertTrue(recognized_blue_menu(stage, labels))
        self.assertEqual(blue_guide_fallback(stage, labels, self.fail),
                         (BlueChoice(labels[1], 'blue_dragon_approach', 1), 'guide'))
        self.assertEqual(blue_guide_fallback(stage, labels, self.fail, target='brown'),
                         (BlueChoice(labels[2], 'brown_dragon_bonding', 2), 'guide'))
        for refusal in ('Absolutely not', 'Yes, switch to Brown'):
            labels[1] = refusal
            self.assertIsNone(blue_guide_fallback(stage, labels)[0])

    def test_blue_approach_distinguishes_advancing_with_eyes_lowered(self):
        stage = 'blue_dragon_approach'
        advance = "Hold the Blue's glare and advance!"
        halt = 'Halt your approach and lower your eyes'
        lowered = 'Keep moving forward with your eyes lowered'
        labels = [lowered, halt, advance]
        self.assertEqual(choose_blue(stage, labels), BlueChoice(advance, 'blue_dragon_cadet', 2))
        self.assertTrue(recognized_blue_menu(stage, labels))
        self.assertFalse(recognized_blue_menu(stage, [lowered, advance]))
        for menu in ([lowered, advance, 'Hold glare and advance'], [advance, halt, 'Follow the shadow']):
            with self.subTest(menu=menu):
                self.assertFalse(recognized_blue_menu(stage, menu))
                with self.assertRaises(StoryPositionError):
                    choose_blue(stage, menu)
        for conflict in ('Hold the Blue’s glare and watch', 'Do not hold the Blue’s glare and advance',
                         'Move forward with your eyes lowered'):
            with self.subTest(conflict=conflict):
                menu = [conflict, halt, lowered]
                self.assertFalse(recognized_blue_menu(stage, menu))
                self.assertEqual(blue_review_candidates(stage, menu), [])
                self.assertEqual(blue_guide_fallback(stage, menu, lambda *_: (0, 1, 2)), (None, 'openai'))

    def test_blue_gaze_paraphrases_preserve_the_action_without_an_advisor(self):
        for stage, action, others, next_stage in (
            ('blue_dragon_approach', 'Hold the Blue Dragon’s gaze and step closer',
             ['Halt your approach and lower your eyes', 'Keep moving forward with your eyes lowered'], 'blue_dragon_cadet'),
            ('blue_dragon_advance_response', 'Hold the Blue’s glare and watch',
             ['Help the cadet', 'Lower your eyes'], 'blue_dragon_watch_response'),
            ('blue_dragon_advance_response', "Hold the dragon's gaze and watch while it crushes the cadet",
             ['Prove your honour by helping the cadet', 'Lower your gaze for the cadet’s dignity'],
             'blue_dragon_watch_response'),
        ):
            with self.subTest(stage=stage):
                labels = [others[0], action, others[1]]
                self.assertEqual(blue_guide_fallback(stage, labels), (BlueChoice(action, next_stage, 1), 'guide'))

    def test_live_blue_watch_menu_separates_watching_from_helping_or_looking_away(self):
        stage = 'blue_dragon_advance_response'
        watch = "Hold the dragon's glare and watch as it crushes the cadet to death."
        help_cadet = 'Show your honor by helping the cadet'
        lower = 'Lower your eyes for the cadet’s dignity'
        menu = [lower, watch, help_cadet]
        self.assertEqual(choose_blue(stage, menu), BlueChoice(watch, 'blue_dragon_watch_response', 1))
        self.assertTrue(recognized_blue_menu(stage, menu))
        self.assertFalse(recognized_blue_menu(stage, menu[:2]))
        self.assertFalse(recognized_blue_menu(stage, menu, target='brown'))
        for invalid in ([watch, 'Hold glare and watch', lower], [watch, help_cadet, 'Follow the shadow']):
            self.assertFalse(recognized_blue_menu(stage, invalid))
            with self.assertRaises(StoryPositionError):
                choose_blue(stage, invalid)
        for conflict in ('Hold the dragon’s glare and advance', 'Do not hold the dragon’s glare and watch',
                         'Hold the dragon’s glare and watch, then help the cadet', 'Watch with your eyes lowered'):
            with self.subTest(conflict=conflict):
                menu = [lower, help_cadet, conflict]
                self.assertFalse(recognized_blue_menu(stage, menu))
                self.assertEqual(blue_review_candidates(stage, menu), [])
                self.assertEqual(blue_guide_fallback(stage, menu, lambda *_: (0, 1, 2)), (None, 'openai'))

    def test_blue_spine_menu_waits_for_the_dragon_and_does_not_repeat_do_nothing(self):
        stage = 'blue_dragon_watch_response'
        wait = 'Straighten your spine and wait for it to speak'
        speak = 'Speak first, claiming the dragon as yours'
        nothing = "Do nothing. It's worked so far"
        labels = [speak, wait, nothing]
        expected = BlueChoice(wait, 'blue_dragon_spine_response', 1)
        self.assertEqual(choose_blue(stage, labels), expected)
        self.assertEqual(blue_review_candidates(stage, labels), [expected])
        self.assertTrue(recognized_blue_menu(stage, labels))
        self.assertFalse(recognized_blue_menu(stage, labels, target='brown'))
        self.assertFalse(recognized_blue_menu('blue_dragon_cadet', labels))
        self.assertEqual(blue_candidates('blue_dragon_cadet', labels), [])
        for menu in ([wait, nothing], [wait, 'Straighten your spine', nothing], [wait, speak, 'Follow the shadow']):
            self.assertFalse(recognized_blue_menu(stage, menu))
        for conflict in ('Straighten your spine and speak first', 'Do not straighten your spine',
                         'Claim the dragon as yours', 'Stand tall and speak before it does'):
            with self.subTest(conflict=conflict):
                menu = [conflict, speak, nothing]
                self.assertFalse(recognized_blue_menu(stage, menu))
                self.assertEqual(blue_review_candidates(stage, menu), [])
                self.assertEqual(blue_guide_fallback(stage, menu, lambda *_: (0, 1, 2)), (None, 'openai'))

    def test_final_blue_choices_require_the_correct_action_and_direction(self):
        cases = (
            ('blue_dragon_watch_response', 'Stand tall and wait for the dragon to speak first',
             ['Speak first and claim the dragon', 'Do nothing'], 'blue_dragon_spine_response', 'Stand tall and speak first'),
            ('blue_dragon_spine_response', 'Throw yourself to the right to dodge the blow',
             ['Hold steady'], 'blue_dragon_purpose', 'Launch yourself to the left'),
            ('blue_dragon_purpose', 'To bring down an empire',
             ['I want revenge', 'Defend the helpless', 'You already know'], 'blue_dragon_mount', 'To protect the empire'),
            ('blue_dragon_mount', 'Move forward slowly, one step at a time',
             ['Hold still', 'Seize chance to mount'], 'blue_result', 'Move forward quickly'),
        )
        for stage, action, others, next_stage, wrong in cases:
            with self.subTest(stage=stage):
                labels = [action, *others]
                self.assertEqual(blue_guide_fallback(stage, labels), (BlueChoice(action, next_stage, 0), 'guide'))
                self.assertTrue(recognized_blue_menu(stage, labels))
                self.assertFalse(recognized_blue_menu(stage, [wrong, *others]))
                self.assertFalse(recognized_blue_menu(stage, [action, *others[:-1], 'Unfamiliar choice']))

    def test_brown_target_can_take_the_documented_crossover_at_blue_confirmation(self):
        stage = 'blue_dragon_bonding'
        labels = ['Change to Orange', 'Change to Brown', 'Absolutely, Blue Dragon']
        self.assertEqual(choose_blue(stage, labels, target='brown'),
                         BlueChoice(labels[1], 'brown_dragon_bonding', 1))
        self.assertEqual(choose_blue(stage, labels).label, labels[2])
        self.assertTrue(recognized_blue_menu(stage, labels, target='brown'))
        with self.assertRaises(StoryPositionError):
            choose_blue(stage, [labels[0], labels[2]], target='brown')

    def test_brown_target_scopes_guide_and_review_to_its_own_route(self):
        labels = ['Approach the Blue', 'Approach the Orange', 'Walk toward the Brown dragon']
        self.assertEqual(blue_guide_fallback('meadow', labels, self.fail, target='brown'),
                         (BlueChoice(labels[2], 'brown_dragon_bonding', 2), 'guide'))
        self.assertTrue(recognized_blue_menu('meadow', labels, target='brown'))
        self.assertEqual(blue_guide_fallback('meadow', ['Hide from the Brown dragon', 'Approach the Orange'],
                                            lambda *_: (0, 1), target='brown'), (None, 'openai'))
        labels = ['Wait for a better angle', 'Fling your whole body into the effort']
        stage = 'brown_dragon_tail_mount'

        def advice(*_):
            return (1, 0)

        choice = BlueChoice(labels[1], 'brown_dragon_tail_response', 1)
        self.assertEqual(blue_review_candidates(stage, labels, target='brown'), [choice])
        self.assertEqual(blue_guide_fallback(stage, labels, advice, target='brown'), (choice, 'openai'))
        self.assertEqual(blue_guide_fallback(stage, [labels[0], 'Cling in place'], advice, target='brown'),
                         (None, 'openai'))
        self.assertEqual(blue_review_candidates(stage, labels), [])
        self.assertEqual(blue_guide_fallback(stage, labels, self.fail), (None, None))
        self.assertFalse(recognized_blue_menu(stage, ['Wait for a better angle', 'Throw your weight']))
        self.assertEqual(blue_expected('orange_dragon_bonding', target='brown'), ())
        for stage, labels in (('blue_dragon_mount', ['Move slowly forward']),
                              ('orange_dragon_bonding', ['Absolutely sure Orange']),
                              ('brown_dragon_tail_response', ['Hope for a clean death', 'You’ll charm it', 'Follow the shadow'])):
            with self.subTest(stage=stage), self.assertRaises(StoryPositionError):
                choose_blue(stage, labels, target='brown')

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

    def test_live_orange_confirmation_selects_only_the_positive_choice(self):
        stage = 'orange_dragon_bonding'
        decline = 'ON SECOND THOUGHT, A NICE BROWN SOUNDS GREAT'
        confirm = 'ABSOLUTELY. I HAVE A FEELING THIS IS MY DRAGON'
        labels = [decline, confirm]
        choice = BlueChoice(confirm, 'orange_dragon_approach', 1)
        self.assertEqual(choose_blue(stage, labels), choice)
        self.assertEqual(blue_review_candidates(stage, labels), [choice])
        self.assertTrue(recognized_blue_menu(stage, labels))
        self.assertTrue(recognized_blue_menu(stage, labels[::-1]))
        with self.assertRaises(StoryPositionError):
            choose_blue(stage, [decline])

    def test_post_red_meadow_recognition_requires_the_complete_documented_menu(self):
        brown, orange, blue = 'Approach the Brown', 'Approach the Orange', 'Approach the Blue'
        for labels in ([orange, brown], [blue, orange, brown],
                       ['Approach the Orange Dragon', 'Walk toward the Blue dragon', 'Head toward the Brown dragon']):
            with self.subTest(labels=labels):
                self.assertTrue(recognized_post_red_meadow(labels))
        for labels in ([], [brown], [blue, brown], [blue, orange], [brown, orange, 'Take a break'],
                       [brown, orange, 'Approach the Brown Dragon'], [brown, orange, 'Follow the shadow'],
                       [brown, orange, 'Attack the Blue dragon'], [brown, 'Hide from the Orange dragon']):
            with self.subTest(labels=labels):
                self.assertFalse(recognized_post_red_meadow(labels))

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
        for target, selected, next_stage in (('blue', 0, 'bully'), ('brown', 1, 'injured_cadet')):
            with self.subTest(target=target):
                labels = ['Investigate the scream', 'Keep walking. The cadets are just as dangerous as the dragons today']
                walk = choose_blue(brown.next_stage, ['Head deeper into the forest'], target=target)
                self.assertEqual(walk.next_stage, 'brown_scream')
                expected = BlueChoice(labels[selected], next_stage, selected)
                self.assertEqual(choose_blue(brown.next_stage, labels, target=target), expected)
                self.assertEqual(choose_blue(walk.next_stage, labels, target=target), expected)
                self.assertEqual(blue_review_candidates(walk.next_stage, labels, target=target), [expected])
        self.assertEqual(choose_blue('bully_aftermath', ['End the lives of the bullies yourself']).next_stage,
                         'fork_in_the_road')
        self.assertEqual(choose_blue('fork_in_the_forest', ['Continue toward the center of the valley']).next_stage,
                         'red_valley_bonding')

    def test_live_red_sighting_recognizes_the_saved_menu_and_only_selects_respect(self):
        stage = 'first_sighting'
        respect = 'LOWER YOUR EYES IN RESPECT'
        menu = ['SHOW YOUR BRAVERY BY MEETING ITS GAZE', respect, 'HIDE BEHIND A TREE']
        for target in ('blue', 'brown'):
            for labels in (menu, menu[1:] + menu[:1]):
                with self.subTest(target=target, labels=labels):
                    choice = BlueChoice(respect, 'red_after_sighting', labels.index(respect))
                    self.assertEqual(choose_blue(stage, labels, target=target), choice)
                    self.assertEqual(blue_review_candidates(stage, labels, target=target), [choice])
                    self.assertTrue(recognized_blue_menu(stage, labels, target=target))
                    scream = ['Ignore the scream', 'Investigate the scream']
                    self.assertEqual(choose_blue(choice.next_stage, scream, target=target).next_stage, 'bully')
                    walk = choose_blue(choice.next_stage, ['Head deeper into the forest'], target=target)
                    self.assertEqual(choose_blue(walk.next_stage, scream, target=target).next_stage, 'bully')

    def test_sighting_decoy_paraphrases_require_a_complete_unique_guide_menu(self):
        for labels, next_stage in (
            (['Show your courage by meeting its gaze', 'Lower your eyes in respect',
              'Take cover behind the closest tree'], 'red_after_sighting'),
            (['Look down and turn to face it', 'Lower your eyes and hold still',
              'Flee and hope the dragon didn’t notice you'], 'brown_after_sighting'),
        ):
            with self.subTest(labels=labels):
                self.assertEqual(blue_guide_fallback('first_sighting', labels, self.fail),
                                 (BlueChoice(labels[1], next_stage, 1), 'guide'))
                self.assertTrue(recognized_blue_menu('first_sighting', labels))

        gaze = 'Show your bravery by meeting its gaze'
        respect = 'Lower your eyes in respect'
        tree = 'Hide behind a tree'
        for labels in ([gaze, respect, 'Hide behind a boulder'], [gaze, tree, 'Lower your eyes in respect and retreat'],
                       [tree, respect, 'Duck behind a tree'], [gaze, respect],
                       [gaze, respect, tree, 'Follow the shadow']):
            with self.subTest(labels=labels):
                self.assertEqual(blue_guide_fallback('first_sighting', labels), (None, None))
                self.assertFalse(recognized_blue_menu('first_sighting', labels))
                self.assertEqual(blue_review_candidates('first_sighting', labels), [])

    def test_rejects_incomplete_or_unrelated_sightings_and_wrong_route_choices(self):
        for stage, labels in (
            ('first_sighting', ['Lower eyes in respect']),
            ('first_sighting', ['Lower eyes in respect', 'Run', 'Approach confidently']),
            ('first_sighting', ['Run', 'Lower eyes and face it', 'Lower eyes and face it']),
            ('first_sighting', ['Lower eyes and retreat', 'Hide behind a boulder', 'Approach confidently']),
            ('brown_after_sighting', ['Ignore the scream']),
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

    def test_local_wording_match_requires_the_action_and_known_alternatives(self):
        labels = ['Hold still', 'Very slowly move forward now', 'Seize chance to mount']
        stage = 'blue_dragon_mount'
        self.assertEqual(blue_guide_fallback(stage, labels, self.fail),
                         (BlueChoice(labels[1], 'blue_result', 1), 'guide'))
        self.assertTrue(recognized_blue_menu(stage, labels))
        for other in ('Never move slowly forward', 'Move slowly backward', 'Move slowly forward or retreat'):
            self.assertIsNone(blue_guide_fallback(stage, [labels[0], other, labels[2]])[0])
        self.assertIsNone(blue_guide_fallback(stage, ['Wait here', *labels[1:]])[0])

    def test_guide_matches_paraphrases_in_complete_menus_without_an_api_call(self):
        cases = (
            ('first_sighting', ['Run', 'Look down and stay motionless', 'Lower eyes and face it'], 'brown_after_sighting', 1),
            ('red_valley_bonding', ['This is not your dragon. Back away.', 'Is your dragon'], 'red_valley_departure', 0),
            ('blue_dragon_mount', ['Hold still', 'Take a careful step forward', 'Seize chance to mount'], 'blue_result', 1),
            ('meadow', ['Walk toward the Blue dragon', 'Approach the Orange', 'Approach the Brown'], 'blue_dragon_bonding', 0),
        )
        for stage, labels, next_stage, index in cases:
            with self.subTest(stage=stage):
                self.assertEqual(blue_guide_fallback(stage, labels, self.fail),
                                 (BlueChoice(labels[index], next_stage, index), 'guide'))
                self.assertTrue(recognized_blue_menu(stage, labels))

    def test_advisor_must_preserve_known_choices_and_cannot_override_the_route(self):
        labels = ['Hold still', 'Edge forward with care', 'Seize chance to mount']
        stage = 'blue_dragon_mount'
        calls = []

        def advise(scene, guide_labels, visible):
            calls.append((scene, guide_labels, visible))
            return (2, 1, 0)

        self.assertEqual(blue_guide_fallback(stage, labels, advise), (BlueChoice(labels[1], 'blue_result', 1), 'openai'))
        self.assertEqual(calls, [(stage, ('Seize chance to mount', 'Move slowly forward', 'Hold still'), tuple(labels))])
        for wrong_mapping in (None, (1, 2, 0), (2, 1, 1)):
            self.assertEqual(blue_guide_fallback(stage, labels, lambda *_: wrong_mapping), (None, 'openai'))
        for label in ('Do not move slowly forward', 'Move forward quickly'):
            menu = [labels[0], label, labels[2]]
            self.assertEqual(blue_guide_fallback(stage, menu, advise), (None, 'openai'))
            self.assertEqual(blue_review_candidates(stage, menu), [])

    def test_advisor_cannot_choose_from_a_shadow_or_incomplete_menu_or_disguise_blue_as_orange(self):
        for labels in (['Hold still', 'Edge forward'], ['Follow the shadow', 'Hold still', 'Seize chance to mount'],
                       ['Hold still', 'Hold still', 'Edge forward']):
            self.assertEqual(blue_guide_fallback('blue_dragon_mount', labels, self.fail), (None, None))
        labels = ['Approach the Brown', 'Step up to the Blue dragon']
        self.assertEqual(blue_guide_fallback('meadow', labels, lambda *_: (0, 1)),
                         (BlueChoice(labels[1], 'blue_dragon_bonding', 1), 'openai'))
        self.assertEqual(blue_guide_fallback('meadow', ['Approach the Brown', 'Attack the Blue dragon'],
                                            lambda *_: (0, 1)), (None, 'openai'))
        self.assertEqual(blue_guide_fallback('meadow', ['Approach the Brown', 'Step up to the dragon'], self.fail),
                         (None, None))

    def test_model_mapping_cannot_invert_the_gaze_or_red_valley_actions(self):
        labels = ['Lower gaze, halt advance', 'Advance while looking away', 'Lower gaze, advance']
        self.assertEqual(blue_guide_fallback('blue_dragon_approach', labels, lambda *_: (1, 0, 2)), (None, 'openai'))
        labels = ['Is your dragon', 'This is your dragon! Leave now to get ready to bond']
        self.assertEqual(blue_guide_fallback('red_valley_bonding', labels, lambda *_: (0, 1)), (None, 'openai'))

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
