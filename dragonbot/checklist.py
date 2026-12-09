"""Ordered Threshing routes and per-account evidence."""
import re
from itertools import product
from uuid import uuid4

from .core import StoryPositionError, normalized, shadow


COMPANIES = ('alone', 'one', 'two', 'one-leave', 'two-leave')
ROUTES = tuple(product(COMPANIES, ('east', 'west'), ('smaller', 'bigger')))
ENTRY = ('Brave Threshing', 'Continue your story')

# Reference choices from the Mac recordings, the Threshing diagram and the
# public walkthrough. Paraphrases are compared by action below.
CHOICES = {
    'company': {
        'alone': ('Enter the valley alone', 'Alone'),
        'one': ('Enter with one of your squadmates', 'One Squadmate', 'Enter the valley with one of your squadmates'),
        'two': ('Enter with two of your squadmates', 'Two Squadmates', 'Enter the valley with two of your squadmates'),
    },
    'departure': {
        'one-leave': ('Leave your squadmate and continue alone', 'Leave your squadmate', 'Leave one squadmate'),
        'two-leave': ('Leave your squadmates and continue alone', 'Leave your squadmates', 'Leave your squadmate'),
    },
    'direction': {
        'east': ('Head east toward the roar', 'East towards the roar'),
        'west': ('Head west toward the scent', 'West towards the scent'),
        'one-east': ('Head east with your squadmate', 'Talk them into going east'),
        'one-west': ('Head west with your squadmate', 'Go west together'),
        'two-east': ('Head east with your squadmates', 'Talk them into going east'),
        'two-west': ('Head west with your squadmates', 'Go west together'),
    },
    # First-sighting responses follow the PDF's encounter pool. Match the
    # choices shown on the scene, since a route can draw different dragons.
    'sighting': (
        ('Lower your eyes and turn to face it',),
        ('Lower your eyes in respect', 'Lower eyes in respect'),
        # Orange A/B/C: the live Orange A label spells out "in respect."
        ('Lower your eyes in respect and retreat', 'Lower your eyes and retreat', 'Lower eyes and retreat'),
        ('Lower your eyes and hold your ground', 'Lower eyes & hold ground'),
        ('Lower your eyes and hold your position', 'Lower eyes & hold position'),
        ('Jump behind the boulder',),
        ('Help your squadmate', 'Help your squadmate up'),
        ('Lower eyes and face it',),
        ('Lower eyes and hold still', 'Lower your eyes and hold still'),
        ('Retreat and lower your eyes',),
        ('Back away with eyes down',),
        ('Lower your eyes',),
    ),
    'after_sighting': ('Head deeper into the forest',),
    'scream': ('Investigate the scream',),
    'help': ('Help your squadmate', 'Help them'),
    'assess': ("Pause to assess the situation even though it may risk your squadmate's life",
               'Assess the situation'),
    'cadet': {
        'smaller': ('Engage the smaller cadet', 'Engage Smaller Cadet'),
        # The diagram calls this post-assessment choice "Ignore Dagger".
        'bigger': ('Ignore the dagger', 'Engage the bigger cadet',
                   'Daggers or not, your squadmate is in danger, so you charge the bigger cadet'),
    },
    'bullies': (
        ("Allow your squadmate to exact their own revenge", "Squadmate's revenge"),
        ('The dragons will sort it',),
        ('Kill the bullies yourself',),
    ),
    'fork': (
        ('Walk farther into the forest', 'Deeper into the forest'),
        ('East',),
        ('West',),
    ),
    'tree': ('Find the tallest tree and climb for a better view', 'Climb the tallest tree'),
    'post_tree': (
        ('Climb down slowly to pursue the green', 'Climb down slowly to pursue the sound', 'Descend tree slowly'),
        ("Descend quickly in preparation for whatever's coming your way", 'Descend tree quickly'),
    ),
    'tree_encounter': (
        ('Lower your eyes but keep your body neutral, letting them decide', 'Stay neutral'),
        ('Jump now, and you can land on its back', 'Jump now and you can land on its back',
         'Jump on its back'),
    ),
}


