import argparse
import json
import os
import re
import signal
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from uuid import uuid4
from .core import load_state, save_state, shadow, login_request_summary, refresh_global_pause, retry_login_rejections, normalized, resume_story_failures, StoryPositionError
from .mail import highwater, inbox, notify, wait_code
from .runtime import AlreadyRunningError, account_deadline, next_attempt, state_lock
from .story_options import StoryOptionHistory
from .checklist import (CHOICES, ENTRY, ROUTES, accept_choice, accepted_label_matches, accepted_progress_index,
    accepted_route_is_complete, award_completion, fingerprint, next_route, reviewable_choices, route_key, select_stage,
    stages, start_attempt, story_matches, story_stage_for_menu)
from .replay import (attempt_matches_replay, begin_replay, continuing_earlier_story,
    release_saved_checklist_shadows, replay_route, resume_archived_story, valid_earlier_story)
from .replay_report import finish_verified_row, verified_row_credit
from .blue_report import (begin_blue_round, blue_pending_accounts, blue_target, finish_blue_round,
    record_blue_guide_event, record_blue_result)
from .blue_route import (BLUE_START, BLUE_TERMINALS, blue_expected, blue_guide_fallback, blue_review_candidates,
    choose_blue, recognized_blue_menu, recognized_post_red_meadow)
from .review import (ChoiceReviewRequired, REMINDER_SECONDS, new_review, renew_review_mail, review_body,
    review_key, review_scope, same_blue_review)
from .review_mail import ReviewMailboxChanged, read_review_reply, review_message_id
from .retries import clear_retry_after_success, protected_pause, retryable_failure, schedule_retry
from .cooldowns import CooldownEvidenceError, cooldown_evidence
from .guide_advisor import advise_guide_menu
from .checkpoint_images import (ScreenshotEvidenceError, image_root,
    save_checkpoint_png, read_checkpoint_png, prune_checkpoint_images)

STATE = Path('data/state.json')
TREE_REPORT_TO = 'rljr.code@gmail.com'
MAIL_RETRY_SECONDS = 300
REVIEW_POLL_SECONDS = 60
ROUTE_REVIEW_TIMEOUT_SECONDS = 3600
TREE_OBSERVATION_SECONDS = 60
BLUE_MEADOW_OBSERVATION_SECONDS = 60
BLUE_NARRATIVE_CONTINUES = {stage: re.compile(text, re.IGNORECASE) for stage, text in {
    'enter_threshing': r'\bentering this valley assures one of two fates\b',
    'fork_in_the_forest': r'\byou walk the better part of an hour\b',
    'red_valley_departure': r'\bwow\.\s*take a big breath,\s*because that\s*(?:\.\.\.|…)\s*was close\.',
    'orange_dragon_bonding': r'\byou want to approach an unpredictable orange\?',
}.items()}
BOND_RESULTS = {color: re.compile(
    rf'^(?:bonded|you (?:have )?(?:successfully )?bonded (?:with )?(?:a |the )?{name} dragon)[.!]?$',
    re.IGNORECASE,
) for color, name in {'blue': '(?:navy )?blue', 'brown': 'brown'}.items()}
BOND_STATUSES = {'blue_bond': 'blue_bonded', 'brown_bond': 'brown_bonded'}
INTERRUPTED_RUN = 'Interrupted run; retry after checking the site'
POST_LOGIN_PHASE = 'checking the story start or cooldown panel'
REQUIRED = ['MAIL_USER', 'MAIL_PASSWORD', 'EMAIL_SELECTOR', 'EMAIL_SUBMIT_SELECTOR',
            'MFA_SELECTOR', 'AUTH_READY_SELECTOR', 'CHOICES_SELECTOR', 'CHOICE_SUBMIT_SELECTOR', 'DEATH_SELECTOR',
            'SIGN_OUT_SELECTOR', 'MFA_ORIGINAL_SENDER', 'COOLDOWN_SELECTOR']


def page_timeout_ms():
    try:
        seconds = int(os.environ.get('PAGE_LOAD_TIMEOUT_SECONDS', '300'))
    except ValueError:
        raise RuntimeError('PAGE_LOAD_TIMEOUT_SECONDS must be a positive integer') from None
    if seconds <= 0:
        raise RuntimeError('PAGE_LOAD_TIMEOUT_SECONDS must be a positive integer')
    return min(seconds, 300) * 1000


def configure_page(page):
    timeout = page_timeout_ms()
    page.set_default_timeout(timeout)
    page.set_default_navigation_timeout(timeout)


def email_typing_delay_ms():
    try:
        delay = int(os.environ.get('EMAIL_TYPING_DELAY_MS', '100'))
    except ValueError:
        raise RuntimeError('EMAIL_TYPING_DELAY_MS must be between 0 and 1000') from None
    if not 0 <= delay <= 1000:
        raise RuntimeError('EMAIL_TYPING_DELAY_MS must be between 0 and 1000')
    return delay


def configuration():
    page_timeout_ms()
    email_typing_delay_ms()
    if os.environ.get('LOGIN_FLOW', 'recorded') not in ('recorded', 'custom'):
        raise RuntimeError('LOGIN_FLOW must be recorded or custom')
    if os.environ.get('LOGIN_EMAIL_CASE', 'original') not in ('upper', 'original'):
        raise RuntimeError('LOGIN_EMAIL_CASE must be upper or original')
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        raise RuntimeError('Missing configuration: ' + ', '.join(missing))
    if os.environ.get('DEATH_NARRATIVE_SELECTOR') and not os.environ.get('DEATH_PAGE_NEXT_SELECTOR'):
        raise RuntimeError('DEATH_PAGE_NEXT_SELECTOR is required for death narrative navigation')
    auto = os.environ.get('MFA_AUTO_SUBMIT', 'true').lower()
    if auto not in ('true', 'false'):
        raise RuntimeError('MFA_AUTO_SUBMIT must be true or false')
    if auto == 'false' and not os.environ.get('MFA_SUBMIT_SELECTOR'):
        raise RuntimeError('MFA_SUBMIT_SELECTOR is required when MFA_AUTO_SUBMIT=false')
    route = json.loads(Path('route.json').read_text())
    mode = os.environ.get('DRAGONKIND_MODE', route.get('mode', 'checklist'))
    if mode not in ('blue', 'checklist'):
        raise RuntimeError('DRAGONKIND_MODE must be blue or checklist')
    if mode == 'blue':
        accounts = route.get('blue_accounts', [])
        if not accounts or len(set(accounts)) != len(accounts) or not set(accounts) <= set(route['accounts']):
            raise RuntimeError('Blue mode requires a distinct list of accounts from route.json')
        manual = route.get('manual_blue_bonds', [])
        if not isinstance(manual, list) or not set(manual) <= set(route['accounts']) - set(accounts):
            raise RuntimeError('Manual Blue bonds must be configured accounts outside the active Blue list')
        if route.get('release_saved_checklist_shadows') is True:
            route['shadow_release_accounts'] = route['accounts']
        route.update(accounts=accounts, blue_mode=True)
    return route


def visible(page, name):
    return page.locator(os.environ[name]).filter(visible=True)


def wait_rendered(page, locator):
    locator.wait_for(state='visible')
    element = locator.element_handle()
    try:
        page.wait_for_function("""(element) => {
            if (!element?.isConnected) return false;
            for (let node = element; node; node = node.parentElement) {
                const style = getComputedStyle(node);
                if (style.visibility !== 'visible' || style.display === 'none' ||
                    Number(style.opacity) < 0.99 || node.hidden || node.inert) return false;
            }
            return true;
        }""", arg=element)
    finally:
        if element is not None:
            element.dispose()


RECORDED_LOGIN_ROLES = {
    'LOGIN_ENTRY_SELECTOR': ('button', 'Welcome, Candidate'),
    'EMAIL_SELECTOR': ('textbox', 'Email Address'),
    'EMAIL_SUBMIT_SELECTOR': ('button', 'Send me a code'),
    'MFA_SELECTOR': ('textbox', 'Six-character code'),
    'AUTH_READY_SELECTOR': ('link', 'Brave Threshing'),
}


def login_locator(page, name):
    if os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded' and name in RECORDED_LOGIN_ROLES:
        role, label = RECORDED_LOGIN_ROLES[name]
        if name == 'AUTH_READY_SELECTOR':
            return page.get_by_role(role, name=label, exact=True).or_(
                page.get_by_role('link', name='Continue your story', exact=True)).filter(visible=True)
        return page.get_by_role(role, name=label, exact=True)
    return page.locator(os.environ[name])


def story_controls(page):
    controls = page.locator(os.environ['CHOICES_SELECTOR'])
    if os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded':
        for role, name in (('link', 'Brave Threshing'), ('button', 'Brave Threshing'),
                           ('link', 'Continue your story'), ('button', 'Continue your story'),
                           ('button', 'Continue')):
            controls = controls.or_(page.get_by_role(role, name=name, exact=True))
    return controls.filter(visible=True)


PAINTED_ELEMENT_JS = """(element) => {
    if (!element?.isConnected || ![...element.getClientRects()].some(rect => rect.width > 0 && rect.height > 0)) return false;
    for (let node = element; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.visibility !== 'visible' || style.display === 'none' ||
            style.contentVisibility === 'hidden' || Number(style.opacity) <= 0 || node.hidden || node.inert) return false;
    }
    return true;
}"""


def story_control_snapshot(page, controls=None):
    controls = story_controls(page) if controls is None else controls
    return controls.evaluate_all("""(elements) => {
        const painted = """ + PAINTED_ELEMENT_JS + """;
        return elements.map((element, index) => ({
            index, tag: element.tagName, text: (element.innerText.trim() || element.textContent || '').trim(),
            control: element.tagName === 'LABEL' ? element.getAttribute('for') : null,
            visibility: getComputedStyle(element).visibility,
            painted: painted(element)
        }));
    }""")


def read_story_controls(page, wait_all_choices=True):
    if os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded':
        # Re-evaluate live DOM/styles: layout visibility alone also includes opacity:0.
        page.wait_for_function("""() => {
            const painted = """ + PAINTED_ELEMENT_JS + """;
            return [...document.querySelectorAll('label[for^="choice-"], button, a')].some(element =>
                painted(element) && (element.matches('label[for^="choice-"]') ||
                ['continue', 'brave threshing', 'continue your story'].includes(element.innerText.trim().toLowerCase())));
        }""")
    rows = [row for row in story_control_snapshot(page) if row['painted']]
    labels = [row for row in rows if row['tag'] == 'LABEL']
    if labels and wait_all_choices:
        # Each choice can reveal separately. Include every current option in shadow checks.
        label = story_controls(page).nth(labels[0]['index'])
        wait_choice_options(page, label)
        rows = [row for row in story_control_snapshot(page) if row['painted']]
    return rows


class TreeCheckpointReview(StoryPositionError):
    """Stop this account before advancing past an unusual post-tree choice."""


class BlueShadowReview(TreeCheckpointReview):
    def __init__(self, stage, options, *, target='blue'):
        super().__init__(f'A {target.title()} route story option mentions shadow')
        self.stage = stage
        self.options = options
        self.target = target


CHOICE_OPTIONS_JS = """(group) => {
    const painted = """ + PAINTED_ELEMENT_JS + """;
    const inputs = [...new Set([...group.querySelectorAll('input[type="radio"]'),
        ...[...(group.elements || [])].filter(element => element.matches('input[type="radio"]'))])];
    // Inspect the whole active group, independent of CHOICES_SELECTOR or visibility.
    const labels = [...new Set([...group.querySelectorAll('label[for^="choice-"]'),
        ...inputs.flatMap(input => [...input.labels])])];
    const options = labels.map(label => ({
        text: (label.textContent || '').trim(), control: label.getAttribute('for'),
        painted: painted(label),
        enabled: label.control?.type === 'radio' && !label.control.disabled
    }));
    for (const input of inputs) {
        if (!labels.some(label => label.control === input)) {
            options.push({text: '[Unlabelled radio option]', control: input.id,
                painted: false, enabled: false});
        }
    }
    const animations = new Set(group.getAnimations({subtree: true}));
    // A form can be fully laid out while its surrounding panel is still revealing.
    // Associated labels can also be outside the form; include their animations.
    for (const element of [group, ...labels]) {
        for (let node = element; node; node = node.parentElement) {
            for (const animation of node.getAnimations()) animations.add(animation);
        }
    }
    const animating = [...animations].some(animation =>
        Number.isFinite(animation.effect?.getComputedTiming().endTime) &&
        (animation.pending || !['finished', 'idle'].includes(animation.playState)));
    const visibleCount = options.filter(option => option.painted).length;
    const allVisible = options.length > 0 && visibleCount === options.length;
    return {options, visible_count: visibleCount, all_visible: allVisible,
        animations_complete: !animating, settled: group.isConnected && allVisible && !animating};
}"""


def wait_choice_options(page, label):
    group = label.evaluate_handle(
        "(element) => element.control?.form || element.closest('form') || element.parentElement")
    try:
        snapshot = group.evaluate(CHOICE_OPTIONS_JS)
        if not snapshot['settled']:
            pending = len(snapshot['options']) - snapshot['visible_count']
            print(f'Waiting for all story options to be visible and reveal animations to finish '
                  f'({pending} hidden); maximum wait {page_timeout_ms() // 1000}s.', flush=True)
        page.wait_for_function("""(group) => {
            const inspect = """ + CHOICE_OPTIONS_JS + """;
            return !group.isConnected || inspect(group).settled;
        }""", arg=group)
        if not group.evaluate(CHOICE_OPTIONS_JS)['settled']:
            raise StoryPositionError('The active choice group changed before all options were visible')
    finally:
        group.dispose()


def tree_choice_group(page, rows):
    label = next((row for row in rows if row['tag'] == 'LABEL'), None)
    if label is None:
        return None
    return story_controls(page).nth(label['index']).evaluate_handle(
        "(element) => element.control?.form || element.closest('form') || element.parentElement")


