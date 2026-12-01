"""Ordered Threshing routes and per-account evidence."""
import re
from itertools import product
from uuid import uuid4

from .core import StoryPositionError, normalized


COMPANIES = ('alone', 'one', 'two', 'one-leave', 'two-leave')
ROUTES = tuple(product(COMPANIES, ('east', 'west'), ('smaller', 'bigger')))
ENTRY = ('Brave Threshing', 'Continue your story')

# Exact labels from the Mac recordings, the Threshing diagram and the
# public walkthrough. The two recorded prefixes retain their original matching.
CHOICES = {
    'company': {
        'alone': ('Enter the valley alone', 'Alone'),
        'one': ('Enter with one of your squadmates', 'One Squadmate', 'Enter the valley with one of your squadmates'),
        'two': ('Enter with two of your squadmates', 'Two Squadmates', 'Enter the valley with two of your squadmates'),
    },
    'departure': {
        'one-leave': ('Leave your squadmate and continue alone', 'Leave your squadmate'),
        'two-leave': ('Leave your squadmates and continue alone', 'Leave your squadmates'),
    },
    'direction': {
        'east': ('Head east toward the roar', 'East towards the roar'),
        'west': ('Head west toward the scent', 'West towards the scent'),
        'one-east': ('Head east with your squadmate',),
        'one-west': ('Head west with your squadmate',),
        'two-east': ('Head east with your squadmates',),
        'two-west': ('Head west with your squadmates',),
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
        ('Help your squadmate',),
        ('Lower eyes and face it',),
        ('Lower eyes and hold still', 'Lower your eyes and hold still'),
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
        ({'prefix': 'Climb down slowly to pursue'}, 'Descend tree slowly'),
        ("Descend quickly in preparation for whatever's coming your way", 'Descend tree quickly'),
    ),
    'tree_encounter': (
        ({'prefix': 'Lower your eyes but keep your'}, 'Stay neutral'),
        ('Jump now, and you can land on its back', 'Jump now and you can land on its back',
         'Jump on its back'),
    ),
}


# Compare the whole action after folding common wording variants. Direction,
# companion count, target and negation remain part of the comparison.
WORDING = tuple((re.compile(pattern), replacement) for pattern, replacement in (
    (r"\b(?:a single|a lone)\b", 'one'),
    (r"\bsquad[- ]mate(s?)\b", r'squadmate\1'),
    (r"^enter (?:the valley )?with (one|two) (?:of (?:your )?)?(?:your )?squadmates?$",
     r'enter with \1 squadmate'),
    (r"\b(?:head|go|walk)\s+(?=east\b|west\b)", ''),
    (r"\btowards\b", 'toward'),
    (r"\b(?:larger|bigger)\b", 'bigger'),
    (r"\b(?:smaller|little) cadet\b", 'smaller cadet'),
    (r"\b(?:take on|engage)\b", 'engage'),
    (r"\b(?:check on|investigate)\b", 'investigate'),
    (r"^pause (?:to |and )?assess$", 'assess situation'),
    (r"^pause (?:to |and )?assess (?=(?:the )?situation\b)", 'assess '),
    (r"^assess (?:the )?situation even though it may risk your squadmate's life$", 'assess situation'),
    (r"^lower (?:your )?eyes in respect and retreat$", 'lower eyes and retreat'),
    (r"^leave (?:your )?(squadmates?) and (?:go|continue) alone$", r'leave \1'),
    (r"^climb down (?:the tree )?slowly (?:to |and )?pursue\b", 'climb down slowly to pursue'),
    (r"^wait and pursue (?:the )?green$", 'climb down slowly to pursue green'),
    (r"^(?:find (?:the )?tallest tree and climb|climb (?:the )?tallest tree) for (?:a )?better view$",
     'climb tallest tree'),
    (r"^(?:allow|let) (?:your )?squadmate (?:to )?(?:exact|take) (?:their (?:own )?)?revenge$",
     "squadmate's revenge"),
))
FILLER_WORDS = {'a', 'an', 'the', 'your'}


def choice_wording(label):
    text = normalized(label).replace('&', ' and ')
    # Preserve words and clause order. Punctuation alone does not change a match.
    text = re.sub(r"[^\w'\s-]", ' ', text)
    text = ' '.join(text.split())
    for pattern, replacement in WORDING:
        text = pattern.sub(replacement, text)
    return ' '.join(word for word in text.split() if word not in FILLER_WORDS)


def story_matches(labels, alternatives):
    expected = {choice_wording(option) for option in alternatives if isinstance(option, str)}
    prefixes = tuple(choice_wording(option['prefix']) + ' ' for option in alternatives
                     if isinstance(option, dict))
    matches = []
    for index, label in enumerate(labels):
        wording = choice_wording(label)
        # Prefixes are used only for the existing recorded tree actions.
        if wording in expected or (wording.startswith(prefixes) and
                not re.search(r"\b(?:not|never|don't|instead|shadow)\b", wording)):
            matches.append(index)
    return matches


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


def start_attempt(record):
    route = next_route(record)
    record['checklist_attempt'] = {
        'id': uuid4().hex, 'route': list(route), 'accepted': [],
    }
    return record['checklist_attempt']


def accept_choice(attempt, stage, label):
    attempt['accepted'].append({'stage': stage, 'label': label})
    attempt.pop('pending', None)


def award_completion(record, evidence):
    attempt = record.pop('checklist_attempt', None)
    if not attempt or attempt.get('pending') or not attempt.get('tree_ending_verified'):
        return
    route = tuple(attempt['route'])
    if route not in ROUTES:
        return
    accepted = attempt['accepted']
    if tuple(entry['stage'] for entry in accepted) != stages(route):
        return
    for entry in accepted:
        try:
            select_stage(entry['stage'], route, [entry['label']])
        except StoryPositionError:
            return
    record.setdefault('checklist_completed', {}).setdefault(route_key(route), {
        'attempt_id': attempt['id'], 'accepted': accepted,
        'ending': ('twin_greens' if story_matches([accepted[-1]['label']], CHOICES['tree_encounter'][0])
                   else 'spicy_tree_red'),
        'cooldown_confirmation': evidence,
    })


def fingerprint(labels):
    return [normalized(label) for label in labels]