# Fold simple phrasing first, then recognize complete directives. A match can
# allow narration and synonyms while keeping the action, target and route distinct.
WORDING = tuple((re.compile(pattern), replacement) for pattern, replacement in (
    (r"\b(?:a single|a lone)\b", 'one'),
    (r"\bsquad[- ]mate(s?)\b", r'squadmate\1'),
    (r"\bboth squadmates\b", 'two squadmates'),
    (r"\btowards\b", 'toward'),
    (r"\b(?:larger|bigger) (?:cadet|bully|opponent)\b", 'bigger cadet'),
    (r"\b(?:smaller|little) (?:cadet|bully|opponent)\b", 'smaller cadet'),
    (r"\b(?:take on|engage)\b", 'engage'),
    (r"\b(?:check on|investigate)\b", 'investigate'),
))
FILLER_WORDS = {'a', 'an', 'the', 'your'}
ACTION_WORDING = tuple((re.compile(pattern), action) for pattern, action in (
    (r"(?:enter|go into|head into|start(?: in)?)(?: valley| threshing)? (?:alone|on own)", 'enter valley alone'),
    (r"(?:enter|go into|head into|start(?: in)?)(?: valley| threshing)? with (one|two) (?:of )?squadmates?",
     r'enter with \1 squadmate'),
    (r"leave (?:two )?squadmates", 'leave squadmates'),
    (r"(?:leave|part ways with) (one )?squadmate(?: behind)? and (?:go|continue|press on) alone",
     r'leave \1squadmate'),
    (r"(?:leave|part ways with) (?:two )?squadmates(?: behind)? and (?:go|continue|press on) alone",
     'leave squadmates'),

    (r"(?:(?:head|go|walk|travel|set out) )?(east|west) (?:with|alongside) (?:one )?squadmate",
     r'\1 with squadmate'),
    (r"follow (?:one )?squadmate (east|west)", r'\1 with squadmate'),
    # Both companion counts can have the same menu wording. The accepted
    # company choice carries the count when the direction label says "them".
    (r"(?:convince|persuade) them to (?:head|go|walk|travel) (east|west)(?: instead)?", r'\1 together'),
    (r"talk them into (?:heading|going|walking|traveling) (east|west)(?: instead)?", r'\1 together'),
    (r"(?:convince|persuade) (squadmates?) to (?:head|go|walk|travel) (east|west)(?: instead)?",
     r'\2 with \1'),
    (r"talk (squadmates?) into (?:heading|going|walking|traveling) (east|west)(?: instead)?", r'\2 with \1'),
    (r"(?:(?:head|go|walk|travel) )?(east|west) together", r'\1 together'),
    (r"(?:(?:head|go|walk|travel|set out) )?(east|west) (?:with|alongside) (?:(?:two )?squadmates|squad)",
     r'\1 with squadmates'),
    (r"follow (?:(?:two )?squadmates|squad) (east|west)", r'\1 with squadmates'),
    (r"(?:(?:head|go|walk|travel|set out) )?east(?: toward| following) roar|follow roar east", 'east toward roar'),
    (r"(?:(?:head|go|walk|travel|set out) )?west(?: toward| following) (?:scent|smell)|follow (?:scent|smell) west", 'west toward scent'),

    # Bare "back away" also appears as a different response on a green scene.
    (r"(?:lower eyes|lower gaze|avert gaze|look down)(?: in respect| respectfully)? and (?:respectfully )?(?:retreat|withdraw)",
     'lower eyes and retreat'),
    (r"(?:retreat|withdraw) and (?:lower eyes|lower gaze|avert gaze|look down)(?: in respect| respectfully)?",
     'retreat and lower eyes'),
    (r"(?:lower eyes|lower gaze|avert gaze|look down)(?: (?:in respect|respectfully) and (?:back away|step back)"
     r"| and respectfully (?:back away|step back))", 'lower eyes and retreat'),
    (r"(?:back away|step back|retreat) with eyes (?:down|lowered)", 'back away with eyes down'),
    (r"(?:lower eyes|lower gaze|avert gaze) and (?:hold|stand) ground", 'lower eyes and hold ground'),
    (r"(?:hold|stand) ground (?:and (?:lower eyes|lower gaze|avert gaze)"
     r"|while (?:lowering eyes|lowering gaze|averting gaze))", 'lower eyes and hold ground'),
    (r"(?:lower eyes|lower gaze|avert gaze) and (?:hold position|stay where you are)", 'lower eyes and hold position'),
    (r"(?:lower eyes|lower gaze|avert gaze) and (?:hold still|stay still|stay motionless)"
     r"|(?:hold still|stay still|stay motionless) with eyes down", 'lower eyes and hold still'),
    (r"(?:lower eyes|lower gaze|avert gaze) (?:in respect|respectfully)", 'lower eyes in respect'),
    (r"jump behind (?:(?:nearest|closest) )?boulder", 'jump behind boulder'),
    (r"(?:head|go|venture|continue) deeper into (?:forest|woods)", 'head deeper into forest'),
    (r"investigate (?:sound of )?scream|follow (?:sound of )?scream", 'investigate scream'),
    (r"(?:help|aid|go to aid of) squadmate", 'help squadmate'),
    (r"(?:pause|stop)(?: briefly)? (?:to |and )?(?:assess|size it up)", 'assess situation'),
    (r"(?:(?:pause|stop|take (?:moment|second))(?: briefly)? (?:to |and )?)?"
     r"(?:assess|evaluate|size up) (?:situation|scene)(?: before (?:acting|you act|making move)"
     r"| even though it may risk squadmate's life)?", 'assess situation'),
    (r"(?:(?:daggers? or not )?squadmate (?:is in danger|is at risk|needs (?:help|you)) so )?"
     r"(?:you )?(?:charge(?: at)?|rush|attack|engage) bigger cadet(?: anyway| despite (?:daggers?|risk))?",
     'engage bigger cadet'),
    (r"(?:allow|let) squadmate (?:to )?(?:exact|take|get) (?:their (?:own )?)?revenge", "squadmate's revenge"),
    (r"leave (?:bullies|them) (?:to|for) dragons", 'dragons will sort it'),
    (r"finish (?:bullies|them) yourself", 'kill bullies yourself'),
    (r"(?:walk|go|continue) (?:farther|further) into (?:forest|woods)", 'walk farther into forest'),
    (r"(?:find tallest tree and climb(?: it)?|climb(?: up)? tallest tree)"
     r"(?: (?:for|to get) better view)?", 'climb tallest tree'),

    (r"(?:(?:climb down|descend)(?: tree)? slowly (?:to |and )?"
     r"(?:pursue|follow|go after)|(?:climb down|descend)(?: tree)? slowly (?:toward|after)"
     r"|wait and pursue) green(?: dragon)?", 'descend tree slowly'),
    (r"(?:lower eyes|lower gaze|look down) (?:but|and) "
     r"(?:keep (?:body|stance) neutral|remain neutral|stay neutral)(?: letting them decide)?", 'stay neutral'),
))