def checkpoint_snapshot(page, group):
    if group is not None:
        return group.evaluate(CHOICE_OPTIONS_JS)
    controls = page.locator(os.environ['CHOICES_SELECTOR'])
    rows = story_control_snapshot(page, controls)
    options = [{'text': row['text'], 'control': None, 'painted': row['painted'], 'enabled': True}
               for row in rows if row['tag'] == 'BUTTON' and normalized(row['text']) != 'continue']
    visible_count = sum(option['painted'] for option in options)
    all_visible = bool(options) and visible_count == len(options)
    return {'options': options, 'settled': all_visible, 'visible_count': visible_count,
            'all_visible': all_visible, 'animations_complete': True}


def observe_tree_options(page, group, state, account, snapshot, inspect, record_options):
    """Watch the live option list for the full observation window."""
    record = state['accounts'][account]
    observation = {'started_at': datetime.now().astimezone().isoformat(),
                   'required_seconds': TREE_OBSERVATION_SECONDS, 'elapsed_seconds': 0,
                   'completed': False}
    record['tree_checkpoint_observation'] = observation
    save_state(STATE, state)
    print(f'Tree checkpoint: observing options for {TREE_OBSERVATION_SECONDS}s before any selection; '
          'a third option or shadow stops this account immediately.', flush=True)
    started = time.monotonic()
    fingerprint = [[option['control'], option['text']] for option in snapshot['options']]
    result = None
    try:
        # Poll live DOM even when the window is in the background. Hidden options count.
        # The browser clock measures the full interval; a stable pair cannot finish early.
        result = page.wait_for_function("""({group, selector, fingerprint, started, duration, observed}) => {
            const inspect = """ + CHOICE_OPTIONS_JS + """;
            const painted = """ + PAINTED_ELEMENT_JS + """;
            const snapshot = group ? inspect(group) : (() => {
                const options = [...document.querySelectorAll(selector)]
                    .filter(element => element.tagName === 'BUTTON' && element.textContent.trim().toLowerCase() !== 'continue')
                    .map(element => ({text: (element.innerText || element.textContent).trim(),
                        control: null, painted: painted(element), enabled: !element.disabled}));
                const visibleCount = options.filter(option => option.painted).length;
                const allVisible = options.length > 0 && visibleCount === options.length;
                return {options, visible_count: visibleCount, all_visible: allVisible,
                    animations_complete: true, settled: allVisible};
            })();
            // The polling callback keeps distinct menus while the timer runs.
            const menu = JSON.stringify(snapshot.options.map(option => [option.text, option.painted]));
            observed[menu] ??= snapshot.options;
            const found = snapshot.options.map(option => [option.control, option.text]);
            const changed = fingerprint.length === 2 && JSON.stringify(found) !== JSON.stringify(fingerprint);
            if ((group && !group.isConnected) || changed || found.length > 2 ||
                snapshot.options.some(option => /shadow/i.test(option.text)) ||
                performance.now() - started >= duration) return {snapshot, observed: Object.values(observed)};
            return false;
        }""", arg={'group': group, 'selector': os.environ['CHOICES_SELECTOR'],
                   'fingerprint': fingerprint, 'started': page.evaluate('performance.now()'),
                   'duration': TREE_OBSERVATION_SECONDS * 1000, 'observed': {}},
            polling=100, timeout=max(page_timeout_ms(), (TREE_OBSERVATION_SECONDS + 1) * 1000))
        observed = result.json_value()
        if record_options:
            for options in observed['observed']:
                record_options(options)
        after = observed['snapshot']
        inspect(after, 'after observation')
        if group is not None and not group.evaluate('(element) => element.isConnected'):
            raise TreeCheckpointReview('Tree checkpoint changed during the observation window')
        if len(fingerprint) == 2 and [[option['control'], option['text']] for option in after['options']] != fingerprint:
            raise TreeCheckpointReview('Tree checkpoint options changed during the observation window')
        observation.update(completed=True, completed_at=datetime.now().astimezone().isoformat())
        return after
    finally:
        observation['elapsed_seconds'] = round(time.monotonic() - started, 3)
        save_state(STATE, state)
        if result is not None:
            result.dispose()


def check_tree_checkpoint(page, state, account, stage, expected=None, record_options=None, initial_snapshot=None):
    record = state['accounts'][account]
    if stage == 'initial':
        record['tree_checkpoint_checks'] = []
        record.pop('tree_checkpoint_observation', None)
    rows = read_story_controls(page, wait_all_choices=False)
    group = tree_choice_group(page, rows)

    def inspect(snapshot, check_stage):
        options = snapshot['options']
        if record_options:
            record_options(options)
        labels = [option['text'] for option in options]
        entry = {'checked_at': datetime.now().astimezone().isoformat(), 'stage': check_stage,
                 'option_count': len(options), 'shadow_found': shadow(labels),
                 'visible_count': snapshot['visible_count'], 'all_visible': snapshot['all_visible'],
                 'animations_complete': snapshot['animations_complete'],
                 'settled': snapshot['settled'], 'options': options}
        record.setdefault('tree_checkpoint_checks', []).append(entry)
        save_state(STATE, state)
        print(f'Tree checkpoint for {account}: ' + json.dumps(entry), flush=True)
        if entry['shadow_found']:
            raise TreeCheckpointReview('A post-tree story option mentions shadow')
        if len(options) > 2 or (check_stage != 'initial' and len(options) != 2):
            raise TreeCheckpointReview(f'Tree checkpoint has {len(options)} options; expected exactly 2')
        if check_stage != 'initial' and any(not option['enabled'] or not option['text'] for option in options):
            raise TreeCheckpointReview('Tree checkpoint has an unlabelled or unavailable option')
        fingerprint = [(option['control'], option['text']) for option in options]
        if expected is not None and fingerprint != expected:
            raise TreeCheckpointReview('Tree checkpoint options changed between safety checks')
        return fingerprint

    try:
        snapshot = initial_snapshot if initial_snapshot is not None else checkpoint_snapshot(page, group)
        fingerprint = inspect(snapshot, stage)
        if stage == 'initial':
            snapshot = observe_tree_options(page, group, state, account, snapshot, inspect, record_options)
        elif not record.get('tree_checkpoint_observation', {}).get('completed'):
            raise TreeCheckpointReview('Tree checkpoint observation window has not completed')
        if group is not None and not snapshot['settled']:
            print('Tree checkpoint: waiting for all options and their reveal animations to finish.', flush=True)
            page.wait_for_function("""(group) => {
                const inspect = """ + CHOICE_OPTIONS_JS + """;
                const snapshot = inspect(group);
                // Wake immediately if a new/hidden third option or shadow appears.
                return !group.isConnected || snapshot.options.length !== 2 ||
                    snapshot.options.some(option => option.text.toLowerCase().includes('shadow')) ||
                    snapshot.settled;
            }""", arg=group)
            snapshot = group.evaluate(CHOICE_OPTIONS_JS)
            fingerprint = inspect(snapshot, stage + ' after reveal')
        if not snapshot['settled']:
            raise TreeCheckpointReview('Tree checkpoint options did not finish revealing')
        return read_story_controls(page, wait_all_choices=False), fingerprint
    finally:
        if group is not None:
            group.dispose()


def tree_report_details(account, checks, outcome):
    lines = [f'Account: {account}', f'Outcome: {outcome}',
             'Rule checked: pause if more than 2 options appear or any option mentions shadow.',
             'Continuing requires exactly 2 labelled, enabled options and an unchanged option list.',
             f'Safety checks recorded: {len(checks)}']
    for index, check in enumerate(checks, 1):
        visible_count = check.get('visible_count', sum(option['painted'] for option in check['options']))
        all_visible = check.get('all_visible', bool(check['options']) and visible_count == check['option_count'])
        lines.extend(['', f'Check {index}: {check["stage"]}', f'Time: {check["checked_at"]}',
                      f'Options found: {check["option_count"]}',
                      f'Visible options: {visible_count} of {check["option_count"]}',
                      'All options visible: ' + ('YES' if all_visible else 'NO'),
                      'Animations complete: ' + ('YES' if check.get('animations_complete', check['settled']) else 'NO'),
                      'Shadow found: ' + ('YES' if check['shadow_found'] else 'NO'),
                      'Reveal complete: ' + ('YES' if check['settled'] else 'NO')])
        for number, option in enumerate(check['options'], 1):
            visibility = 'visible' if option['painted'] else 'hidden / not yet revealed'
            lines.append(f'{number}. {option["text"]} ({visibility})')
    return '\n'.join(lines)


def discard_routine_reports(state):
    for key in ('tree_report_outbox', 'deferred_tree_reports', 'reporting_rotation',
                'last_rotation_report'):
        state.pop(key, None)
    for record in state['accounts'].values():
        record.pop('tree_checkpoint_screenshot', None)
        record.pop('tree_checkpoint_screenshot_error', None)
        deferred = record.pop('notification_deferred', False)
        if deferred and not record.get('notification_urgent'):
            # Old deferred pauses can still carry a protected error.
            record['notification_pending'] = record.get('status') == 'paused'
        if (record.get('status') not in ('paused', 'retry_wait', 'active', 'logging_out')
                and not record.get('notification_urgent')):
            record.pop('notification_pending', None)
    save_state(STATE, state)


def retry_pending_notifications(state, accounts):
    for account in accounts:
        record = state['accounts'].get(account, {})
        if record.get('notification_pending') and record.get('notification_retry_at', 0) <= time.time():
            deliver_account_notification(state, account)


def notifications_pending(state, accounts):
    return any(state['accounts'].get(account, {}).get('notification_pending') for account in accounts)


def story_page_status(page):
    try:
        path = urlsplit(page.url).path
        return {'path': path if path in ('/rotunda', '/archway', '/play') else '[other]',
                'controls': [row for row in story_control_snapshot(page, page.locator('a, button, label[for^="choice-"]'))
                             if row['tag'] in ('A', 'BUTTON', 'LABEL')]}
    except Exception:
        # These flags are cached by Playwright even when the DOM is no longer accessible.
        browser = page.context.browser
        return {'available': False, 'page_closed': page.is_closed(),
                'browser_connected': browser.is_connected() if browser is not None else None}


def prepare_login(page):
    email = login_locator(page, 'EMAIL_SELECTOR')
    entry_selector = os.environ.get('LOGIN_ENTRY_SELECTOR')
    if entry_selector or os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded':
        entry = login_locator(page, 'LOGIN_ENTRY_SELECTOR')
        email.or_(entry).filter(visible=True).first.wait_for(state='visible')
        if not email.is_visible():
            wait_rendered(page, entry)
            entry.click()
    wait_rendered(page, email)


def fill_login_email(page, account):
    submitted = account.upper() if os.environ.get('LOGIN_EMAIL_CASE', 'original') == 'upper' else account
    field = login_locator(page, 'EMAIL_SELECTOR')
    wait_rendered(page, field)
    if os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded':
        print('Entering login email using the recorded click/fill sequence.', flush=True)
        field.click()
        field.fill(submitted)
    else:
        print('Entering login email with paced keystrokes.', flush=True)
        field.fill('')
        field.press_sequentially(submitted, delay=email_typing_delay_ms())
        field.press('Tab')
    if field.input_value() != submitted:
        raise RuntimeError('Email field does not contain the configured account')
    return submitted


class LoginRequestRejected(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'HTTP {status}')


def submit_login_code_request(page):
    field = login_locator(page, 'EMAIL_SELECTOR')
    native_post = field.evaluate('(e) => e.form?.method.toLowerCase() === "post"')
    button = login_locator(page, 'EMAIL_SUBMIT_SELECTOR').filter(visible=True)
    wait_rendered(page, button)
    # Check actionability before the single actual arrow click; trial does not submit.
    button.click(trial=True)
    print('Email entered; clicking the Send me a code arrow.', flush=True)
    if native_post:
        with page.expect_navigation(wait_until='domcontentloaded') as navigation:
            button.click(no_wait_after=True)
        response = navigation.value
        if response is not None:
            print(f'Login form response: HTTP {response.status}', flush=True)
            if response.status >= 400:
                raise LoginRequestRejected(response.status)
    else:
        button.click()


def request_login_email(page, account, before_request=None, restart_page=None):
    for attempt in range(2):
        submitted = fill_login_email(page, account)
        boundary = before_request() if before_request else None
        print(f'Requesting login code for {submitted} (attempt {attempt + 1}/2).', flush=True)
        try:
            submit_login_code_request(page)
            return boundary
        except LoginRequestRejected as error:
            if error.status != 422 or attempt == 1:
                raise
            if restart_page:
                print('Login rejected with HTTP 422; closing the browser before one fresh retry.', flush=True)
                page = restart_page()
            else:
                print('Login rejected with HTTP 422; reloading the login form for one retry.', flush=True)
                page.goto('https://dragonkind.com', wait_until='domcontentloaded')
                prepare_login(page)


def click_transition(page, target, before_click=None, choice=None):
    wait_rendered(page, target)
    before = page.locator('body').inner_text()
    url = page.url
    if before_click is not None:
        before_click()
    if choice is not None:
        choice.evaluate('element => { window.dragonbotSubmittedChoice = element; }')
    target.click()
    if choice is not None:
        page.wait_for_function('() => !window.dragonbotSubmittedChoice?.isConnected')
    else:
        page.wait_for_function('(old) => location.href !== old.url || (document.body && document.body.innerText !== old.text)',
                               arg={'text': before, 'url': url})
    # Missing or ambiguous choices after a transition fail closed.
    page.wait_for_load_state('domcontentloaded')


