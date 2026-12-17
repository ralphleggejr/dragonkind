from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, sync_playwright

from dragonbot.__main__ import (BlueShadowReview, blue_menu_snapshot, configure_page, continue_story_narrative,
                               follow_blue_route, observe_blue_meadow, poll_route_review, report_play_failure,
                               story_control_snapshot, tree_choice_group)
from dragonbot.blue_report import begin_blue_round, record_blue_result
from dragonbot.core import StoryPositionError


ACCOUNT = 'reader@example.test'
ROUTE = {'blue_mode': True, 'accounts': [ACCOUNT], 'cooldown_seconds': 14400}
BURN_NOTICE = 'Brush off the burn, read up on the Guide to Dragonkind, and come back in a few hours.'
BURN_FOLLOWUP = 'Your dragon still waits for you in the Threshing Valley.'
BLUE_SUCCESS = 'You bonded with a Blue dragon.'
BROWN_SUCCESS = 'You bonded with a Brown dragon.'
PROLOGUE = ('Continue', 'Entering this valley assures one of two fates.')

# Each menu contains its real alternatives, including the second, fatal "Do nothing".
# Expected choices stay independent of their order in the browser.
ENTRY_CHOICES = [
    ('Enter the valley alone', ['Enter with two of your squadmates', 'Enter the valley alone',
                                'Enter with one of your squadmates']),
    ('Head toward the center of the forest', ['Head west toward the scent', 'Head east toward the roar',
                                             'Head toward the center of the forest']),
]
ACCEPTED_ALONE_CENTER = [
    {'stage': 'enter_threshing', 'label': 'ENTER THE VALLEY ALONE'},
    {'stage': 'alone_direction', 'label': 'HEAD TOWARD THE CENTER OF THE FOREST'},
]
BROWN_SIGHTING = (
    'Lower your eyes and hold still',
    ['Lower your eyes and turn to face it', 'Lower your eyes and hold still', 'Run and hope it didn’t see you'],
)
DEEPER_INTO_FOREST = ('Head deeper into the forest', ['Head deeper into the forest'])
BROWN_TARGET_RECIPE = [
    BROWN_SIGHTING,
    DEEPER_INTO_FOREST,
    ('Keep walking. The cadets are just as dangerous as the dragons today',
     ['Investigate the scream', 'Keep walking. The cadets are just as dangerous as the dragons today']),
    ('KEEP GOING. CLEARLY THEY’VE BEEN FOUND LACKING AND WEAK RIDERS THREATEN THE WING', [
        'TAKE THE CADET’S WEAPONS AND CONTINUE ALONG YOUR WAY. GOOD STEEL SHOULDN’T GO TO WASTE',
        'USE THE CADET’S OWN BELT AS A TOURNIQUET TO STAUNCH THE BLOOD FLOW AND WAIT FOR A WINGLEADER TO COME ALONG',
        'KEEP GOING. CLEARLY THEY’VE BEEN FOUND LACKING AND WEAK RIDERS THREATEN THE WING',
    ]),
]
RED_RECIPE = [
    ('Lower your eyes in respect', ['Meet its gaze', 'Lower your eyes in respect', 'Hide behind a tree']),
    ('Investigate the scream', ['Keep walking. The cadets are just as dangerous as the dragons today',
                              'Investigate the scream']),
    ('Help your squadmate', ['Leave them', 'Help your squadmate']),
    ('Assess the situation', ['Put yourself in the middle', 'Assess the situation', 'Even the numbers']),
    ('Engage the smaller cadet', ['Ignore Dagger', 'Engage the smaller cadet']),
    ('End the lives of the bullies yourself', ['End the lives of the bullies yourself',
                                               'The Dragons will sort it', 'Squadmate’s revenge']),
    ('Walk farther into the forest', ['Walk toward the west', 'Walk farther into the forest',
                                      'Walk toward the east']),
]
LIVE_RED_SIGHTING = ('LOWER YOUR EYES IN RESPECT', [
    'SHOW YOUR BRAVERY BY MEETING ITS GAZE', 'LOWER YOUR EYES IN RESPECT', 'HIDE BEHIND A TREE',
])
BLUE_RECIPE_AFTER_BROWN = [
    BROWN_SIGHTING,
    DEEPER_INTO_FOREST,
    ('Investigate the scream', ['Keep walking. The cadets are just as dangerous as the dragons today',
                               'Investigate the scream']),
    ('Help your squadmate', ['Play it safe and leave them to their own defense so you can find your dragon',
                             'Help your squadmate']),
    ('Pause to assess the situation even though it may risk your squadmate’s life', [
        'Unsheathe your weapon and charge between the bigger cadet and your squadmate',
        'Pause to assess the situation even though it may risk your squadmate’s life',
        'Charge the other cadet to even out the numbers',
    ]),
    ('Engage the smaller cadet', ['Daggers or not, your squadmate is in danger, so you charge the bigger cadet',
                                  'Engage the smaller cadet']),
    ('End the lives of the bullies yourself', ['Allow your squadmate to exact their own revenge',
                                               'End the lives of the bullies yourself',
                                               'Leave the bullies alive. The dragons will sort them out']),
    ('Walk farther into the forest', ['Walk toward the west', 'Walk farther into the forest',
                                      'Walk toward the east']),
]
RED_VALLEY_REFUSAL = ('THERE’S NO WAY THIS IS YOUR DRAGON AND YOU NEED TO GET OUT OF HERE', [
    'THERE’S NO WAY THIS IS YOUR DRAGON AND YOU NEED TO GET OUT OF HERE',
    'THIS IS YOUR DRAGON AND IT’S TIME TO START BONDING',
])
RED_VALLEY_DEPARTURE = ('Continue', 'Wow. Take a big breath, because that… was close.')
VALLEY_CHOICES = [
    ('Continue', ['Continue']),
    ('Continue toward the center of the valley', ['Find the tallest tree and climb for a better view',
                                                  'Continue toward the center of the valley']),
    RED_VALLEY_REFUSAL,
    ('That was close', ['That was close']),
]
SCREENSHOT_VALLEY_CHOICES = [*VALLEY_CHOICES[:-1], RED_VALLEY_DEPARTURE]
BLUE_CHOICES = [
    ('Absolutely, Blue Dragon', ['Change to Brown', 'Absolutely, Blue Dragon', 'Change to Orange']),
    ('Hold glare and advance', ['Lower gaze, advance', 'Hold glare and advance', 'Lower gaze, halt advance']),
    ('Do nothing', ['Intervene and help', 'Do nothing']),
    ('Hold glare and watch', ['Help the cadet', 'Hold glare and watch', 'Lower your eyes']),
    ('Straighten your spine', ['Do nothing', 'Speak first', 'Straighten your spine']),
    ('Launch yourself right', ['Hold steady', 'Launch yourself right']),
    ('Bring down an empire', ['I want revenge', 'Defend the helpless', 'Bring down an empire', 'You already know']),
    ('Move slowly forward', ['Seize chance to mount', 'Hold still', 'Move slowly forward']),
]
BROWN_CHOICES = [
    ('Run after the Brown', ['Run after the Brown']),
    ('Your heart is sure.', ['On second thought….', 'Your heart is sure.']),
    ('Mount the Brown’s tail', ['Shout at it to stop', 'Indecisively chase it', 'Mount the Brown’s tail']),
    ('Throw your weight', ['Wait for a better angle', 'Throw your weight']),
    ('You’ll charm it', ['Hope for a clean death', 'You’ll charm it', 'It’s already talking to you']),
]
ORANGE_CHOICES = [
    ('Continue', 'The orange dragon swivels its head in a serpentine motion and flicks its tail. '
                 'Hold on. You want to approach an unpredictable orange?'),
    ('Absolutely. I have a feeling this is my dragon', ['On second thought, a nice Brown sounds great',
                                                       'Absolutely. I have a feeling this is my dragon']),
    ('Run. This was a mistake', ['Run. This was a mistake', 'Roar right back at it']),
    ('Continue', 'Though you acted on instinct, this dragon has found your decisions foolish '
                 'and you have been incinerated.'),
]
SETTINGS = {
    'LOGIN_FLOW': 'recorded', 'PAGE_LOAD_TIMEOUT_SECONDS': '2',
    'CHOICES_SELECTOR': 'button[data-page-next], label[for^="choice-"]',
    'CHOICE_SUBMIT_SELECTOR': 'button[data-choices-submit][form="choices"]',
    'DEATH_SELECTOR': '#terminal-death', 'DEATH_NARRATIVE_SELECTOR': '', 'DEATH_CONTINUE_SELECTOR': '',
    'ROTUNDA_SELECTOR': 'a.onward[href="/rotunda"]', 'COOLDOWN_SELECTOR': '#cooldown-label',
    'PROFILE_SELECTOR': 'button[popovertarget="profile"]', 'SIGN_OUT_SELECTOR': 'button.text-link',
}