def choice_wording(label):
    text = normalized(label).replace('&', ' and ')
    text = ' '.join(re.sub(r"[^\w'\s-]", ' ', text).split())
    for pattern, replacement in WORDING:
        text = pattern.sub(replacement, text)
    words = ' '.join(word for word in text.split() if word not in FILLER_WORDS)
    for pattern, action in ACTION_WORDING:
        match = pattern.fullmatch(words)
        if match:
            return match.expand(action)
    return words


def story_matches(labels, alternatives):
    expected = {choice_wording(option) for option in alternatives}
    return [index for index, label in enumerate(labels) if choice_wording(label) in expected]


def route_key(route):
    return '/'.join(route)


def next_route(record):
    completed = record.get('checklist_completed', {})
    return next((route for route in ROUTES if route_key(route) not in completed), ROUTES[0])


def stages(route):
    company, _, _ = route
    departure = ('departure',) if company.endswith('-leave') else ()
    return ('company', *departure, 'direction', 'sighting', 'after_sighting',
            'scream', 'help', 'assess', 'cadet', 'bullies', 'fork', 'tree',
            'post_tree', 'tree_encounter')


def alternatives(stage, route):
    company, direction, cadet = route
    options = CHOICES[stage]
    if isinstance(options, dict):
        key = {'company': company.split('-')[0], 'departure': company,
               'direction': f'{company}-{direction}' if company in ('one', 'two') else direction, 'cadet': cadet}[stage]
        return options[key]
    return options