def execute_choice(page, selection, before_action=None):
    if selection.evaluate('(element) => element.tagName') != 'LABEL':
        click_transition(page, selection, before_click=(
            lambda: before_action('before selection')) if before_action is not None else None)
        return
    control_id = selection.get_attribute('for')
    if not control_id:
        raise RuntimeError('Choice label has no associated input')
    control = page.evaluate("""(id) => {
        const input = document.getElementById(id);
        return input && input.tagName === 'INPUT' && input.type === 'radio' && !input.disabled;
    }""", control_id)
    if not control:
        raise RuntimeError('Choice label does not identify an enabled radio input')
    # The site intentionally dims unselected labels when a saved radio is checked.
    # Playwright still waits for the label to be visible, stable, and clickable.
    if before_action is not None:
        before_action('before selection')
    else:
        wait_choice_options(page, selection)
    selection.click()
    page.wait_for_function('(id) => document.getElementById(id)?.checked === true', arg=control_id)
    # Selection alone does not advance the story; submit only after it is checked.
    submit = visible(page, 'CHOICE_SUBMIT_SELECTOR')
    submit.first.wait_for(state='visible')
    if submit.count() != 1:
        raise RuntimeError('Expected one visible choice submit button')
    def before_submit():
        if before_action is not None:
            before_action('before submission')
        else:
            wait_choice_options(page, selection)
        if not page.evaluate('(id) => document.getElementById(id)?.checked === true', control_id):
            raise StoryPositionError('The confirmed radio choice changed before submission')

    original = selection.element_handle()
    try:
        click_transition(page, submit, before_click=before_submit, choice=original)
    finally:
        original.dispose()



def report_login_progress(stage, progress=None):
    if progress is not None:
        progress(stage)
    print(f'Login: {stage}.', flush=True)


def login_page_status(page):
    # Inspect structure only: never collect input values, body text, tokens, or query strings.
    try:
        path = urlsplit(page.url).path
        controls = {
            'email': login_locator(page, 'EMAIL_SELECTOR'),
            'verification_code': login_locator(page, 'MFA_SELECTOR'),
            'brave_threshing_link': login_locator(page, 'AUTH_READY_SELECTOR'),
            'continue_story_link': page.get_by_role('link', name='Continue your story', exact=True),
            'cooldown': page.locator(os.environ.get('COOLDOWN_SELECTOR') or '#cooldown-label'),
            'profile': page.locator('button[popovertarget="profile"]'),
            'brave_threshing_button': page.get_by_role('button', name='Brave Threshing', exact=True),
            'continue_story_button': page.get_by_role('button', name='Continue your story', exact=True),
            'story_choices': page.locator('form#choices label[for^="choice-"]'),
        }
        return {
            'path': path if path in ('/', '/enter', '/code', '/rotunda', '/archway', '/play') else '[other]',
            'document_ready': page.evaluate('document.readyState'),
            'controls': {name: {'matches': locator.count(), 'visible': locator.filter(visible=True).count() > 0}
                         for name, locator in controls.items()},
        }
    except Exception:
        return {'available': False}


def complete_mfa(page, code, allow_existing_session=False, progress=None):
    report_login_progress('entering the verification code', progress)
    field = login_locator(page, 'MFA_SELECTOR')
    field.fill('')
    # Real typing emits input and keyboard events used by auto-submit forms.
    field.press_sequentially(code)
    if os.environ.get('MFA_AUTO_SUBMIT', 'true').lower() == 'false':
        page.locator(os.environ['MFA_SUBMIT_SELECTOR']).click()
    return confirm_login(page, allow_existing_session=allow_existing_session, progress=progress)


def confirm_login(page, allow_existing_session=False, progress=None):
    # The URL alone never proves authentication; require a logged-in UI marker.
    report_login_progress('waiting for the verification form to close', progress)
    login_locator(page, 'MFA_SELECTOR').wait_for(state='hidden')
    recorded = os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded'
    authenticated_paths = ('/rotunda', '/archway', '/play')
    if recorded and urlsplit(page.url).path not in authenticated_paths:
        report_login_progress('opening Rotunda after verification', progress)
        page.goto('https://dragonkind.com/rotunda', wait_until='domcontentloaded')
    report_login_progress('waiting for authenticated page controls', progress)
    ready = login_locator(page, 'AUTH_READY_SELECTOR')
    if not (recorded and allow_existing_session):
        ready.wait_for(state='visible')
        return 'ready'
    cooldown = page.locator('#cooldown-label')
    profile = page.locator('button[popovertarget="profile"]')
    archway = page.get_by_role('button', name='Brave Threshing', exact=True).or_(
        page.get_by_role('button', name='Continue your story', exact=True)).filter(visible=True)
    story = page.locator('form#choices label[for^="choice-"]')
    ready.or_(cooldown).or_(profile).or_(archway).or_(story).filter(visible=True).first.wait_for(state='visible')
    current = urlsplit(page.url)
    if current.hostname != 'dragonkind.com' or current.path not in authenticated_paths:
        raise RuntimeError('Expected an authenticated Dragonkind page')
    if cooldown.is_visible():
        return 'cooldown'
    if ready.is_visible():
        return 'ready'
    if current.path == '/archway' and archway.count() == 1:
        return 'archway'
    return 'in_progress' if current.path in ('/archway', '/play') else 'authenticated'


CONTINUE_NAME = re.compile(r'^Continue$', re.IGNORECASE)
BURN_NOTICE = 'Brush off the burn, read up on the Guide to Dragonkind, and come back in a few hours.'


def death_result(page):
    # The Orange ending has its own retry notice. It may share a paragraph
    # with the next sentence, and installed .env files only know the older text.
    return page.locator(os.environ['DEATH_SELECTOR']).or_(page.get_by_text(BURN_NOTICE)).filter(visible=True)


def wait_story_ready(page, allow_result=False, result_marker=None):
    ready = story_controls(page).or_(death_result(page))
    if allow_result:
        ready = ready.or_(page.get_by_role('link', name=CONTINUE_NAME))
    if os.environ.get('DEATH_NARRATIVE_SELECTOR'):
        ready = ready.or_(page.locator(os.environ['DEATH_NARRATIVE_SELECTOR']))
    if result_marker is not None:
        ready = ready.or_(result_marker)
    ready.filter(visible=True).first.wait_for(state='visible')


def finish_known_death_pages(page, *, orange_run=False):
    # Narrative pages are a route to confirmation, not themselves proof of death.
    narrative_selector = os.environ.get('DEATH_NARRATIVE_SELECTOR')
    narrative = page.locator(narrative_selector).filter(visible=True) if narrative_selector else None
    terminal = death_result(page)
    for step in range(3):
        if terminal.count():
            wait_rendered(page, terminal.first)
            return True
        if orange_run:
            orange_run = False
            if continue_story_narrative(
                page, 'orange_result',
                'Though you acted on instinct, this dragon has found your decisions foolish and you have been incinerated.',
            ):
                print('Advanced past the Orange incineration scene. Waiting for the final retry notice.', flush=True)
                ready = terminal if narrative is None else terminal.or_(narrative)
                ready.first.wait_for(state='visible')
                continue
        if narrative is None or not narrative.count():
            if step:
                raise RuntimeError('Unrecognized page during death confirmation')
            return False
        onward = visible(page, 'DEATH_PAGE_NEXT_SELECTOR')
        onward.first.wait_for(state='visible')
        if onward.count() != 1:
            raise RuntimeError('Expected one Continue on a known death narrative page')
        click_transition(page, onward)
    raise RuntimeError('Known death narrative did not reach a result screen')


def observe_site_cooldown(page, fallback_seconds):
    labels = page.locator(os.environ.get('COOLDOWN_SELECTOR') or '#cooldown-label').filter(visible=True)
    labels.first.wait_for(state='visible')
    if labels.count() != 1:
        raise CooldownEvidenceError('Expected exactly one visible cooldown label')
    label = labels.first
    wait_rendered(page, label)
    observation = label.evaluate("""(element) => {
        const container = element.closest('.cooldown') || element.closest('section') || element.parentElement;
        const timers = [...(container.matches('[data-countdown]') ? [container] : []),
                        ...container.querySelectorAll('[data-countdown]')];
        return {label: element.textContent.trim(), countdown_datetimes: timers.map(timer => timer.getAttribute('datetime')),
                countdown_text: timers.map(timer => timer.textContent.trim()).join(' / ')};
    }""")
    if not observation['label']:
        raise CooldownEvidenceError('The cooldown label is empty')
    return cooldown_evidence(observation, time.time(), fallback_seconds)


def site_cooldown_deadline(page, fallback_seconds):
    return observe_site_cooldown(page, fallback_seconds)['observed_deadline']


def confirm_account_cooldown(page, route, state, account, context):
    evidence = observe_site_cooldown(page, route['cooldown_seconds'])
    record = state['accounts'][account]
    deadline = max(record.get('next_run', 0), evidence['observed_deadline'])
    evidence.update(context=context, scheduled_next_run=deadline,
                    death_screen_seen=context != 'already_cooling_on_login' and bool(record.get('death_screen_seen')))
    record.update(status='logging_out', next_run=deadline, cooldown_confirmation=evidence)
    if route.get('blue_mode') and not route.get('checklist_handoff'):
        attempt = record.get('blue_attempt', {})
        if attempt.get('round_id') == state['blue_round']['id'] and attempt.get('death_outcome'):
            evidence.update(death_screen_seen=True, ending_transition_confirmed=True)
            if not record_blue_result(state, account, attempt['death_outcome'], attempt['id'], evidence):
                raise StoryPositionError('The Blue route death could not be recorded for the current round')
            record.pop('blue_attempt')
    else:
        attempt = record.get('checklist_attempt')
        replay = state.get('checklist_replay')
        attributable = replay is None or attempt_matches_replay(attempt, replay, replay_route(replay))
        if replay:
            record['handoff_checked_for_replay'] = replay['id']
        ending_transition = bool(attempt and attempt.get('ending_transition_confirmed'))
        if ending_transition:
            evidence['ending_transition_confirmed'] = True
        if attributable and (context != 'already_cooling_on_login' or ending_transition):
            award_completion(record, evidence)
        else:
            record.pop('checklist_attempt', None)
    save_state(STATE, state)
    print(f'Site cooldown confirmed for {account}: {datetime.fromtimestamp(deadline).astimezone().isoformat()} '
          f'({evidence["source"]}).', flush=True)
    return deadline


def logout_from_profile(page):
    if os.environ.get('PROFILE_SELECTOR'):
        profile = visible(page, 'PROFILE_SELECTOR')
        wait_rendered(page, profile)
        profile.click()
    sign_out = page.locator(os.environ['SIGN_OUT_SELECTOR']).filter(visible=True)
    wait_rendered(page, sign_out)
    sign_out.click()
    prepare_login(page)


def account_ready_for_story(page, route, state, account, login_status):
    cooldown = page.locator(os.environ.get('COOLDOWN_SELECTOR') or '#cooldown-label')
    recorded = os.environ.get('LOGIN_FLOW', 'recorded') == 'recorded'
    if not recorded and not cooldown.is_visible():
        return True
    ready = login_locator(page, 'AUTH_READY_SELECTOR')
    if login_status in ('in_progress', 'archway'):
        print('Opening Rotunda to use the recorded story entry path.', flush=True)
        page.goto('https://dragonkind.com/rotunda', wait_until='domcontentloaded')
        login_status = 'authenticated'
    # Profile can appear before the animated ready/cooldown panel; wait for that panel.
    if login_status == 'authenticated':
        print('Login confirmed; waiting for Brave Threshing, Continue your story, or the cooldown panel.', flush=True)
        ready.or_(cooldown).filter(visible=True).first.wait_for(state='visible')
    if not cooldown.is_visible():
        wait_rendered(page, ready)
    if cooldown.is_visible():
        record = state['accounts'][account]
        confirm_account_cooldown(page, route, state, account, 'already_cooling_on_login')
        logout_from_profile(page)
        record.update(status='cooldown', step=0)
        save_state(STATE, state)
        print(f'{account} is already cooling down; moving to the next account.', flush=True)
        return False
    return True


def verify_rotunda_link(page, result):
    target = urlsplit(urljoin(page.url, result.get_attribute('href') or ''))
    if target.scheme != 'https' or target.netloc != 'dragonkind.com' or target.path != '/rotunda':
        raise StoryPositionError('Story result link must lead to Rotunda')


def finish_story_result(page, route, state, account, result=None):
    """Reach Rotunda through the observed result before committing any credit."""
    record = state['accounts'][account]
    attempt = record.get('checklist_attempt')
    replay = state.get('checklist_replay')
    assigned_attempt = replay and attempt_matches_replay(attempt, replay, replay_route(replay))
    if (attempt and not attempt.get('pending')
            and accepted_route_is_complete(attempt['route'], attempt['accepted'])):
        attempt['tree_ending_verified'] = True
    if result is not None:
        verify_rotunda_link(page, result)
        click_transition(page, result)
        if attempt and attempt.get('tree_ending_verified'):
            attempt['ending_transition_confirmed'] = True
            save_state(STATE, state)
        confirm_account_cooldown(page, route, state, account, 'after_recorded_ending')
        logout_from_profile(page)
    else:
        logout_after_death(page, on_cooldown=lambda: confirm_account_cooldown(
            page, route, state, account, 'after_confirmed_death'))
    record.update(status='cooldown', step=0)
    save_state(STATE, state)
    if assigned_attempt and not verified_row_credit(record, replay_route(replay), replay['id']):
        raise StoryPositionError('The story ended before the assigned route and tree ending were verified')


def resumed_stage(plan, labels):
    matches = []
    for index, stage in enumerate(stages(plan)):
        try:
            select_stage(stage, plan, labels)
        except StoryPositionError:
            continue
        matches.append(index)
    if len(matches) != 1:
        raise StoryPositionError('Cannot uniquely identify the resumed story choice')
    return matches[0]