def story_fixture(menus, meadow, late_option, result, hidden_first, *, retain_narrative_choices=False,
                  adjacent_choices=()):
    return '''<html><head><style>
        label {display: block; margin: 0.5em 0}
        form:not(:has(:checked)) + button[data-choices-submit] {display: none}
        </style></head><body><script>
        const menus = __MENUS__, meadow = __MEADOW__, lateOption = __LATE_OPTION__;
        const hiddenFirst = __HIDDEN_FIRST__;
        const retainNarrativeChoices = __RETAIN_CHOICES__;
        const adjacentChoices = __ADJACENT_CHOICES__;
        const result = __RESULT__;
        let scene = 0;
        function next() { scene++; draw(); }
        function wrongControl() { window.captureChoice('Unexpected inactive control'); }
        function addChoice(form, text, idPrefix = 'choice-') {
            const id = idPrefix + form.children.length;
            const input = document.createElement('input');
            const label = document.createElement('label');
            input.type = 'radio'; input.name = 'choice'; input.id = id; input.hidden = true;
            label.htmlFor = id; label.textContent = text;
            form.append(input, label);
        }
        function retainInactivePanels() {
            document.body.insertAdjacentHTML('beforeend',
                '<section style="visibility:hidden">' +
                    '<button data-page-next onclick="wrongControl()">Continue</button>' +
                    '<button type="button" onclick="wrongControl()">Back</button>' +
                    '<form id="choices"></form>' +
                    '<button data-choices-submit form="choices" onclick="wrongControl()">Next Scene</button>' +
                '</section>' +
                '<button data-page-next style="opacity:0" onclick="wrongControl()">Continue</button>');
            const form = document.getElementById('choices');
            const following = menus[scene + 1];
            for (const text of Array.isArray(following) ? following : menus[scene - 1]) addChoice(form, text);
        }
        function draw() {
            if (scene === menus.length) {
                if (result && result.html) {
                    document.body.innerHTML = result.html;
                    return;
                }
                document.body.innerHTML = result === 'Incinerated'
                    ? '<span id="terminal-death">Incinerated</span>'
                    : '<h1></h1>';
                const heading = document.querySelector('h1');
                if (heading) heading.textContent = result;
                document.body.insertAdjacentHTML('beforeend', '<a class="onward" href="/rotunda">Continue</a>');
                return;
            }
            const menu = menus[scene];
            if (typeof menu === 'string' || menu[0] === 'Continue') {
                if (typeof menu === 'string') {
                    const onward = retainNarrativeChoices && scene === 0
                        ? '<button data-page-back style="text-transform:uppercase" onclick="wrongControl()">Back</button>' +
                          '<button data-page-next style="text-transform:uppercase" onclick="next()">Continue</button>'
                        : menu.includes('incinerated')
                            ? '<button data-page-next style="visibility:hidden">Continue</button>' +
                              '<button data-page-back onclick="wrongControl()">BACK</button>' +
                              '<a href="/play" onclick="event.preventDefault(); next()">CONTINUE</a>'
                            : '<a href="/play" onclick="event.preventDefault(); next()">Continue</a>';
                    document.body.innerHTML = '<section><p></p>' + onward + '</section>';
                    document.querySelector('p').textContent = menu;
                    if (retainNarrativeChoices) retainInactivePanels();
                } else {
                    document.body.innerHTML = '<p>Walk for an hour and get pricked by a thorn.</p>' +
                        '<button type="button" data-page-next onclick="next()">Continue</button>';
                }
                return;
            }
            document.body.innerHTML = '<form id="choices"></form>' +
                '<button type="submit" form="choices" data-choices-submit>Next Scene</button>';
            const form = document.getElementById('choices');
            for (const text of menu) addChoice(form, text);
            if (scene === 0 && adjacentChoices.length) {
                const adjacentForm = document.createElement('form');
                for (const text of adjacentChoices) addChoice(adjacentForm, text, 'choice-adjacent-');
                document.body.append(adjacentForm);
            }
            if (hiddenFirst && scene === 0) {
                form.style.opacity = '0';
                setTimeout(() => { form.style.opacity = '1'; }, 250);
            }
            if (lateOption && scene === meadow) {
                setTimeout(() => { if (form.isConnected) addChoice(form, lateOption); }, 350);
            }
            form.addEventListener('submit', async event => {
                event.preventDefault();
                const checked = form.querySelector(':checked');
                if (!checked) return;
                await window.captureChoice(checked.labels[0].textContent);
                next();
            });
        }
        draw();
        </script></body></html>'''.replace('__MENUS__', json.dumps(menus)).replace(
            '__MEADOW__', str(meadow)).replace('__LATE_OPTION__', json.dumps(late_option)).replace(
            '__HIDDEN_FIRST__', json.dumps(hidden_first)).replace(
            '__RETAIN_CHOICES__', json.dumps(retain_narrative_choices)).replace(
            '__ADJACENT_CHOICES__', json.dumps(adjacent_choices)).replace(
            '__RESULT__', json.dumps(result))


class BlueBrowserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = sync_playwright().start()
        cls.addClassCleanup(cls.driver.stop)
        executable = os.environ.get('TEST_CHROMIUM_PATH') or shutil.which('chromium')
        cls.browser = cls.driver.chromium.launch(executable_path=executable, headless=True,
                                                 args=['--disable-dev-shm-usage'])
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        environment = patch.dict(os.environ, {'OPENAI_API_KEY': ''})
        environment.start()
        self.addCleanup(environment.stop)

    def exercise(self, steps, result, meadow=-1, late_option=None, hidden_first=False, state=None,
                 rechecking_open_menu=False, retain_narrative_choices=False, adjacent_choices=()):
        if state is None:
            state = {'accounts': {ACCOUNT: {}}, 'global_pause': False}
            begin_blue_round(state, [ACCOUNT])
        entry = 'Continue your story' if state['accounts'][ACCOUNT].get('blue_attempt') else 'Brave Threshing'
        requests, selected = [], []
        context = self.browser.new_context()
        self.addCleanup(context.close)
        context.expose_function('captureChoice', lambda label: selected.append(label))
        deadline = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()

        def site(intercept):
            path = urlsplit(intercept.request.url).path
            requests.append(path)
            if path == '/archway':
                body = f'<button type="submit" onclick="location.href=\'/play\'">{entry}</button>'
            elif path == '/play':
                body = story_fixture([menu for _, menu in steps], meadow, late_option, result, hidden_first,
                                     retain_narrative_choices=retain_narrative_choices, adjacent_choices=adjacent_choices)
            elif path == '/rotunda':
                body = ('<section class="cooldown"><p id="cooldown-label">You can brave Threshing again in</p>'
                        f'<time data-countdown datetime="{deadline}">4 hours</time></section>'
                        '<button popovertarget="profile">Profile</button><div id="profile" popover>'
                        '<button class="text-link" onclick="location.href=\'/\'">Sign out</button></div>')
            else:
                body = '<label for="email">Email Address</label><input type="email" id="email">'
            intercept.fulfill(content_type='text/html; charset=utf-8', body=body)

        context.route('https://dragonkind.com/**', site)
        page = context.new_page()
        error = None
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, SETTINGS), \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.BLUE_MEADOW_OBSERVATION_SECONDS', 0.65):
            configure_page(page)
            start = 'play' if rechecking_open_menu else 'archway'
            page.goto(f'https://dragonkind.com/{start}')
            try:
                follow_blue_route(page, ROUTE, state, ACCOUNT, rechecking_open_menu=rechecking_open_menu)
            except (StoryPositionError, BrowserTimeout) as exc:
                error = exc
            path = Path(directory) / 'state.json'
            saved = json.loads(path.read_text()) if path.exists() else state
        return saved, selected, requests, error

    def saved_blue_story(self, stage, accepted=()):
        state = {'accounts': {ACCOUNT: {}}, 'global_pause': False}
        begin_blue_round(state, [ACCOUNT])
        state['accounts'][ACCOUNT]['blue_attempt'] = {
            'id': 'saved-attempt', 'round_id': state['blue_round']['id'],
            'stage': stage, 'target': 'blue', 'accepted': list(accepted),
        }
        return state

    def test_live_red_sighting_uses_complete_blue_bonding_route(self):
        prefix = [PROLOGUE, *ENTRY_CHOICES, LIVE_RED_SIGHTING, *RED_RECIPE[1:], *SCREENSHOT_VALLEY_CHOICES]
        blue = 'Approach the Blue Dragon'
        steps = prefix + [(blue, ['Approach the Orange Dragon', blue, 'Approach the Brown Dragon'])]
        steps += BLUE_CHOICES
        state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, meadow=len(prefix),
                                                  retain_narrative_choices=True)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['outcome'], 'blue_bond')
        self.assertIn('Blue dragon', result['evidence']['bond_text'])
        self.assertEqual(state['accounts'][ACCOUNT].get('checklist_completed', {}), {})

    def test_adjacent_painted_form_does_not_change_the_active_red_sighting_choices(self):
        state = self.saved_blue_story('first_sighting', ACCEPTED_ALONE_CENTER)
        steps = [LIVE_RED_SIGHTING, RED_RECIPE[1]]
        state, selected, _, error = self.exercise(steps, 'Incinerated', state=state,
                                                  adjacent_choices=['Wait here', 'Search the brush'])
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'died')

    def brown_goal_state(self, saved_stage=None):
        peers = ['blue-one@example.test', 'blue-two@example.test']
        state = {'accounts': {ACCOUNT: {}}, 'global_pause': False}
        begin_blue_round(state, [*peers, ACCOUNT])
        for peer in peers:
            evidence = {'bond_text': BLUE_SUCCESS, 'confirmed_at': datetime.now(timezone.utc).isoformat()}
            self.assertTrue(record_blue_result(state, peer, 'blue_bond', peer, evidence))
        if saved_stage:
            attempt = {
                'id': 'legacy', 'round_id': state['blue_round']['id'], 'stage': saved_stage, 'accepted': [],
            }
            if saved_stage.startswith('brown_dragon_'):
                attempt['target'] = 'brown'
            state['accounts'][ACCOUNT]['blue_attempt'] = attempt
        return state

    def test_third_account_bonds_brown_even_when_blue_appears(self):
        prefix = ENTRY_CHOICES + BROWN_TARGET_RECIPE + VALLEY_CHOICES
        steps = prefix + [('Approach the Brown', ['Approach the Orange', 'Approach the Blue', 'Approach the Brown'])]
        steps += BROWN_CHOICES
        with patch('dragonbot.__main__.observe_blue_meadow') as observe:
            state, selected, _, error = self.exercise(steps, BROWN_SUCCESS, meadow=len(prefix),
                                                      state=self.brown_goal_state())
        self.assertIsNone(error)
        observe.assert_not_called()
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['outcome'], 'brown_bond')
        self.assertEqual(result['evidence']['bond_text'], BROWN_SUCCESS)

    def test_live_blue_confirmation_continues_without_review(self):
        labels = ['ABSOLUTELY. MY WHOLE LIFE HINGES ON THIS MOMENT',
                  'NOPE. I’D RATHER LIVE BONDED TO A BROWN THAN DIE PURSUING A BLUE',
                  'NO. I HAVE BETTER ODDS WITH THE ORANGE']
        steps = [(labels[0], labels), *BLUE_CHOICES[1:]]
        state, selected, _, error = self.exercise(steps, BLUE_SUCCESS,
                                                  state=self.saved_blue_story('blue_dragon_bonding'))
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'blue_bond')

    def test_saved_blue_approach_review_rechecks_and_resumes_with_reordered_choices(self):
        labels = ['HOLD THE BLUE’S GLARE AND ADVANCE', 'HALT YOUR APPROACH AND LOWER YOUR EYES',
                  'KEEP MOVING FORWARD WITH YOUR EYES LOWERED']
        self.assert_saved_blue_review_resumes('blue_dragon_approach', labels, 'Hold glare and advance', BLUE_CHOICES[2:])

    def test_saved_blue_watch_review_rechecks_and_resumes_with_reordered_choices(self):
        labels = ['HOLD THE DRAGON’S GLARE AND WATCH AS IT CRUSHES THE CADET TO DEATH',
                  'SHOW YOUR HONOR BY HELPING THE CADET', 'LOWER YOUR EYES FOR THE CADET’S DIGNITY']
        self.assert_saved_blue_review_resumes('blue_dragon_advance_response', labels, 'Hold glare and watch',
                                              BLUE_CHOICES[4:])

    def test_saved_spine_review_resumes_and_follows_longer_blue_choices(self):
        labels = ['DO NOTHING. IT’S WORKED SO FAR', 'SPEAK FIRST, CLAIMING THE DRAGON AS YOURS',
                  'STRAIGHTEN YOUR SPINE AND WAIT FOR IT TO SPEAK']
        remaining = [
            ('Launch yourself to your right out of the way',
             ['Hold your ground', 'Launch yourself to your right out of the way']),
            ('I want to bring down an empire', ['You already know the answer', 'I want to bring down an empire',
                                               'I want revenge', 'To defend the helpless']),
            ('Slowly move forward toward the dragon',
             ['Slowly move forward toward the dragon', 'Seize the chance to mount it', 'Stay still']),
        ]
        self.assert_saved_blue_review_resumes('blue_dragon_watch_response', labels, 'Straighten your spine',
                                              remaining, chosen_index=2)

    def assert_saved_blue_review_resumes(self, stage, labels, expected, remaining_steps, *, chosen_index=0):
        state = self.saved_blue_story(stage)
        record = state['accounts'][ACCOUNT]
        record.update(status='retry_wait', retry_attempts=15, next_run=900, retry_at=15400)
        review = state['blue_review'] = {
            'account': ACCOUNT, 'blue_round_id': state['blue_round']['id'], 'attempt_id': 'saved-attempt',
            'stage': stage, 'target': 'blue', 'expected': [expected],
            'reason': 'Failure while following the story route (ChoiceReviewRequired; '
                      f'Expected one Blue route option at {stage.replace("_", " ")}, found 0)',
            'options': labels, 'allowed': [], 'notice_count': 1, 'token': 'old-review', 'retry_without_reply_at': 4600,
        }
        with tempfile.TemporaryDirectory() as directory, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.read_review_reply', return_value=None):
            poll_route_review(state, review, 1000)
        self.assertEqual(review.get('answer'), 'retry')
        self.assertEqual(record['retry_at'], 1000)
        steps = [(labels[chosen_index], list(reversed(labels))), *remaining_steps]
        state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, state=state)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        self.assertNotIn('blue_review', state)
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'blue_bond')
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['attempt_id'], 'saved-attempt')

    def test_saved_blue_confirmation_can_cross_over_to_brown(self):
        steps = [('Change to Brown', BLUE_CHOICES[0][1]), *BROWN_CHOICES]
        state, selected, _, error = self.exercise(steps, BROWN_SUCCESS,
                                                  state=self.brown_goal_state('blue_dragon_bonding'))
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'brown_bond')

    def test_an_already_confirmed_blue_branch_keeps_its_legacy_target(self):
        state, selected, _, error = self.exercise(BLUE_CHOICES[1:], BLUE_SUCCESS,
                                                  state=self.brown_goal_state('blue_dragon_approach'))
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in BLUE_CHOICES[1:]])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'blue_bond')

    def test_brown_route_does_not_credit_a_result_naming_blue(self):
        state, selected, _, error = self.exercise(BROWN_CHOICES, BLUE_SUCCESS,
                                                  state=self.brown_goal_state('brown_dragon_bonding'))
        self.assertIsInstance(error, StoryPositionError)
        self.assertEqual(selected, [choice for choice, _ in BROWN_CHOICES])
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])

    def test_uses_guide_and_openai_wording_matches_in_order_and_saves_them_for_the_report(self):
        red_exit = 'This is not your dragon. Back away.'
        aim_for_blue = 'Walk toward the Blue dragon'
        coast_to_meadow = VALLEY_CHOICES[:2] + [(red_exit, ['Is your dragon', red_exit])] + VALLEY_CHOICES[3:]
        prefix = ENTRY_CHOICES + RED_RECIPE + coast_to_meadow
        mount = 'Edge forward with care'
        steps = (prefix + [(aim_for_blue, ['Approach the Brown', aim_for_blue, 'Approach the Orange'])]
                 + BLUE_CHOICES[:-1] + [(mount, ['Hold still', 'Seize chance to mount', mount])])
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key'}), \
             patch('dragonbot.__main__.advise_guide_menu', return_value=(1, 2, 0)) as advise:
            state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, meadow=len(prefix))
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        advise.assert_called_once_with('blue_dragon_mount', ('Seize chance to mount', 'Move slowly forward', 'Hold still'),
                                       ('Hold still', 'Seize chance to mount', mount))
        self.assertEqual([(event['stage'], event['source'], event['label'])
                          for event in state['blue_round']['guide_events']], [
            ('red_valley_bonding', 'guide', red_exit), ('meadow', 'guide', aim_for_blue),
            ('blue_dragon_mount', 'openai', mount),
        ])

    def test_unresolved_openai_lookup_stays_on_the_live_menu_and_is_saved_for_the_report(self):
        steps = ENTRY_CHOICES[:1] + [('', ['East towards the roar', 'Wait here', 'West towards the scent'])]
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key'}), \
             patch('dragonbot.__main__.advise_guide_menu', return_value=None) as advise:
            state, selected, requests, error = self.exercise(steps, BLUE_SUCCESS)
        self.assertIsInstance(error, StoryPositionError)
        self.assertEqual(selected, [steps[0][0]])
        self.assertNotIn('/rotunda', requests)
        advise.assert_called_once()
        self.assertEqual(state['blue_round']['guide_events'], [
            {'account': ACCOUNT, 'stage': 'alone_direction', 'source': 'openai', 'status': 'unresolved'},
        ])

    def test_replaced_form_is_checked_for_shadow_before_using_advice(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        menu = [['Is your dragon', 'Walk away from the Red']]
        with patch.dict(os.environ, SETTINGS):
            page.set_content(story_fixture(menu, -1, None, BLUE_SUCCESS, False))
            group = tree_choice_group(page, story_control_snapshot(page))
            self.addCleanup(group.dispose)
            page.evaluate("""() => {
                const form = document.getElementById('choices');
                const nextForm = form.cloneNode(true);
                addChoice(nextForm, 'Follow the shadow');
                form.replaceWith(nextForm);
            }""")
            with self.assertRaises(BlueShadowReview):
                blue_menu_snapshot(page, group, 'red_valley_bonding')

    def test_unpainted_shadow_option_still_blocks_a_documented_continue(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        menus = [PROLOGUE[1], ENTRY_CHOICES[0][1]]
        with patch.dict(os.environ, SETTINGS):
            page.set_content(story_fixture(menus, -1, None, BLUE_SUCCESS, False, retain_narrative_choices=True))
            page.evaluate("""() => addChoice(document.getElementById('choices'), 'Follow the shadow')""")
            with self.assertRaises(BlueShadowReview) as raised:
                continue_story_narrative(page, 'enter_threshing', PROLOGUE[1])
        shadow_option = next(option for option in raised.exception.options if option['text'] == 'Follow the shadow')
        self.assertFalse(shadow_option['painted'])
        self.assertTrue(page.get_by_text(PROLOGUE[1], exact=True).is_visible())

    def test_screenshot_route_after_brown_sighting_confirms_orange_death(self):
        prefix = [PROLOGUE, *ENTRY_CHOICES, *BLUE_RECIPE_AFTER_BROWN, *SCREENSHOT_VALLEY_CHOICES]
        orange = 'Approach the Orange Dragon'
        steps = prefix + [(orange, ['Approach the Brown Dragon', orange])] + ORANGE_CHOICES
        with patch('dragonbot.__main__.observe_blue_meadow', wraps=observe_blue_meadow) as observe:
            state, selected, requests, error = self.exercise(steps, 'Incinerated', meadow=len(prefix),
                                                             retain_narrative_choices=True)
        self.assertIsNone(error)
        observe.assert_called_once()
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['outcome'], 'orange_death')
        self.assertTrue(result['evidence']['death_screen_seen'])
        self.assertEqual(result['evidence']['source'], 'site_countdown')
        self.assertEqual(requests[-2:], ['/rotunda', '/'])

    def test_orange_run_with_hidden_button_and_uppercase_continue_link(self):
        state = self.saved_blue_story("orange_dragon_approach")
        state, _, requests, error = self.exercise(ORANGE_CHOICES[-2:], "Incinerated", state=state)
        self.assertIsNone(error)
        self.assertEqual(state["blue_round"]["results"][ACCOUNT]["outcome"], "orange_death")
        self.assertEqual(requests[-2:], ["/rotunda", "/"])

    def test_orange_burn_result_with_split_spans_goes_directly_to_cooldown(self):
        result = {'html': f'<p><span>{BURN_NOTICE}</span> <span>{BURN_FOLLOWUP}</span></p>'
                          '<button data-page-next style="visibility:hidden">Continue</button>'
                          '<button data-page-back onclick="wrongControl()">BACK</button>'
                          '<a href="/rotunda">CONTINUE</a>'
                          '<a href="/rotunda" onclick="wrongControl()">ROTUNDA</a>'}
        state, selected, requests, error = self.exercise(
            ORANGE_CHOICES[-2:-1], result, state=self.saved_blue_story('orange_dragon_approach'))
        self.assertIsNone(error)
        self.assertEqual(selected, ['Run. This was a mistake'])
        self.assertEqual(requests, ['/archway', '/play', '/rotunda', '/'])
        self.assertEqual(state['accounts'][ACCOUNT]['status'], 'cooldown')
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'orange_death')
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['evidence']['source'], 'site_countdown')

    def test_orange_burn_result_after_incineration_uses_visible_continue(self):
        result = {'html': f'<p>   {BURN_NOTICE}   {BURN_FOLLOWUP}</p>'
                          '<button data-page-next style="visibility:hidden">Continue</button>'
                          '<a class="onward" href="/rotunda">CONTINUE</a>'}
        state, _, requests, error = self.exercise(
            ORANGE_CHOICES[-2:], result, state=self.saved_blue_story('orange_dragon_approach'))
        self.assertIsNone(error)
        self.assertEqual(requests[-2:], ['/rotunda', '/'])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'orange_death')

    def test_hidden_burn_notice_and_visible_followup_are_not_a_result(self):
        result = {'html': f'<span hidden>{BURN_NOTICE}</span><p>{BURN_FOLLOWUP}</p>'
                          '<a href="/rotunda">CONTINUE</a>'}
        state, _, requests, error = self.exercise(
            ORANGE_CHOICES[-2:-1], result, state=self.saved_blue_story('orange_dragon_approach'))
        self.assertIsInstance(error, StoryPositionError)
        self.assertNotIn('/rotunda', requests)
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])

    def test_burn_notice_does_not_authorize_an_unrelated_continue_link(self):
        result = {'html': f'<p>{BURN_NOTICE}</p><a href="/other">CONTINUE</a>'}
        state, _, requests, error = self.exercise(
            ORANGE_CHOICES[-2:-1], result, state=self.saved_blue_story('orange_dragon_approach'))
        self.assertIsInstance(error, StoryPositionError)
        self.assertNotIn('/other', requests)
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])

    def test_lost_post_login_page_retries_saved_blue_attempt_once_without_holding_rotation(self):
        state = self.saved_blue_story('blue_dragon_watch_response', [
            {'stage': 'blue_dragon_advance_response', 'label': 'Hold glare and watch'}])
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.close()
        with self.assertRaises(BrowserError) as closed:
            page.locator('#cooldown-label').count()
        phase = 'checking the story start or cooldown panel'
        with tempfile.TemporaryDirectory() as directory, patch('dragonbot.__main__.notify') as notify, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.time.time', return_value=1000) as clock:
            report_play_failure(page, ROUTE, state, ACCOUNT, closed.exception, phase, False)
            saved = json.loads((Path(directory) / 'state.json').read_text())
            record = saved['accounts'][ACCOUNT]
            self.assertEqual(record['reason'], f'Failure while {phase} (TargetClosedError)')
            self.assertFalse(record['login_diagnostic']['available'])
            self.assertEqual(record['retry_at'], 1300)
            self.assertEqual(record['blue_attempt']['stage'], 'blue_dragon_watch_response')
            self.assertNotIn('blue_review', saved)
            self.assertEqual(saved['blue_round']['results'], {})
            notify.assert_not_called()
            clock.return_value = 1300
            report_play_failure(page, ROUTE, saved, ACCOUNT, closed.exception, phase, False)
            self.assertEqual(saved['blue_review']['retry_without_reply_at'], 4900)
            notify.assert_called_once()

    def test_closed_orange_page_gets_one_normal_retry_before_email_review(self):
        state = self.saved_blue_story('orange_result', [
            {'stage': 'orange_dragon_approach', 'label': 'Run. This was a mistake'}])
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.close()
        with self.assertRaises(BrowserError) as closed:
            page.locator('button').count()
        with tempfile.TemporaryDirectory() as directory, patch('dragonbot.__main__.notify') as notify, \
             patch('dragonbot.__main__.STATE', Path(directory) / 'state.json'), \
             patch('dragonbot.__main__.time.time', return_value=1000) as clock:
            report_play_failure(page, ROUTE, state, ACCOUNT, closed.exception, 'following the story route', True)
            saved = json.loads((Path(directory) / 'state.json').read_text())
            record = saved['accounts'][ACCOUNT]
            self.assertIn('TargetClosedError', record['reason'])
            self.assertEqual(record['story_diagnostic'], {'available': False, 'page_closed': True,
                                                          'browser_connected': True})
            self.assertEqual(record['retry_at'], 1300)
            self.assertEqual(record['blue_attempt']['stage'], 'orange_result')
            self.assertNotIn('blue_review', saved)
            self.assertEqual(saved['blue_round']['results'], {})
            notify.assert_not_called()
            clock.return_value = 1300
            report_play_failure(page, ROUTE, saved, ACCOUNT, closed.exception, 'following the story route', True)
            self.assertEqual(saved['blue_review']['retry_without_reply_at'], 4900)
            notify.assert_called_once()

    def test_reopened_orange_result_finishes_without_replaying_the_choice(self):
        state = self.saved_blue_story('orange_result', [
            {'stage': 'orange_dragon_approach', 'label': 'Run. This was a mistake'}])
        state['accounts'][ACCOUNT]['blue_attempt']['orange_session_retried'] = True
        state, selected, requests, error = self.exercise(ORANGE_CHOICES[-1:], 'Incinerated', state=state)
        self.assertIsNone(error)
        self.assertEqual(selected, [])
        self.assertEqual(requests[-2:], ['/rotunda', '/'])
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['attempt_id'], 'saved-attempt')
        self.assertEqual(result['outcome'], 'orange_death')
        self.assertEqual(result['evidence']['source'], 'site_countdown')

    def test_orange_death_narrative_requires_a_confirmed_terminal(self):
        state = self.saved_blue_story('orange_dragon_approach')
        state, selected, requests, error = self.exercise(ORANGE_CHOICES[-2:], 'End of attempt', state=state)
        self.assertIsInstance(error, (StoryPositionError, BrowserTimeout))
        self.assertEqual(selected, ['Run. This was a mistake'])
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])
        self.assertNotIn('/rotunda', requests)

    def test_older_blue_story_at_injured_cadet_can_still_reach_the_meadow(self):
        state = self.saved_blue_story('injured_cadet', [
            {'stage': 'brown_scream', 'label': BROWN_TARGET_RECIPE[-2][0]},
        ])
        prefix = [BROWN_TARGET_RECIPE[-1], *SCREENSHOT_VALLEY_CHOICES]
        steps = prefix + [('Approach the Blue', ['Approach the Brown Dragon', 'Approach the Blue'])] + BLUE_CHOICES
        state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, meadow=len(prefix), state=state)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'blue_bond')

    def test_saved_first_sighting_review_resumes_at_the_verified_red_valley(self):
        state = self.saved_blue_story('first_sighting', ACCEPTED_ALONE_CENTER)
        state['blue_review'] = {
            'account': ACCOUNT, 'blue_round_id': state['blue_round']['id'], 'attempt_id': 'saved-attempt',
            'stage': 'first_sighting', 'target': 'blue', 'expected': ['Lower eyes and hold still', 'Lower eyes in respect'],
            'options': LIVE_RED_SIGHTING[1], 'allowed': [], 'answer': 'timeout_retry',
        }
        blue = 'Approach the Blue Dragon'
        steps = [RED_VALLEY_REFUSAL, RED_VALLEY_DEPARTURE,
                 (blue, ['Approach the Brown Dragon', blue, 'Approach the Orange Dragon']), *BLUE_CHOICES]
        state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, meadow=2, state=state, rechecking_open_menu=True,
                                                  retain_narrative_choices=True)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        self.assertNotIn('blue_review', state)
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['outcome'], 'blue_bond')
        self.assertEqual(result['attempt_id'], 'saved-attempt')

    def test_first_sighting_without_verified_center_entry_does_not_accept_red_valley(self):
        state = self.saved_blue_story('first_sighting', ACCEPTED_ALONE_CENTER[:1])
        state, selected, _, error = self.exercise([RED_VALLEY_REFUSAL], BLUE_SUCCESS, state=state)
        self.assertIsInstance(error, StoryPositionError)
        self.assertEqual(selected, [])
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])

    def test_saved_red_departure_review_resumes_at_the_verified_meadow(self):
        state = self.saved_blue_story('red_valley_departure', [
            {'stage': 'red_valley_bonding', 'label': 'There’s no way this is your dragon and you need to get out of here'},
        ])
        orange = 'Approach the Orange Dragon'
        menu = ['Approach the Brown Dragon', orange]
        state['blue_review'] = {
            'account': ACCOUNT, 'blue_round_id': state['blue_round']['id'], 'attempt_id': 'saved-attempt',
            'stage': 'red_valley_departure', 'target': 'blue', 'expected': ['That was close'],
            'options': menu, 'allowed': [], 'answer': 'timeout_retry',
        }
        steps = [(orange, menu), *ORANGE_CHOICES]
        state, selected, requests, error = self.exercise(steps, 'Incinerated', meadow=0, state=state,
                                                         rechecking_open_menu=True)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps if choice != 'Continue'])
        self.assertNotIn('blue_review', state)
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'orange_death')
        self.assertEqual(requests[-2:], ['/rotunda', '/'])

    def test_death_before_meadow_is_not_the_orange_fallback(self):
        steps = [*ENTRY_CHOICES, BROWN_SIGHTING]
        state, selected, requests, error = self.exercise(steps, 'Incinerated')
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        result = state['blue_round']['results'][ACCOUNT]
        self.assertEqual(result['outcome'], 'died')
        self.assertTrue(result['evidence']['death_screen_seen'])
        self.assertEqual(requests[-2:], ['/rotunda', '/'])

    def test_late_blue_option_wins_over_orange(self):
        prefix = ENTRY_CHOICES + BLUE_RECIPE_AFTER_BROWN + SCREENSHOT_VALLEY_CHOICES
        orange = 'Close the distance to the Orange dragon'
        steps = prefix + [('Approach the Blue', [orange, 'Approach the Brown'])] + BLUE_CHOICES
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key'}), \
             patch('dragonbot.__main__.advise_guide_menu') as advise:
            state, selected, _, error = self.exercise(steps, BLUE_SUCCESS, meadow=len(prefix),
                                                      late_option='Approach the Blue')
        self.assertIsNone(error)
        self.assertIn('Approach the Blue', selected)
        self.assertNotIn(orange, selected)
        advise.assert_not_called()
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'blue_bond')

    def test_blue_route_waits_for_initial_labels_to_be_painted(self):
        steps = [*ENTRY_CHOICES, BROWN_SIGHTING]
        state, selected, _, error = self.exercise(steps, 'Incinerated', hidden_first=True)
        self.assertIsNone(error)
        self.assertEqual(selected, [choice for choice, _ in steps])
        self.assertEqual(state['blue_round']['results'][ACCOUNT]['outcome'], 'died')

    def test_meadow_shadow_stops_before_the_orange_fallback(self):
        prefix = ENTRY_CHOICES + BLUE_RECIPE_AFTER_BROWN + SCREENSHOT_VALLEY_CHOICES
        steps = prefix + [('', ['Approach the Orange', 'Approach the Brown'])]
        state, selected, _, error = self.exercise(steps, 'Incinerated', meadow=len(prefix), late_option='Follow the shadow')
        self.assertIsInstance(error, BlueShadowReview)
        self.assertIn('Follow the shadow', [option['text'] for option in error.options])
        self.assertNotIn('Approach the Orange', selected)
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])

    def test_unknown_meadow_menu_has_no_choice_and_no_result(self):
        prefix = ENTRY_CHOICES + BLUE_RECIPE_AFTER_BROWN + SCREENSHOT_VALLEY_CHOICES
        steps = prefix + [('', ['Search the brush', 'Approach the Brown'])]
        state, selected, requests, error = self.exercise(steps, 'End of attempt', meadow=len(prefix))
        self.assertIsInstance(error, StoryPositionError)
        self.assertEqual(selected, [choice for choice, _ in prefix if choice != 'Continue'])
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])
        self.assertNotIn('/rotunda', requests)

    def test_generic_result_cannot_prove_blue_bond(self):
        prefix = ENTRY_CHOICES + BLUE_RECIPE_AFTER_BROWN + SCREENSHOT_VALLEY_CHOICES
        steps = prefix + [('Approach the Blue', ['Approach the Blue', 'Approach the Orange', 'Approach the Brown'])]
        steps += BLUE_CHOICES
        state, selected, _, error = self.exercise(steps, 'End of attempt', meadow=len(prefix))
        self.assertIsInstance(error, StoryPositionError)
        self.assertEqual(selected[-1], 'Move slowly forward')
        self.assertNotIn(ACCOUNT, state['blue_round']['results'])