def select_stage(stage, route, labels):
    options = alternatives(stage, route)
    if stage in ('sighting', 'bullies', 'fork', 'post_tree', 'tree_encounter'):
        # Prefer the recorded face-it response on Brown A and the recorded
        # twin-green branch at the tree. Each preference still needs one match.
        matches = []
        for group in options:
            matches = story_matches(labels, group)
            if matches:
                break
    else:
        matches = story_matches(labels, options)
    if len(matches) != 1:
        raise StoryPositionError(f'Expected one {stage.replace("_", " ")} option, found {len(matches)}')
    return matches[0]


def confirms_route_action(stage, route, label):
    company, direction, cadet = route
    if stage == 'company':
        party = company.split('-')[0]
        pattern = {'alone': r'\b(?:alone|solo|on (?:your )?own)\b',
                   'one': r'\b(?:one|a single|1)\b.*\b(?:squadmate|companion)\b',
                   'two': r'\b(?:two|both|2)\b.*\b(?:squadmates|companions)\b'}[party]
        return bool(re.search(pattern, label))
    if stage == 'direction':
        east, west = r'\b(?:east|sunrise)\b', r'\b(?:west|sunset)\b'
        wanted, opposite = (east, west) if direction == 'east' else (west, east)
        companion = r'\b(?:squadmates?|squad|companions?|them|together)\b'
        action = r'\b(?:head|go|walk|travel|follow|turn|continue|lead|convince|persuade|talk|move|set out)\b'
        return (bool(re.search(wanted, label)) and bool(re.search(action, label)) and not re.search(opposite, label)
                and bool(re.search(companion, label)) == (company in ('one', 'two')))
    if stage == 'cadet':
        if cadet == 'bigger' and re.search(r'\b(?:ignore|disregard)\b.*\bdagger\b', label):
            return True
        target = r'(?:smaller|little)' if cadet == 'smaller' else r'(?:bigger|larger)'
        action = r'(?:charge|rush|engage|attack|take on|fight|confront|strike|target)'
        return bool(re.search(rf'\b{action}\b.*\b{target} (?:cadet|bully|opponent)\b', label))
    pattern = {
        'departure': r'\b(?:leave|part ways|split up|separate|on your own|go solo)\b',
        'assess': r'\b(?:assess|size .+ up|evaluate|survey|take stock|weigh .+ options)\b',
        'tree': r'\b(?:climb|scale|ascend)\b.*\btree\b|\btree\b.*\b(?:climb|scale|ascend)\b',
    }.get(stage)
    return pattern is None or bool(re.search(pattern, label))


def reviewable_choices(stage, route, labels):
    """Allow the owner to identify new wording without overriding a known route choice."""
    if stage not in stages(route) or shadow(labels) or (stage == 'post_tree' and len(labels) != 2):
        return []
    scene = fingerprint(labels)
    options = alternatives(stage, route)
    if stage in ('sighting', 'bullies', 'fork', 'post_tree', 'tree_encounter'):
        options = tuple(label for group in options for label in group)
    recognized = story_matches(labels, options)
    if recognized:
        return [i + 1 for i in recognized if scene.count(scene[i]) == 1]
    if stage in ('post_tree', 'tree_encounter'):
        return []  # Ending evidence must match a documented branch.

    incompatible = set()
    if isinstance(CHOICES[stage], dict):
        for values in CHOICES[stage].values():
            incompatible.update(story_matches(labels, values))
    guards = {
        'company': r'\b(?:center|three|3)\b',
        'departure': r'\b(?:east|west|center|stay|together)\b',
        'direction': r'\b(?:center|north|south|leave|without)\b',
        'assess': r'\b(?:charge|rush|attack|engage|ignore|flee|run away)\b',
        'cadet': r'\b(?:bigger|larger)\b' if route[2] == 'smaller' else r'\b(?:smaller|little)\b',
        'tree': r'\b(?:valley|vale|climb down|away from)\b',
    }
    return [i + 1 for i, label in enumerate(scene)
            if label and scene.count(label) == 1 and i not in incompatible
            and not re.search(r"\b(?:do not|don't|avoid)\b", label)
            and not re.search(guards.get(stage, r'(?!)'), label)
            and confirms_route_action(stage, route, label)]