def emailed_selection(state, account, attempt, stage, labels, key='route_review'):
    review = state.get(key, {})
    answer = review.get('answer')
    replay = state['checklist_replay']
    if (type(answer) is not int or answer not in review['allowed'] or review['account'] != account
            or review['replay_id'] != replay['id'] or review['row'] != replay['row']
            or review['attempt_id'] != attempt['id'] or review['route'] != attempt['route']
            or review['stage'] != stage or sorted(fingerprint(review['options'])) != sorted(fingerprint(labels))):
        return None
    approved = normalized(review['options'][answer - 1])
    return next((i - 1 for i in reviewable_choices(stage, attempt['route'], labels)
                 if normalized(labels[i - 1]) == approved), None)


def follow_checklist(page, route, state, account, rechecking_open_menu=False):
    record = state['accounts'][account]
    attempt = record.get('checklist_attempt')
    replay = state.get('checklist_replay')
    if replay:
        plan = replay_route(replay)
        if continuing_earlier_story(attempt, replay):
            plan = tuple(attempt['route'])
        elif not attempt_matches_replay(attempt, replay, plan) or not (
                attempt.get('entry_confirmed') or attempt['accepted']):
            attempt = None
    else:
        plan = tuple(attempt['route']) if attempt else next_route(record)
    index = accepted_progress_index(plan, attempt['accepted']) if attempt else None
    if attempt and index is None:
        raise StoryPositionError('The saved story choices do not form the assigned route')
    foreign_story = 'The open story could not be matched to a saved route'
    tentative_start = False
    assessment_submitted = False
    onward_count = 0
    option_history = StoryOptionHistory(STATE.with_name('story-options.json'))
    key = review_key(route.get('blue_mode'))
    for _ in range(70):
        wait_story_ready(page, allow_result=True)
        death_visible = death_result(page).count()
        if rechecking_open_menu and death_visible:
            raise StoryPositionError('The open story no longer shows the menu sent for review')
        if replay and not attempt and death_visible:
            raise StoryPositionError(foreign_story)
        if (not replay or attempt) and (death_visible or (
                not rechecking_open_menu and (index is None or index < len(stages(plan)))
                and finish_known_death_pages(page))):
            record['death_screen_seen'] = True
            wait_rendered(page, death_result(page).first)
            finish_story_result(page, route, state, account)
            return
        result = page.get_by_role('link', name=CONTINUE_NAME).filter(visible=True)
        rows = read_story_controls(page, wait_all_choices=False)
        action_rows = [row for row in rows if row['tag'] == 'LABEL']
        result_rows = [row for row in story_control_snapshot(page, result) if row['painted']]
        if rechecking_open_menu and result_rows:
            raise StoryPositionError('The open story no longer shows the menu sent for review')
        if result_rows:
            if replay and not attempt:
                raise StoryPositionError(foreign_story)
            if len(result_rows) != 1 or rows:
                raise StoryPositionError('Story result has ambiguous continuation controls')
            finish_story_result(page, route, state, account, result.nth(result_rows[0]['index']))
            return
        if not action_rows and os.environ.get('LOGIN_FLOW', 'recorded') != 'recorded':
            controls = {normalized(label) for label in (*ENTRY, 'Continue')}
            action_rows = [row for row in rows if normalized(row['text']) not in controls]
        if not action_rows:
            if rechecking_open_menu:
                raise StoryPositionError('The open story no longer shows the menu sent for review')
            onward = [row for row in rows if normalized(row['text']) in
                      {normalized(label) for label in (*ENTRY, 'Continue')}]
            max_onward = 3 if index is not None and index == len(stages(plan)) else 12
            if len(onward) != 1 or onward_count >= max_onward:
                raise StoryPositionError('Expected one known story continuation')
            label = normalized(onward[0]['text'])
            if replay and not attempt and label == 'continue your story':
                attempt = resume_archived_story(record, replay, account)
                if attempt:
                    plan = tuple(attempt['route'])
                    index = accepted_progress_index(plan, attempt['accepted'])
                    save_state(STATE, state)
                    print(f'{account} resuming earlier route {route_key(plan)} before the verification replay.', flush=True)
            if replay and not attempt and label != 'brave threshing':
                raise StoryPositionError(foreign_story)
            starts_story = (label == 'brave threshing' and onward[0]['tag'] == 'BUTTON'
                            and not tentative_start)
            if starts_story:
                if replay:
                    plan = replay_route(replay)
                    record['handoff_checked_for_replay'] = replay['id']
                    attempt = start_attempt(record, plan=plan, replay_id=replay['id'])
                else:
                    attempt = start_attempt(record)
                    plan = tuple(attempt['route'])
                index = 0
                tentative_start = True
                assessment_submitted = False
                save_state(STATE, state)
                print(f'{account} starting {route_key(plan)}.', flush=True)
            elif label == 'continue your story' and attempt and not (
                    attempt.get('entry_confirmed') or attempt['accepted'] or attempt.get('pending')):
                record.pop('checklist_attempt', None)
                attempt = None
                index = None
                save_state(STATE, state)
            click_transition(page, story_controls(page).nth(onward[0]['index']))
            if starts_story:
                attempt['entry_confirmed'] = True
                save_state(STATE, state)
            onward_count += 1
            continue

        onward_count = 0
        route_stages = stages(plan)
        group = tree_choice_group(page, rows)
        try:
            snapshot = checkpoint_snapshot(page, group)
            all_labels = [option['text'] for option in snapshot['options']]
            menu_index = story_stage_for_menu(route_stages, index, all_labels)
            expected_stage = route_stages[menu_index] if menu_index is not None and menu_index < len(route_stages) else None
            tree_choices = any(story_matches(all_labels, options) for options in CHOICES['post_tree'])
            mentions_shadow = shadow(all_labels)
            pending = attempt.get('pending') if attempt else None
            if pending and pending['stage'] == 'after_sighting' and menu_index != index and expected_stage == 'scream':
                # The optional walk left no route-defining choice to verify.
                attempt.pop('pending')
                save_state(STATE, state)
                pending = None

            def record_tree_options(options):
                option_history.record('post_tree', route_key(plan) if attempt else None, options)

            if pending and (pending['stage'] != expected_stage
                            or sorted(pending['options']) != sorted(fingerprint(all_labels))):
                if replay:
                    tree_anomaly = mentions_shadow or (
                        (expected_stage == 'post_tree' or tree_choices) and len(all_labels) > 2)
                    if tree_anomaly:
                        check_tree_checkpoint(page, state, account, 'initial', record_options=record_tree_options,
                                              initial_snapshot=snapshot)
                    option_history.record(expected_stage, route_key(plan), snapshot['options'])
                    raise StoryPositionError('An interrupted choice could not be verified')
                # A changed scene cannot prove which choice the interrupted submit accepted.
                record.pop('checklist_attempt', None)
                save_state(STATE, state)
                attempt = None
                index = None
                expected_stage = None
            route_name = route_key(plan) if attempt else None
            checkpoint = expected_stage == 'post_tree' or tree_choices or mentions_shadow

            if checkpoint:
                if expected_stage == 'post_tree':
                    record['step'] = index
                rows, expected = check_tree_checkpoint(
                    page, state, account, 'initial', record_options=record_tree_options,
                    initial_snapshot=snapshot)
            else:
                option_history.record(expected_stage, route_name, snapshot['options'])
                rows = read_story_controls(page)
                option_history.record(expected_stage, route_name, checkpoint_snapshot(page, group)['options'])
        finally:
            if group is not None:
                group.dispose()
        action_tag = action_rows[0]['tag']
        rows = [row for row in rows if row['tag'] == action_tag
                and normalized(row['text']) != 'continue']
        labels = [row['text'] for row in rows]
        scene = fingerprint(labels)
        if replay and not attempt:
            raise StoryPositionError(foreign_story)
        if index is None:
            index = resumed_stage(plan, labels)
        else:
            index = story_stage_for_menu(route_stages, index, labels)
        if index >= len(route_stages):
            raise StoryPositionError('Unexpected choice after the supported tree ending')
        stage = route_stages[index]
        review = None
        saved_review = state.get(key, {})
        if replay and attempt and type(saved_review.get('answer')) is int:
            selection = emailed_selection(state, account, attempt, stage, labels, key)
            if selection is None:
                error = StoryPositionError('The current menu differs from the menu approved by email')
                raise ChoiceReviewRequired(error, attempt, stage, labels)
            review = saved_review
        else:
            try:
                selection = select_stage(stage, plan, labels)
            except StoryPositionError as error:
                if not replay or not attempt:
                    raise
                raise ChoiceReviewRequired(error, attempt, stage, labels) from None
        if stage == 'cadet' and plan[-1] == 'bigger' and not assessment_submitted:
            accepted = attempt['accepted'] if attempt else []
            if not (accepted and accepted[-1]['stage'] == 'assess'
                    and accepted_label_matches(accepted[-1], plan)):
                raise StoryPositionError('The bigger-cadet choice requires an accepted assessment')
        label = labels[selection]
        record['step'] = index
        print(f'Story choice for {account} ({stage}): {label}', flush=True)

        target = story_controls(page).nth(rows[selection]['index'])

        def before_action(action):
            if checkpoint:
                check_tree_checkpoint(page, state, account, action, expected=expected,
                                      record_options=record_tree_options)
            elif rows[selection]['tag'] == 'LABEL':
                wait_choice_options(page, target)
            if review:
                live_group = tree_choice_group(page, [rows[selection]])
                try:
                    live = checkpoint_snapshot(page, live_group)['options']
                    live_labels = [option['text'] for option in live]
                    if shadow(live_labels):
                        raise TreeCheckpointReview('A story option mentions shadow')
                    if sorted(fingerprint(live_labels)) != sorted(scene) or not all(
                            option['enabled'] and option['painted'] for option in live):
                        raise StoryPositionError('The approved menu changed before the choice was submitted')
                finally:
                    if live_group is not None:
                        live_group.dispose()
            if normalized(target.inner_text()) != normalized(label):
                raise StoryPositionError('The expected choice changed before clicking')
            if attempt and (action == 'before submission' or rows[selection]['tag'] != 'LABEL'):
                attempt['pending'] = {'stage': stage, 'options': scene}
                save_state(STATE, state)

        execute_choice(page, target, before_action=before_action)
        assessment_submitted = stage == 'assess'
        if attempt:
            accept_choice(attempt, stage, label, review=review)
            if review:
                state.pop(key)
            save_state(STATE, state)
        rechecking_open_menu = False
        index += 1
    raise StoryPositionError('Story exceeded its supported continuation limit')


def blue_menu_snapshot(page, group, stage, *, target='blue'):
    snapshot = (checkpoint_snapshot(page, None) if group is None else group.evaluate(
        '(group) => group.isConnected ? (' + CHOICE_OPTIONS_JS + ')(group) : null'))
    if snapshot is None:
        # A lookup can give the page time to replace the form. Inspect its live
        # replacement for Shadow before rejecting the stale choice.
        live_group = tree_choice_group(page, story_control_snapshot(page))
        try:
            live = checkpoint_snapshot(page, live_group)
            if shadow(option['text'] for option in live['options']):
                raise BlueShadowReview(stage, live['options'], target=target)
        finally:
            if live_group is not None:
                live_group.dispose()
        raise StoryPositionError(f'The {target.title()} route menu was replaced while checking its choices')
    if shadow(option['text'] for option in snapshot['options']):
        raise BlueShadowReview(stage, snapshot['options'], target=target)
    return snapshot


def observe_blue_meadow(page, group):
    """Wait for a Blue option before using the Orange fallback."""
    if group is None:
        raise StoryPositionError('Cannot observe the complete Meadow choice menu')
    print(f'Watching the Meadow for a Blue option for up to {BLUE_MEADOW_OBSERVATION_SECONDS:g}s.', flush=True)
    result = page.wait_for_function("""({group, started, duration}) => {
        const inspect = """ + CHOICE_OPTIONS_JS + """;
        if (!group.isConnected) return {changed: true};
        const options = inspect(group).options;
        if (options.some(option => /shadow/i.test(option.text))) return {shadow: options};
        if (options.some(option => /^approach (the )?blue( dragon)?[.!]?$/i.test(option.text)) ||
            performance.now() - started >= duration) return {changed: false};
        return false;
    }""", arg={'group': group, 'started': page.evaluate('performance.now()'),
              'duration': BLUE_MEADOW_OBSERVATION_SECONDS * 1000},
        polling=100, timeout=max(page_timeout_ms(), (BLUE_MEADOW_OBSERVATION_SECONDS + 1) * 1000))
    try:
        marker = result.json_value()
    finally:
        result.dispose()
    if marker.get('shadow'):
        raise BlueShadowReview('meadow', marker['shadow'])
    return not marker['changed']


def bond_target_for_attempt(state, account, attempt):
    if attempt:
        stage = attempt['stage']
        can_switch = stage in ('meadow', 'blue_dragon_bonding') and not attempt.get('pending')
        if not can_switch and (stage in BLUE_TERMINALS or stage.startswith(
                ('blue_dragon_', 'brown_dragon_', 'orange_dragon_')) or stage == 'meadow'):
            return attempt.get('target', 'blue')
    return blue_target(state, account)


def continue_story_narrative(page, stage, narrative, *, target='blue'):
    marker = page.get_by_text(narrative, exact=True).filter(visible=True)

    def painted_indices(controls):
        return [row['index'] for row in story_control_snapshot(page, controls) if row['painted']]

    if not painted_indices(marker):
        return False
    onward = page.get_by_role('button', name=CONTINUE_NAME).or_(
        page.get_by_role('link', name=CONTINUE_NAME)).filter(visible=True)
    positions = painted_indices(onward)
    if len(positions) != 1:
        raise StoryPositionError('Expected one painted Continue on the documented narrative page')

    def before_click():
        options = page.evaluate('() => (' + CHOICE_OPTIONS_JS + ')(document.body).options')
        if shadow(option['text'] for option in options):
            raise BlueShadowReview(stage, options, target=target)
        # The site retains adjacent scenes in the DOM while their choices are hidden.
        if (any(option['painted'] for option in options) or len(painted_indices(marker)) != 1
                or painted_indices(onward) != positions):
            raise StoryPositionError('The active story controls changed before the documented Continue')

    click_transition(page, onward.nth(positions[0]), before_click=before_click)
    return True


def is_red_valley_departure(attempt):
    if not attempt or attempt['stage'] != 'red_valley_departure' or attempt.get('pending'):
        return False
    accepted = attempt.get('accepted', ())
    return bool(accepted and accepted[-1]['stage'] == 'red_valley_bonding')


def verified_blue_stage(attempt, labels, *, target):
    stage = attempt['stage']
    if attempt.get('pending'):
        return stage
    if is_red_valley_departure(attempt) and recognized_post_red_meadow(labels):
        return 'meadow'
    accepted = (attempt.get('accepted') or [])[-2:]
    if (stage == 'first_sighting' and [choice['stage'] for choice in accepted] == [BLUE_START, 'alone_direction']
            and all(blue_review_candidates(choice['stage'], [choice['label']], target=target) for choice in accepted)
            and recognized_blue_menu('red_valley_bonding', labels, target=target)):
        return 'red_valley_bonding'
    return stage


def active_blue_choice(page, group, control):
    controls = story_controls(page)
    indices = controls.evaluate_all("""(elements, {group, control}) => {
        const painted = """ + PAINTED_ELEMENT_JS + """;
        return elements.flatMap((element, index) =>
            element.matches('label') && element.getAttribute('for') === control && painted(element) &&
            (element.control?.form || element.closest('form') || element.parentElement) === group ? [index] : []);
    }""", arg={'group': group, 'control': control})
    if len(indices) != 1:
        raise StoryPositionError('Expected one painted choice in the active story form')
    return controls.nth(indices[0])


def follow_blue_route(page, route, state, account, rechecking_open_menu=False):
    """Play the documented center route and save only observed outcomes."""
    record = state['accounts'][account]
    attempt = record.get('blue_attempt')
    round_id = state['blue_round']['id']
    if attempt and attempt['round_id'] != round_id:
        raise StoryPositionError('The saved bonding story belongs to a different round')
    bond_target = bond_target_for_attempt(state, account, attempt)
    dragon = bond_target.title()
    if attempt and attempt.get('target', 'blue') != bond_target:
        attempt['target'] = bond_target
        save_state(STATE, state)
    history = StoryOptionHistory(STATE.with_name('story-options.json'))
    bond_marker = page.get_by_text(BOND_RESULTS[bond_target]).filter(visible=True)
    meadow_observed = False
    advisor = advise_guide_menu if os.environ.get('OPENAI_API_KEY', '').strip() else None
    onward_labels = {normalized(label) for label in (*ENTRY, 'Continue')}
    for _ in range(70):
        wait_story_ready(page, allow_result=True, result_marker=bond_marker)
        rows = story_control_snapshot(page)
        if (rows and not any(row['painted'] for row in rows) and not bond_marker.is_visible()
                and not death_result(page).count()):
            # A menu can have layout before its first label is painted.
            page.wait_for_function("""(onward) => {
                const painted = """ + PAINTED_ELEMENT_JS + """;
                const controls = [...document.querySelectorAll('label[for^="choice-"], button[data-page-next]')];
                const buttons = [...document.querySelectorAll('button, a')];
                return controls.some(painted) || buttons.some(button =>
                    onward.includes(button.innerText.trim().toLowerCase()) && painted(button));
            }""", arg=list(onward_labels))
            rows = story_control_snapshot(page)
        rows = [row for row in rows if row['painted']]
        actions = [row for row in rows if row['tag'] == 'LABEL']
        if not actions:
            actions = [row for row in rows if row['tag'] == 'BUTTON' and normalized(row['text']) not in onward_labels]
        stage = attempt['stage'] if attempt else BLUE_START
        if shadow(row['text'] for row in actions):
            raise BlueShadowReview(stage, actions, target=bond_target)

        if not actions:
            if rechecking_open_menu:
                raise StoryPositionError(f'The open {dragon} story no longer shows the reviewed menu')
            orange_run = bool(attempt and stage == 'orange_result' and not attempt.get('pending')
                              and attempt['accepted'] and attempt['accepted'][-1]['stage'] == 'orange_dragon_approach')
            if attempt and finish_known_death_pages(page, orange_run=orange_run):
                record['death_screen_seen'] = True
                attempt['death_outcome'] = 'orange_death' if orange_run else 'died'
                save_state(STATE, state)
                logout_after_death(page, on_cooldown=lambda: confirm_account_cooldown(
                    page, route, state, account, 'after_confirmed_death'))
                record.update(status='cooldown', step=0)
                save_state(STATE, state)
                return
            if stage == f'{bond_target}_result' and attempt and not attempt.get('pending') and bond_marker.count() == 1:
                wait_rendered(page, bond_marker)
                evidence = {'bond_text': bond_marker.inner_text().strip(),
                            'confirmed_at': datetime.now().astimezone().isoformat()}
                if not record_blue_result(state, account, f'{bond_target}_bond', attempt['id'], evidence,
                                          target=bond_target):
                    raise StoryPositionError(f'The {dragon} bond could not be recorded for the current round')
                record.pop('blue_attempt')
                record.update(status=BOND_STATUSES[f'{bond_target}_bond'], step=0)
                save_state(STATE, state)
                print(f'{dragon} Dragon bond confirmed for {account}.', flush=True)
                return
            narrative = BLUE_NARRATIVE_CONTINUES.get(stage)
            if (attempt and narrative and (stage != 'red_valley_departure' or is_red_valley_departure(attempt))
                    and continue_story_narrative(page, stage, narrative, target=bond_target)):
                if stage == 'red_valley_departure':
                    attempt['accepted'].append({'stage': stage, 'label': 'Continue'})
                    attempt['stage'] = 'meadow'
                    record['step'] = len(attempt['accepted'])
                    save_state(STATE, state)
                continue
            onward = [row for row in rows if normalized(row['text']) in onward_labels]
            if len(onward) != 1:
                raise StoryPositionError(f'Expected one {dragon} story continuation or an explicit result')
            row = onward[0]
            label = normalized(row['text'])
            if label == 'brave threshing' and row['tag'] == 'BUTTON':
                bond_target = blue_target(state, account)
                dragon = bond_target.title()
                bond_marker = page.get_by_text(BOND_RESULTS[bond_target]).filter(visible=True)
                attempt = {'id': uuid4().hex, 'round_id': round_id, 'stage': BLUE_START,
                           'target': bond_target, 'accepted': []}
                record['blue_attempt'] = attempt
                save_state(STATE, state)
                print(f'{account} starting the {dragon} Dragon route.', flush=True)
            elif not attempt and label != 'brave threshing':
                raise StoryPositionError('The open story has no saved bonding or checklist attempt')
            click_transition(page, story_controls(page).nth(row['index']))
            continue

        group = tree_choice_group(page, actions)
        try:
            blue_menu_snapshot(page, group, stage, target=bond_target)
            if group is not None:
                wait_choice_options(page, story_controls(page).nth(actions[0]['index']))
            snapshot = blue_menu_snapshot(page, group, stage, target=bond_target)
            options = snapshot['options']
            labels = [option['text'] for option in options]
            menu = sorted(fingerprint(labels))
            menu_verified = snapshot['settled'] and all(option['enabled'] for option in options)
            if group is None:
                menu_verified = menu_verified and sorted(fingerprint(row['text'] for row in actions)) == menu
                labels = [row['text'] for row in actions]
            live_stage = verified_blue_stage(attempt, labels, target=bond_target) if attempt and menu_verified else stage
            if live_stage != stage:
                prior_review = state.get('blue_review', {})
                if (prior_review.get('account') == account and prior_review.get('blue_round_id') == round_id
                        and prior_review.get('attempt_id') == attempt['id']
                        and prior_review.get('stage') == stage):
                    state.pop('blue_review')
                print(f'Recovered the saved {dragon} route at the verified {live_stage.replace("_", " ")} menu.',
                      flush=True)
                stage = attempt['stage'] = live_stage
                save_state(STATE, state)
                rechecking_open_menu = False
            history.record(stage, bond_target, options)
            if not menu_verified:
                raise StoryPositionError(f'Could not verify every enabled option on the {dragon} route menu')
            if not attempt:
                raise StoryPositionError(f'The open story could not be tied to a saved {dragon} attempt')
            if attempt.get('pending') and attempt['pending'] != {'stage': stage, 'options': menu}:
                raise StoryPositionError(f'An interrupted {dragon} route choice could not be verified')
            if stage in BLUE_TERMINALS:
                raise StoryPositionError(f'Unexpected choice menu after the last documented {dragon} route action')

            saved_review = state.get('blue_review', {})
            answer = saved_review.get('answer')
            choice_source = None
            try:
                if (type(answer) is int and 'expected' in saved_review
                        and saved_review.get('target', 'blue') == bond_target):
                    if (saved_review['account'] != account or saved_review['blue_round_id'] != round_id
                            or saved_review['attempt_id'] != attempt['id'] or saved_review['stage'] != stage
                            or sorted(fingerprint(saved_review['options'])) != menu or answer not in saved_review['allowed']):
                        raise StoryPositionError(f'The live {dragon} menu differs from the menu approved by email')
                    approved = normalized(saved_review['options'][answer - 1])
                    matched = [choice for choice in blue_review_candidates(stage, labels, target=bond_target)
                               if normalized(choice.label) == approved]
                    if len(matched) != 1:
                        raise StoryPositionError(f'The approved {dragon} route choice is unavailable')
                    selection = matched[0]
                else:
                    try:
                        selection = choose_blue(stage, labels, target=bond_target)
                    except StoryPositionError:
                        if (advisor and bond_target == 'blue' and stage == 'meadow' and len(labels) == 2 and not meadow_observed
                                and not any(re.search(r'\bblue\b', normalized(label)) for label in labels)):
                            # Look for a late Blue choice before consulting on an Orange fallback.
                            meadow_observed = observe_blue_meadow(page, group)
                            continue
                        selection, choice_source = blue_guide_fallback(stage, labels, advisor, target=bond_target)
                        if selection is None:
                            if choice_source and record_blue_guide_event(
                                    state, account, stage, choice_source, 'unresolved'):
                                save_state(STATE, state)
                            raise
            except StoryPositionError as error:
                allowed = [choice.choice_index + 1 for choice in blue_review_candidates(stage, labels, target=bond_target)
                           if menu.count(normalized(choice.label)) == 1]
                raise ChoiceReviewRequired(error, attempt, stage, labels,
                                           expected=blue_expected(stage, target=bond_target), allowed=allowed) from error

            if stage == 'meadow' and selection.next_stage == 'orange_dragon_bonding' and not meadow_observed:
                meadow_observed = observe_blue_meadow(page, group)
                continue
            if group is None:
                target = story_controls(page).nth(actions[selection.choice_index]['index'])
            else:
                target = active_blue_choice(page, group, options[selection.choice_index]['control'])

            def before_action(action):
                current = blue_menu_snapshot(page, group, stage, target=bond_target)
                if (sorted(fingerprint(option['text'] for option in current['options'])) != menu
                        or not all(option['enabled'] for option in current['options'])
                        or (group is not None and not target.evaluate("""(label, group) =>
                            (label.control?.form || label.closest('form') || label.parentElement) === group""", arg=group))
                        or normalized(target.inner_text()) != normalized(selection.label)):
                    raise StoryPositionError(f'The {dragon} route choice changed before it could be submitted')
                if action == 'before submission' or group is None:
                    attempt['pending'] = {'stage': stage, 'options': menu}
                    save_state(STATE, state)

            print(f'Story choice for {account} ({dragon} route, {stage}): {selection.label}', flush=True)
            try:
                if choice_source == 'openai' and group is not None:
                    before_action('after lookup')
                execute_choice(page, target, before_action=before_action)
            except Exception:
                if choice_source == 'openai' and record_blue_guide_event(state, account, stage, choice_source, 'unresolved'):
                    save_state(STATE, state)
                raise
            attempt['accepted'].append({'stage': stage, 'label': selection.label})
            attempt['stage'] = selection.next_stage
            attempt.pop('pending', None)
            if saved_review.get('answer') is not None:
                state.pop('blue_review')
            if choice_source:
                record_blue_guide_event(state, account, stage, choice_source, 'selected', selection.label)
            record['step'] = len(attempt['accepted'])
            save_state(STATE, state)
            rechecking_open_menu = False
            meadow_observed = False
        finally:
            if group is not None:
                group.dispose()
    raise StoryPositionError(f'{dragon} route exceeded the supported number of story scenes')


def logout_after_death(page, on_cooldown=None):
    # This function must never use the ordinary Continue button as proof of death.
    if not death_result(page).count():
        raise RuntimeError('Logout sequence requires a confirmed death screen')
    burn = page.get_by_text(BURN_NOTICE).filter(visible=True)
    if burn.count():
        print('Confirmed the “Brush off the burn” result. Following Continue to Rotunda.', flush=True)
        # Ignore the hidden page-next button and the header's Rotunda shortcut.
        onward = page.get_by_role('link', name=CONTINUE_NAME).filter(visible=True)
        onward.first.wait_for(state='visible')
        if onward.count() != 1:
            raise StoryPositionError('Expected one Continue link on the Orange death screen')
        click_transition(page, onward, before_click=lambda: verify_rotunda_link(page, onward))
    else:
        for name in ('DEATH_CONTINUE_SELECTOR', 'ROTUNDA_SELECTOR'):
            if os.environ.get(name):
                click_transition(page, visible(page, name))
    if os.environ.get('COOLDOWN_SELECTOR'):
        wait_rendered(page, page.locator(os.environ['COOLDOWN_SELECTOR']).filter(visible=True).first)
    if on_cooldown is not None:
        on_cooldown()
    logout_from_profile(page)