def start_attempt(record, plan=None, replay_id=None):
    plan = next_route(record) if plan is None else plan
    attempt = {'id': uuid4().hex, 'route': list(plan), 'accepted': []}
    if replay_id is not None:
        attempt['replay_id'] = replay_id
    record['checklist_attempt'] = attempt
    return attempt


def accept_choice(attempt, stage, label, review=None):
    entry = {'stage': stage, 'label': label}
    if review:
        entry['email_review'] = {'id': review['token'], 'route': review['route'], 'options': review['options']}
    attempt['accepted'].append(entry)
    attempt.pop('pending', None)


def story_stage_for_menu(expected, index, labels):
    """Only the neutral walk can be absent when the site goes straight to the scream."""
    if (index is not None and index < len(expected) and expected[index] == 'after_sighting'
            and not story_matches(labels, CHOICES['after_sighting'])
            and len(story_matches(labels, CHOICES['scream'])) == 1):
        return index + 1
    return index


def accepted_progress_index(route, accepted):
    expected = stages(route)
    index = 0
    for entry in accepted:
        if index < len(expected) and expected[index] == 'after_sighting' and entry['stage'] == 'scream':
            index += 1
        if index >= len(expected) or entry['stage'] != expected[index]:
            return None
        if not accepted_label_matches(entry, route):
            return None
        index += 1
    return index


def accepted_label_matches(entry, route):
    stage, label = entry['stage'], entry['label']
    try:
        select_stage(stage, route, [label])
    except StoryPositionError:
        review = entry.get('email_review', {})
        options = review.get('options', [])
        return (review.get('route') == list(route)
                and bool(re.fullmatch(r'[a-f0-9]{32}', review.get('id', '')))
                and any(normalized(options[i - 1]) == normalized(label)
                        for i in reviewable_choices(stage, route, options)))
    return True


def accepted_progress_matches(route, accepted):
    return accepted_progress_index(route, accepted) is not None


def accepted_route_is_complete(route, accepted):
    return accepted_progress_index(route, accepted) == len(stages(route))


def recorded_tree_ending(accepted):
    descent, encounter = (entry['label'] for entry in accepted[-2:])
    for branch, ending in enumerate(('twin_greens', 'spicy_tree_red')):
        if (story_matches([descent], CHOICES['post_tree'][branch])
                and story_matches([encounter], CHOICES['tree_encounter'][branch])):
            return ending
    return None


def award_completion(record, evidence):
    attempt = record.pop('checklist_attempt', None)
    if not attempt or attempt.get('pending') or not attempt.get('tree_ending_verified'):
        return
    route = tuple(attempt['route'])
    if route not in ROUTES:
        return
    accepted = attempt['accepted']
    if not accepted_route_is_complete(route, accepted):
        return
    ending = recorded_tree_ending(accepted)
    if ending is None:
        return
    credit = {'attempt_id': attempt['id'], 'accepted': accepted, 'ending': ending,
              'cooldown_confirmation': evidence}
    if 'replay_id' in attempt:
        credit['replay_id'] = attempt['replay_id']
    record.setdefault('checklist_completed', {}).setdefault(route_key(route), credit)


def fingerprint(labels):
    return [normalized(label) for label in labels]