def migrate_account_notification(record, account):
    record.setdefault('error_outbox', []).append({
        'subject': record.get('notification_subject', 'Dragonkind automation paused'),
        'body': record.get('notification_body') or (
            f'Account: {account}\nReason: {record.get("reason", "Paused")}\n' + record.get('notification_details', '')),
        'retry_at': record.get('notification_retry_at', 0),
    })


def deliver_account_notification(state, account):
    record = state['accounts'][account]
    if not record.get('error_outbox') and record.get('notification_pending'):
        migrate_account_notification(record, account)
        save_state(STATE, state)
    outbox = record.get('error_outbox', [])
    for notice in list(outbox):
        if notice.get('retry_at', 0) > time.time():
            continue
        body = notice['body']
        attachment = notice.get('attachment')
        if attachment:
            try:
                read_checkpoint_png(attachment, image_root(STATE))
            except ScreenshotEvidenceError:
                attachment = None
                body += '\n\nThe saved screenshot could not be attached.'
        try:
            notify(notice['subject'], body, recipient=TREE_REPORT_TO,
                   attachments=[attachment] if attachment else None, attachment_root=image_root(STATE))
        except Exception as error:
            notice['retry_at'] = time.time() + MAIL_RETRY_SECONDS
            print(f'Notification could not be delivered for {account} ({type(error).__name__}); '
                  'email will retry automatically.', flush=True)
        else:
            outbox.remove(notice)
            print(f"SMTP accepted the notification for {account} ({notice['subject']}).", flush=True)
        record['notification_pending'] = bool(outbox)
        if outbox:
            record['notification_retry_at'] = min(item['retry_at'] for item in outbox)
        else:
            record.pop('notification_retry_at', None)
        save_state(STATE, state)


def queue_account_notification(state, account, subject, body, page=None, preserve_animations=False):
    record = state['accounts'][account]
    if record.get('notification_pending') and not record.get('error_outbox'):
        migrate_account_notification(record, account)
    notice = {'subject': subject, 'body': body, 'retry_at': 0}
    record.setdefault('error_outbox', []).append(notice)
    record.update(notification_pending=True, notification_urgent=True, notification_retry_at=0)
    save_state(STATE, state)
    screenshot = save_failure_screenshot(page, account, preserve_animations=preserve_animations)
    if screenshot:
        notice['attachment'] = screenshot
        record['last_error_screenshot'] = screenshot
        save_state(STATE, state)
    deliver_account_notification(state, account)


def save_failure_screenshot(page, account, preserve_animations=False):
    if page is None:
        return None
    try:
        masks = page.locator(
            'input:not([type="radio"]):not([type="checkbox"]), textarea, [contenteditable], '
            '[role="textbox"], .cell'
        )
        for setting in ('EMAIL_SELECTOR', 'MFA_SELECTOR'):
            if os.environ.get(setting):
                masks = masks.or_(page.locator(os.environ[setting]))
        if preserve_animations:
            options = page.locator('label[for^="choice-"]').filter(visible=True)
            if options.count():
                options.first.scroll_into_view_if_needed(timeout=2000)
        data = page.screenshot(type='png', mask=[masks], caret='hide',
                               animations='allow' if preserve_animations else 'disabled', timeout=5000)
        evidence = save_checkpoint_png(STATE, account, data)
        return {**evidence, 'name': 'dragonkind-error.png'}
    except Exception:
        return None


def story_failure_details(state, account, blue_mode=False):
    record = state['accounts'][account]
    attempt = record.get('checklist_attempt')
    replay = state.get('checklist_replay')
    lines = []
    if blue_mode:
        blue = record.get('blue_attempt', {})
        dragon = bond_target_for_attempt(state, account, blue).title()
        lines.extend((f'Assigned route: {dragon} Dragon', f'Expected stage: {blue.get("stage", "story entry")}'))
        if blue.get('accepted'):
            last = blue['accepted'][-1]
            lines.append(f"Last accepted choice ({last['stage']}): {last['label']}")
    elif attempt and tuple(attempt.get('route', ())) in ROUTES:
        plan = tuple(attempt['route'])
        accepted = attempt.get('accepted', [])
        expected = stages(plan)
        index = accepted_progress_index(plan, accepted)
        stage = ('unverified saved progress' if index is None
                 else expected[index] if index < len(expected) else 'result/cooldown')
        lines.extend((f'Attempt route: {route_key(plan)}', f'Expected stage: {stage}'))
        if accepted:
            last = accepted[-1]
            lines.append(f"Last accepted choice ({last['stage']}): {last['label']}")
    elif replay:
        lines.extend((f'Assigned replay route: {route_key(replay_route(replay))}', 'Expected stage: story entry'))

    controls = record.get('story_diagnostic', {}).get('controls', [])
    rows = [row for row in controls if row['tag'] == 'LABEL' and row['text']]
    if not rows:
        rows = [row for row in controls if normalized(row['text']) in ('brave threshing', 'continue your story', 'continue')
                and row['painted']]
    if rows:
        lines.append('Options on the page:')
        for row in rows:
            suffix = '' if row['painted'] else ' (hidden / not yet revealed)'
            lines.append(f"- {row['text']}{suffix}")
    else:
        lines.append('Story options were unavailable in this snapshot.')
    return '\n'.join(lines), [row['text'] for row in rows]


def send_route_review(state, review, now):
    if review.get('notice_count') or review['next_email_at'] > now:
        return
    account = review['account']
    body = review_body(review)
    attachment = review.get('attachment')
    if attachment:
        try:
            read_checkpoint_png(attachment, image_root(STATE))
        except ScreenshotEvidenceError:
            attachment = None
            body += '\n\nThe saved screenshot could not be attached.'
    token = review['token']
    number = review.get('notice_count', 0) + 1
    try:
        notify(f'[Dragonkind review {token}]', body, recipient=TREE_REPORT_TO,
               attachments=[attachment] if attachment else None, attachment_root=image_root(STATE),
               message_id=review_message_id(token, number))
    except Exception as error:
        review['next_email_at'] = now + MAIL_RETRY_SECONDS
        print(f'Route review email failed for {account} ({type(error).__name__}); email will retry.', flush=True)
    else:
        review['retry_without_reply_at'] = time.time() + ROUTE_REVIEW_TIMEOUT_SECONDS
        review['notice_count'] = number
        print(f'SMTP accepted the route review email for {account}.', flush=True)
    save_state(STATE, state)


def saved_blue_menu_now_recognized(state, review, record):
    attempt = record.get('blue_attempt') or {}
    stage = review.get('stage')
    if (not stage or 'expected' not in review or not attempt.get('id') or not review.get('blue_round_id')
            or attempt.get('pending')
            or attempt.get('id') != review.get('attempt_id') or attempt.get('stage') != stage
            or attempt.get('round_id') != review.get('blue_round_id')
            or review.get('blue_round_id') != state.get('blue_round', {}).get('id')):
        return False
    review_target = review.get('target', 'blue')
    target = bond_target_for_attempt(state, review['account'], attempt)
    expected = f'Expected one {review_target.title()} route option at {stage.replace("_", " ")}, found 0)'
    retargeted = target != review_target and stage in ('meadow', 'blue_dragon_bonding')
    if not retargeted and not review['reason'].endswith(expected):
        return False
    return (recognized_blue_menu(stage, review['options'], target=target)
            or verified_blue_stage(attempt, review['options'], target=target) != stage)


def matches_saved_attempt_failure(state, review, record):
    attempt = record.get('blue_attempt') or {}
    incident = review.get('incident') or {}
    round_id = state.get('blue_round', {}).get('id')
    return bool(round_id and review.get('blue_round_id') == attempt.get('round_id') == round_id
                and 'stage' not in review and review.get('reason') == record.get('reason')
                and attempt.get('id') and incident.get('attempt_id') == attempt['id']
                and attempt.get('stage') and incident.get('stage') == attempt['stage']
                and not attempt.get('pending'))


def matches_orange_result_review(state, review, record):
    attempt = record.get('blue_attempt') or {}
    return bool(matches_saved_attempt_failure(state, review, record)
                and attempt['stage'] == 'orange_result' and attempt.get('accepted')
                and attempt['accepted'][-1]['stage'] == 'orange_dragon_approach')


def release_lost_session_review(state):
    """Keep the scheduled account retry, without holding the rotation for a lost page."""
    review = state['blue_review']
    account = review['account']
    record = state['accounts'][account]
    if (review.get('answer') is not None or state.get('global_pause') or protected_pause(record)
            or record.get('status') != 'retry_wait' or 'retry_at' not in record):
        return False
    interrupted = review.get('reason') == INTERRUPTED_RUN
    closed_in_story = (review.get('reason') == 'Failure while following the story route (TargetClosedError)'
                       and (record.get('story_diagnostic') or {}).get('available') is False)
    if (review.get('reason') == f'Failure while {POST_LOGIN_PHASE} (TargetClosedError)'
            and (record.get('login_diagnostic') or {}).get('available') is False
            and matches_saved_attempt_failure(state, review, record)
            and not review['incident'].get('options') and not review.get('options')):
        flag, page_name = 'post_login_session_retried', 'post-login'
    elif (interrupted or closed_in_story) and matches_orange_result_review(state, review, record):
        flag, page_name = 'orange_session_retried', 'Orange result'
    else:
        return False
    if record['blue_attempt'].get(flag):
        return False
    record['blue_attempt'][flag] = True
    state.pop('blue_review')
    save_state(STATE, state)
    deadline = datetime.fromtimestamp(account_deadline(record)).astimezone().isoformat()
    cause = 'interrupted run' if interrupted else 'TargetClosedError'
    print(f'Lost the {page_name} page for {account} ({cause}). '
          f'Fresh login scheduled for {deadline}. Other accounts can continue.', flush=True)
    return True


def saved_orange_timeout_can_retry(state, review, record):
    diagnostic = record.get('story_diagnostic') or {}
    if (review.get('reason') != 'Failure while following the story route (TimeoutError)'
            or not matches_orange_result_review(state, review, record)
            or record['blue_attempt'].get('orange_continue_rechecked') or record.get('death_screen_seen')
            or diagnostic.get('path') != '/play'):
        return False
    rows = diagnostic.get('controls', ())
    return (not any(row['tag'] == 'LABEL' for row in rows)
            and [row['tag'] for row in rows if row['painted'] and normalized(row['text']) == 'continue'] == ['A'])


def saved_blue_entry_can_retry(state, review, record):
    # The old narrative guard mistook the hidden entry menu for active choices.
    known_failure = ('Failure while following the story route '
                     '(StoryPositionError; The documented narrative page changed before Continue)')
    round_id = state.get('blue_round', {}).get('id')
    attempt = record.get('blue_attempt') or {}
    diagnostic = record.get('story_diagnostic') or {}
    if (review.get('reason') != known_failure or record.get('reason') != known_failure or 'stage' in review
            or not round_id or review.get('blue_round_id') != round_id or attempt.get('round_id') != round_id
            or not attempt.get('id') or attempt.get('stage') != BLUE_START or attempt.get('accepted')
            or attempt.get('pending') or attempt.get('entry_narrative_rechecked') or diagnostic.get('path') != '/play'):
        return False
    rows = diagnostic.get('controls', ())
    choices = [row for row in rows if row['tag'] == 'LABEL']
    continue_count = sum(row['painted'] and normalized(row['text']) == 'continue' for row in rows
                         if row['tag'] in ('BUTTON', 'A'))
    return (continue_count == 1 and all(not choice['painted'] for choice in choices)
            and recognized_blue_menu(BLUE_START, [choice['text'] for choice in choices]))


def poll_route_review(state, review, now):
    if review.get('answer') is not None:
        return
    account = review['account']
    record = state['accounts'][account]
    if record.get('status') == 'paused' or protected_pause(record) or state.get('global_pause'):
        return
    notice_count = review.get('notice_count', 0)
    if 'retry_without_reply_at' not in review:
        # An older delivered review's next reminder was scheduled an hour after sending it.
        previous_reminder = review.get('next_email_at') if notice_count else None
        review['retry_without_reply_at'] = previous_reminder or now + ROUTE_REVIEW_TIMEOUT_SECONDS
        save_state(STATE, state)

    answer = None
    cursor = None
    if notice_count:
        try:
            arguments = (review['token'], TREE_REPORT_TO, len(review['options']), notice_count)
            if 'blue_round_id' in review:
                reply = read_review_reply(*arguments, after=review.get('reply_cursor'), with_cursor=True)
                if reply is not None:
                    answer, cursor = reply
            else:
                answer = read_review_reply(*arguments)
        except ReviewMailboxChanged:
            renew_review_mail(review)
            save_state(STATE, state)
            send_route_review(state, review, now)
            return
        except Exception as error:
            print(f'Unable to check for a route review reply ({type(error).__name__}).', flush=True)
    if answer == 'retry' or answer in review['allowed']:
        if cursor is not None:
            review['reply_cursor'] = cursor
        message = f'Accepted the route review reply for {account}.'
    elif saved_orange_timeout_can_retry(state, review, record):
        record['blue_attempt']['orange_continue_rechecked'] = True
        answer = 'retry'
        message = f'Rechecking the Orange result for {account} after a Continue link timeout.'
    elif saved_blue_entry_can_retry(state, review, record):
        record['blue_attempt']['entry_narrative_rechecked'] = True
        answer = 'retry'
        message = f'Rechecking the documented entry page for {account} with the updated Continue handling.'
    elif not review.get('guide_recheck_attempted') and saved_blue_menu_now_recognized(state, review, record):
        review['guide_recheck_attempted'] = True
        answer = 'retry'
        message = f'The guide now recognizes the saved menu for {account}. Rechecking the live story.'
    elif now >= review['retry_without_reply_at']:
        answer = 'timeout_retry'
        message = f'Route review timed out for {account}. Retrying without a reply when eligible.'
    else:
        if not notice_count:
            send_route_review(state, review, now)
        return
    review['answer'] = answer
    record['retry_at'] = max(now, record.get('next_run', 0))
    save_state(STATE, state)
    print(message, flush=True)


def handle_account_failure(state, account, reason, page=None, details=None, configured_accounts=None, choices=(),
                           choice_review=None, blue_mode=False):
    record = state['accounts'].setdefault(account, {})
    if protected_pause(record):
        alert(state, account, record.get('reason') or 'Tree checkpoint requires review', page,
              global_pause=False, details=details or tree_report_details(
                  account, record.get('tree_checkpoint_checks', []), 'PROTECTED PAUSE'))
        return
    if blue_mode and account in state['blue_round']['results']:
        outcome = state['blue_round']['results'][account]['outcome']
        record.update(status=BOND_STATUSES.get(outcome, 'cooldown'), step=0)
        queue_account_notification(state, account, f'Dragonkind error after recording a bonding run - {account}',
                                   f'Account: {account}\nError: {reason}\nThe verified result is saved.', page)
        return
    key = review_key(blue_mode)
    existing = state.get(key)
    if existing and existing.get('answer') is None:
        return
    now = time.time()
    schedule_retry(record, reason, now)
    refresh_global_pause(state, configured_accounts if configured_accounts is not None else list(state['accounts']))
    if review_scope(state, blue_mode):
        review = new_review(state, account, reason, details, choice_review, now + ROUTE_REVIEW_TIMEOUT_SECONDS,
                            blue_mode=blue_mode, observed_options=choices,
                            target=bond_target_for_attempt(state, account, record.get('blue_attempt')) if blue_mode else None)
        if blue_mode and same_blue_review(existing, review):
            existing.pop('answer', None)
            existing['retry_without_reply_at'] = review['retry_without_reply_at']
            save_state(STATE, state)
            print(f'The same story review remains open for {account}.', flush=True)
            send_route_review(state, existing, now)
            return
        state[key] = review
        if blue_mode and release_lost_session_review(state):
            return
        attachment = save_failure_screenshot(page, account, preserve_animations=True)
        if attachment:
            review['attachment'] = attachment
            record['last_error_screenshot'] = attachment
        save_state(STATE, state)
        print(f'Holding the current checklist row after a failure for {account}.', flush=True)
        send_route_review(state, review, time.time())
        return
    retry_time = datetime.fromtimestamp(record['retry_at']).astimezone().isoformat()
    body = (f'Account: {account}\nError: {reason}\n'
            f'Automatic retry: {retry_time}\nFailure count: {record["retry_attempts"]}\n'
            'The browser is closed between attempts. Other eligible accounts continue.\n'
            'Saved site cooldowns are preserved; shadow and unusual-option pauses are protected.'
            + ('\n\n' + details if details else ''))
    print(f'Automatic retry scheduled for {account} at {retry_time}.', flush=True)
    menu = sorted(normalized(label) for label in choices)
    if (record.get('last_error_notified_reason') != reason
            or record.get('last_error_notified_choices', []) != menu):
        record['last_error_notified_reason'] = reason
        record['last_error_notified_choices'] = menu
        queue_account_notification(state, account, f'Dragonkind error; retry scheduled - {account}', body, page)
    else:
        save_state(STATE, state)


def alert(state, account, reason, page=None, global_pause=True, details=None,
          preserve_animations=False):
    record = state['accounts'].setdefault(account, {})
    duplicate = record.get('status') == 'paused' and record.get('reason') == reason
    if duplicate:
        return
    if record.get('notification_pending') and not record.get('error_outbox'):
        migrate_account_notification(record, account)
    record.update(status='paused', reason=reason, notification_details=details or '',
                  pause_scope='global' if global_pause else 'account')
    if protected_pause(record) and (state.get('checklist_replay') or state.get('blue_round')):
        record['protected_reminder_at'] = time.time() + REMINDER_SECONDS
    state['global_pause'] = state['global_pause'] or global_pause
    print(f'Paused {account}: {reason}. Scope: {record["pause_scope"]}.', flush=True)
    body = (f'Account: {account}\nReason: {reason}\nStep: {record.get("step", 0)}'
            + ('\n\n' + details if details else ''))
    queue_account_notification(state, account, 'Dragonkind automation paused', body, page, preserve_animations)


def remind_protected_pauses(state, accounts, now):
    waiting = False
    for account in accounts:
        record = state['accounts'].get(account, {})
        if record.get('status') != 'paused' or not protected_pause(record):
            continue
        waiting = True
        if record.get('notification_pending') or record.get('protected_reminder_at', 0) > now:
            continue
        record['protected_reminder_at'] = now + REMINDER_SECONDS
        body = (f"Account: {account}\nReason: {record.get('reason', 'Protected pause')}\n"
                'The account is still paused at a protected choice.\n\n' + record.get('notification_details', ''))
        queue_account_notification(state, account, 'Dragonkind protected choice is still paused', body)
    return waiting


def wait_for_reply_with_browser(page, route, state, account):
    """Stop in place while a live review is pending. The scheduler owns a lost session."""
    from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout

    review = state.get(review_key(route.get('blue_mode')))
    if not review or review['account'] != account or page.is_closed():
        return False
    navigated = False

    def record_navigation(frame):
        nonlocal navigated
        if frame == page.main_frame:
            navigated = True

    page.on('framenavigated', record_navigation)
    print(f'Waiting for an email reply with the browser session open for {account}.', flush=True)
    try:
        while not page.is_closed():
            now = time.time()
            if (review.get('stage') == 'post_tree' or 'expected' in review) and not navigated:
                group = tree_choice_group(page, story_control_snapshot(page))
                try:
                    if 'expected' in review:
                        blue_menu_snapshot(page, group, review['stage'], target=review.get('target', 'blue'))
                    else:
                        snapshot = checkpoint_snapshot(page, group)
                        options = snapshot['options']
                        if len(options) > 2 or shadow(option['text'] for option in options):
                            history = StoryOptionHistory(STATE.with_name('story-options.json'))
                            check_tree_checkpoint(page, state, account, 'initial', initial_snapshot=snapshot,
                                                  record_options=lambda labels: history.record(
                                                      'post_tree', route_key(review['route']), labels))
                finally:
                    if group is not None:
                        group.dispose()
            poll_route_review(state, review, now)
            if page.is_closed():
                break
            if review.get('answer') is not None:
                if not navigated:
                    return True
                break
            retry_pending_notifications(state, route['accounts'])
            remind_protected_pauses(state, route['accounts'], now)
            try:
                page.wait_for_event('close', timeout=REVIEW_POLL_SECONDS * 1000)
            except BrowserTimeout:
                continue
    except BrowserError:
        pass  # A closed or crashed browser cannot be resumed in place.
    finally:
        page.remove_listener('framenavigated', record_navigation)
    print(f'The live review page became unavailable for {account}; the saved review is still in effect.', flush=True)
    return False


def report_play_failure(page, route, state, account, error, phase, story_started):
    record = state['accounts'][account]
    try:
        key, inspect = ('story_diagnostic', story_page_status) if story_started else ('login_diagnostic', login_page_status)
        record[key] = inspect(page)
        print(f'{key}: ' + json.dumps(record[key]), flush=True)
    except Exception:
        pass
    # Uncontrolled exception text can include sensitive DOM/input values.
    detail = f'{type(error).__name__}; {error}' if isinstance(error, (LoginRequestRejected, StoryPositionError)) else type(error).__name__
    reason = f'Failure while {phase} ({detail})'
    checks = record.get('tree_checkpoint_checks', [])
    blue_mode = route.get('blue_mode', False)
    details, choices = story_failure_details(
        state, account, blue_mode=blue_mode and not route.get('checklist_handoff')) if story_started else ('', [])
    if checks:
        details += '\n\n' + tree_report_details(account, checks, f'FAILED: {reason}')
    handle_account_failure(state, account, reason, page, details=details or None,
                           configured_accounts=route['accounts'], choices=choices,
                           choice_review=error if isinstance(error, ChoiceReviewRequired) else None,
                           blue_mode=blue_mode)


def play(browser, route, state, account, restart_browser=None):
    blue_mode = route.get('blue_mode', False)
    key = review_key(blue_mode)
    if blue_mode and account not in route['accounts']:
        raise RuntimeError('Account is outside the configured Blue Dragon group')
    record = state['accounts'].setdefault(account, {})
    context = browser.new_context()
    page = context.new_page()
    configure_page(page)
    story_started = False
    phase = 'loading the page'
    def login_progress(stage):
        nonlocal phase
        phase = stage
    def restart_login_page():
        nonlocal context, page
        context.close()
        fresh_browser = restart_browser()
        context = fresh_browser.new_context()
        page = context.new_page()
        configure_page(page)
        page.goto('https://dragonkind.com', wait_until='domcontentloaded')
        prepare_login(page)
        return page
    try:
        record.update(status='active', step=0)
        record.pop('tree_checkpoint_checks', None)
        record.pop('tree_checkpoint_observation', None)
        record.pop('tree_checkpoint_screenshot', None)
        record.pop('tree_checkpoint_screenshot_error', None)
        record.pop('login_diagnostic', None)
        record.pop('story_diagnostic', None)
        save_state(STATE, state)
        print(f'Loading Dragonkind; waiting up to {page_timeout_ms() // 1000}s for login controls.', flush=True)
        page.goto('https://dragonkind.com', wait_until='domcontentloaded')
        phase = 'waiting for login controls'
        prepare_login(page)
        print('Login controls are ready.', flush=True)
        # Establish the UID boundary before requesting a new code. Old messages are ignored.
        phase = 'connecting to Gmail inbox'
        with inbox() as client:
            phase = 'submitting the login email'
            boundary = request_login_email(page, account, before_request=lambda: highwater(client),
                                           restart_page=restart_login_page if restart_browser else None)
            phase = 'waiting for the code-entry field'
            print('Send-code button clicked; waiting for the code-entry field.', flush=True)
            login_locator(page, 'MFA_SELECTOR').wait_for(state='visible')
            print(f'Forward the new verification email for {account} to the configured inbox.', flush=True)
            phase = 'waiting for the verification email'
            code = wait_code(client, boundary, account)
        phase = 'completing login'
        login_status = complete_mfa(page, code, allow_existing_session=True, progress=login_progress)
        print(f'Login confirmed ({login_status}) for {account}.', flush=True)
        phase = POST_LOGIN_PHASE
        if not account_ready_for_story(page, route, state, account, login_status):
            return
        previous_cooldown = record.pop('cooldown_confirmation', None)
        if previous_cooldown:
            record['last_cooldown_confirmation'] = previous_cooldown
        record['death_screen_seen'] = False
        story_started = True
        phase = 'following the story route'
        follow_story = follow_blue_route if blue_mode else follow_checklist
        if (not blue_mode and record.get('blue_attempt')
                and page.get_by_role('link', name='Continue your story', exact=True).filter(visible=True).count()):
            raise StoryPositionError('A saved Blue Dragon story is open. Resume it in Blue mode')
        if (blue_mode and not record.get('blue_attempt')
                and page.get_by_role('link', name='Continue your story', exact=True).filter(visible=True).count() == 1):
            earlier = record.get('checklist_attempt')
            if earlier is None and state.get('checklist_replay'):
                earlier = resume_archived_story(record, state['checklist_replay'], account)
                if earlier:
                    save_state(STATE, state)
            if valid_earlier_story(earlier):
                route = {**route, 'checklist_handoff': True}
                follow_story = follow_checklist
                print(f'Finishing the saved checklist story for {account} before starting Blue.', flush=True)
        rechecking_open_menu = False
        while True:
            try:
                follow_story(page, route, state, account, rechecking_open_menu=rechecking_open_menu)
                return
            except ChoiceReviewRequired as error:
                report_play_failure(page, route, state, account, error, phase, story_started)
                if not wait_for_reply_with_browser(page, route, state, account) or account_deadline(record) > time.time():
                    return
                record['status'] = 'active'
                save_state(STATE, state)
                review_answer = state[key]['answer']
                after = 'the review timeout' if review_answer == 'timeout_retry' else 'the email reply'
                print(f'Rechecking the open story after {after} for {account}.', flush=True)
                rechecking_open_menu = True
    except TreeCheckpointReview as error:
        if state.get(key, {}).get('account') == account:
            state.pop(key)
        checks = record.get('tree_checkpoint_checks', [])
        if isinstance(error, BlueShadowReview):
            StoryOptionHistory(STATE.with_name('story-options.json')).record(error.stage, error.target, error.options)
            lines = [f'The {error.target.title()} route paused before advancing this scene.',
                     f'Stage: {error.stage}', 'Options:']
            lines.extend(f"- {option['text']}" for option in error.options)
            details = '\n'.join(lines)
        else:
            details = tree_report_details(account, checks, f'PAUSED: {error}')
        alert(state, account, str(error), page, global_pause=False,
              details=details, preserve_animations=True)
    except Exception as error:
        report_play_failure(page, route, state, account, error, phase, story_started)
        wait_for_reply_with_browser(page, route, state, account)
    finally:
        context.close()


def run_account(playwright, route, state, account, headless=True):
    browser = None
    def launch_fresh_browser():
        nonlocal browser
        if browser is not None:
            browser.close()
            browser = None
            print('Previous browser fully closed.', flush=True)
        browser = playwright.chromium.launch(headless=headless, args=['--disable-dev-shm-usage'])
        return browser
    try:
        play(launch_fresh_browser(), route, state, account, restart_browser=launch_fresh_browser)
        record = state.get('accounts', {}).get(account, {})
        if record.get('status') in ('cooldown', 'blue_bonded', 'brown_bonded'):
            clear_retry_after_success(record)
            key = review_key(route.get('blue_mode'))
            if state.get(key, {}).get('account') == account:
                state.pop(key)
            save_state(STATE, state)
    finally:
        if browser is not None:
            browser.close()
            print(f'Browser fully closed for {account}.', flush=True)


def run(headless=True, retry_rejected=False, resume_stories=False):
    with state_lock(STATE):
        return run_scheduler(headless, retry_rejected, resume_stories)


def unverified_accounts(state, accounts):
    replay = state.get('checklist_replay')
    if replay is None or replay['row'] >= len(ROUTES):
        return accounts
    plan = replay_route(replay)
    return [account for account in accounts
            if verified_row_credit(state['accounts'].get(account, {}), plan, replay['id']) is None]


def run_scheduler(headless=True, retry_rejected=False, resume_stories=False):
    from playwright.sync_api import sync_playwright
    route = configuration()
    state = load_state(STATE)
    active_accounts = route['accounts']
    blue_mode = route.get('blue_mode', False)
    key = review_key(blue_mode)
    if blue_mode and begin_blue_round(state, active_accounts, manual_blue_bonds=route.get('manual_blue_bonds', [])):
        save_state(STATE, state)
        print('Starting the Blue Dragon route for the configured group.', flush=True)
        if state.get('manual_blue_bonds'):
            print(f"Owner-confirmed Blue bonds: {len(state['manual_blue_bonds'])}. Those accounts are retired.", flush=True)
    release_accounts = route.get('shadow_release_accounts')
    if blue_mode and release_accounts and release_saved_checklist_shadows(state, release_accounts):
        save_state(STATE, state)
        released = state['released_checklist_shadows']['accounts']
        if released:
            print('Cleared saved checklist Shadow pauses for: ' + ', '.join(released), flush=True)
    if not blue_mode and begin_replay(state, active_accounts):
        save_state(STATE, state)
        print('Starting a nine-account verification replay at row 1. Prior progress is archived.', flush=True)
    if not blue_mode:
        discard_routine_reports(state)
    prune_checkpoint_images(state, image_root(STATE))
    refresh_global_pause(state, active_accounts)
    if retry_rejected:
        retried = retry_login_rejections(state, active_accounts)
        print('Retrying only previous pre-MFA HTTP 422 failures: ' + (', '.join(retried) or 'none'), flush=True)
    if resume_stories:
        resumed = resume_story_failures(state, active_accounts)
        print('Rechecking saved story failures against the visible site: ' + (', '.join(resumed) or 'none'), flush=True)
    for account in blue_pending_accounts(state) if blue_mode else active_accounts:
        record = state['accounts'].get(account, {})
        if record.get('status') in ('active', 'logging_out'):
            if state.get(key, {}).get('account') == account:
                record['status'] = 'retry_wait'
            else:
                handle_account_failure(state, account, INTERRUPTED_RUN,
                                       configured_accounts=active_accounts, blue_mode=blue_mode)
        elif record.get('status') == 'paused' and retryable_failure(record):
            handle_account_failure(state, account, record['reason'], configured_accounts=active_accounts, blue_mode=blue_mode)
    refresh_global_pause(state, active_accounts)
    save_state(STATE, state)
    print('Configured accounts: ' + ', '.join(active_accounts), flush=True)
    print('Browser mode: ' + ('headless (no visible windows).' if headless else 'visible Chromium.'), flush=True)
    last_schedule = None
    while True:
        retry_pending_notifications(state, active_accounts)
        now = time.time()
        scope = review_scope(state, blue_mode)
        protected_wait = bool(scope and remind_protected_pauses(state, active_accounts, now))
        review = state.get(key)
        if review and (not scope or any(review.get(name) != value for name, value in scope.items())
                       or review['account'] not in active_accounts
                       or (blue_mode and review['account'] not in blue_pending_accounts(state))):
            state.pop(key)
            save_state(STATE, state)
            review = None
        if blue_mode and review and release_lost_session_review(state):
            review = None
        if review:
            poll_route_review(state, review, now)
            if review.get('answer') is None:
                time.sleep(REVIEW_POLL_SECONDS)
                continue
            pending_accounts = [review['account']]
        elif blue_mode:
            finish_blue_round(state, STATE, notify, TREE_REPORT_TO, MAIL_RETRY_SECONDS, now)
            pending_accounts = blue_pending_accounts(state)
            if not state['blue_round']['accounts']:
                print('All configured accounts have a verified bond and have been reported.', flush=True)
                return
        else:
            finish_verified_row(state, STATE, notify, TREE_REPORT_TO, MAIL_RETRY_SECONDS, now)
            pending_accounts = unverified_accounts(state, active_accounts)
        if scope and not pending_accounts:
            # The next batch waits for successful delivery of the current report.
            progress = state['blue_round' if blue_mode else 'checklist_replay']
            retry_at = progress.get('report_retry_at', 0)
            time.sleep(min(60, max(1, retry_at - time.time())) if retry_at else 60)
            continue
        if state['global_pause']:
            if not (protected_wait or review or notifications_pending(state, active_accounts)):
                print('Global pause is active. Review the emailed update or saved state.')
                return
            print('Global pause is active; waiting to retry pending emails with browsers closed.', flush=True)
            time.sleep(60)
            continue
        runnable = any(state['accounts'].get(account, {}).get('status') != 'paused'
                       and account_deadline(state['accounts'].get(account, {})) <= time.time()
                       for account in pending_accounts)
        if runnable:
            # No browser or Playwright driver is kept alive during the cooldown wait.
            with sync_playwright() as playwright:
                for account in pending_accounts:
                    record = state['accounts'].get(account, {})
                    if record.get('status') == 'paused' or account_deadline(record) > time.time():
                        continue
                    try:
                        run_account(playwright, route, state, account, headless=headless)
                    except Exception as error:
                        handle_account_failure(state, account,
                            f'Failure while starting or closing the browser ({type(error).__name__})',
                            configured_accounts=active_accounts, blue_mode=blue_mode)
                    save_state(STATE, state)
                    if state['global_pause']:
                        print('Global pause is active; the remaining accounts have not been started. Review data/state.json.', flush=True)
                        break
                    if state.get(key):
                        break
        if state['global_pause']:
            continue
        if state.get(key) is not review:
            continue  # Start the hold or resume normal scheduling with fresh state.
        if not review:
            pending_accounts = blue_pending_accounts(state) if blue_mode else unverified_accounts(state, active_accounts)
        if scope and not pending_accounts:
            continue  # Verify and email this row before scheduling the next one.
        scheduled = next_attempt(state, pending_accounts, time.time())
        if scheduled is None:
            if protected_wait or review or notifications_pending(state, active_accounts):
                print('All remaining accounts are paused; checking for review replies and pending emails.', flush=True)
                time.sleep(60)
                continue
            print('All remaining accounts are paused; review saved state.', flush=True)
            return
        account, deadline = scheduled
        if scheduled != last_schedule:
            local_time = datetime.fromtimestamp(deadline).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')
            print(f'Next attempt: {account} at {local_time}. Waiting with browsers closed.', flush=True)
            last_schedule = scheduled
        time.sleep(min(60, max(1, deadline - time.time())))


def inspect_login_submission(page, account):
    captured = []
    def intercept(route):
        request = route.request
        if request.method not in ('GET', 'HEAD'):
            if request.method == 'POST' and urlsplit(request.url).path == '/enter':
                captured.append(login_request_summary(request.post_data, request.all_headers(), account))
            route.abort()  # Block all mutations, including the login-code request.
        else:
            route.fallback()
    page.context.route('**/*', intercept)
    try:
        page.goto('https://dragonkind.com', wait_until='domcontentloaded')
        prepare_login(page)
        fill_login_email(page, account)
        try:
            submit_login_code_request(page)
        except Exception:
            if not captured:
                raise
        if len(captured) != 1:
            raise RuntimeError('Expected exactly one intercepted login request')
        return captured[0]
    finally:
        page.context.unroute('**/*', intercept)


def diagnose_login(account):
    from playwright.sync_api import sync_playwright
    print('Dry run: login submission is intercepted; no verification email will be requested.', flush=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=['--disable-dev-shm-usage'])
        context = browser.new_context(service_workers='block')
        try:
            page = context.new_page()
            configure_page(page)
            summary = inspect_login_submission(page, account)
            print(json.dumps(summary, indent=2), flush=True)
        finally:
            context.close()
            browser.close()


def replay_login_page(page, account):
    page.goto('https://dragonkind.com/', wait_until='domcontentloaded')
    prepare_login(page)
    fill_login_email(page, account)
    submit_login_code_request(page)
    login_locator(page, 'MFA_SELECTOR').wait_for(state='visible')


def mail_login_page(page, account):
    page.goto('https://dragonkind.com/', wait_until='domcontentloaded')
    prepare_login(page)
    with inbox() as client:
        boundary = highwater(client)
        fill_login_email(page, account)
        submit_login_code_request(page)
        login_locator(page, 'MFA_SELECTOR').wait_for(state='visible')
        print('Waiting for the new forwarded verification email; leave the browser untouched.', flush=True)
        code = wait_code(client, boundary, account)
    return complete_mfa(page, code, allow_existing_session=True)


def replay_login(account, automatic=False, headless=False):
    with state_lock(STATE):
        return replay_login_locked(account, automatic, headless)


def replay_login_locked(account, automatic=False, headless=False):
    from playwright.sync_api import sync_playwright, Error as BrowserError
    if automatic:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=Path(".env"), override=False)
        missing = [name for name in ("MAIL_USER", "MAIL_PASSWORD", "MFA_ORIGINAL_SENDER") if not os.environ.get(name)]
        if missing:
            raise RuntimeError("Missing mail settings: " + ", ".join(missing))
    # Automatic mode can verify native headless login without making story choices.
    os.environ['LOGIN_FLOW'] = 'recorded'
    os.environ['LOGIN_EMAIL_CASE'] = 'original'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        context = None
        page = None
        try:
            context = browser.new_context()
            page = context.new_page()
            configure_page(page)
            if automatic:
                status = mail_login_page(page, account)
            else:
                replay_login_page(page, account)
                print('Enter the verification code directly in the browser. Do not click story links.', flush=True)
                status = confirm_login(page, allow_existing_session=True)
            print(f'Login confirmed ({status}). No story choices were clicked.', flush=True)
            return True
        except BrowserError as error:
            if (page is not None and page.is_closed()) or not browser.is_connected():
                print('Browser closed before login confirmation; test cancelled. Email delivery may still have succeeded.', flush=True)
                return False
            print(f'Login test stopped ({type(error).__name__}); no game choices were made.', flush=True)
            print('Login page diagnostic: ' + json.dumps(login_page_status(page)), flush=True)
            return False
        except LoginRequestRejected as error:
            print(f'Login test rejected: {error}. No game choices were made.', flush=True)
            return False
        except Exception as error:
            # Avoid third-party exception text that might contain entered codes.
            print(f'Login test stopped ({type(error).__name__}); no game choices were made.', flush=True)
            return False
        finally:
            if context is not None:
                context.close()
            browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['run', 'check', 'reset', 'diagnose-login', 'replay-login', 'desktop-login', 'run-desktop'])
    parser.add_argument('--account')
    parser.add_argument('--confirm-site-reset', action='store_true')
    parser.add_argument('--retry-login-errors', action='store_true', help='Retry only saved pre-MFA HTTP 422 rejections; retain cooldowns and other pauses.')
    parser.add_argument('--resume-stories', action='store_true', help='Recheck saved story-stage failures using the recorded entry and visible choices; retain shadow pauses and cooldowns.')
    parser.add_argument('--headless', action='store_true', help='Use Chromium without visible windows for run-desktop or desktop-login.')
    args = parser.parse_args()
    if args.command == 'check':
        configuration()
        print('Required settings present. Live selectors, email access and site flow remain unverified.')
    elif args.command == 'run-desktop':
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=Path('.env'), override=False)
        os.environ['LOGIN_FLOW'] = 'recorded'
        os.environ['LOGIN_EMAIL_CASE'] = 'original'
        run(headless=args.headless, retry_rejected=args.retry_login_errors, resume_stories=args.resume_stories)
    elif args.command in ('replay-login', 'desktop-login'):
        if not args.account:
            parser.error(f'{args.command} requires --account')
        if args.headless and args.command == 'replay-login':
            parser.error('Use desktop-login for automatic MFA in headless mode')
        if replay_login(args.account, automatic=args.command == 'desktop-login', headless=args.headless) is False:
            raise SystemExit(2)
    elif args.command == 'diagnose-login':
        if not args.account:
            parser.error('diagnose-login requires --account')
        diagnose_login(args.account)
    elif args.command == 'reset':
        route = json.loads(Path('route.json').read_text())
        if args.account not in route['accounts'] or not args.confirm_site_reset:
            parser.error('reset requires a configured --account and --confirm-site-reset')
        with state_lock(STATE):
            state = load_state(STATE)
            refresh_global_pause(state, route['accounts'])
            old = state['accounts'].get(args.account, {})
            updated = {'next_run': old.get('next_run', 0)}
            for key in ('checklist_completed', 'handoff_checked_for_replay', 'error_outbox', 'last_error_screenshot',
                        'notification_pending', 'notification_retry_at', 'notification_urgent',
                        'notification_body', 'notification_subject', 'notification_details'):
                if key in old:
                    updated[key] = old[key]
            state['accounts'][args.account] = updated
            for key in ('route_review', 'blue_review'):
                if state.get(key, {}).get('account') == args.account:
                    state.pop(key)
            refresh_global_pause(state, route['accounts'])
            save_state(STATE, state)
    else:
        run(retry_rejected=args.retry_login_errors, resume_stories=args.resume_stories)


def entrypoint():
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped. Saved cooldowns and pauses are retained.', flush=True)
    except AlreadyRunningError as error:
        print(str(error), file=sys.stderr, flush=True)
        raise SystemExit(2)


if __name__ == '__main__':
    entrypoint()
