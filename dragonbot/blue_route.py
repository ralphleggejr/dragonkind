"""Scene-specific choices for the two complete Blue Dragon recipes."""
from dataclasses import dataclass

from .checklist import story_matches
from .core import StoryPositionError, normalized, shadow
from .threshing_guide import CHECKLIST_CHOICES, SCENES


BLUE_START = 'enter_threshing'
BLUE_TERMINALS = {'blue_result', 'orange_result'}


@dataclass(frozen=True)
class BlueChoice:
    label: str
    next_stage: str
    choice_index: int


@dataclass(frozen=True)
class _ChoiceRule:
    label: str
    next_stage: str
    alternatives: tuple[str, ...]


def _guide_choice(scene, label, *, next_stage=None, aliases=()):
    choice = next(choice for choice in SCENES[scene]['choices'] if choice['label'] == label)
    return _ChoiceRule(label, next_stage or choice['next'], (label, *choice.get('aliases', ()), *aliases))


def _checklist_group(stage, label):
    return next(group for group in CHECKLIST_CHOICES[stage] if label in group)


_FIRST_SIGHTINGS = (
    ('brown_sighting_a', _guide_choice('brown_sighting_a', 'Lower eyes and hold still', next_stage='brown_after_sighting')),
    ('red_sighting_a', _guide_choice('red_sighting_a', 'Lower eyes in respect', next_stage='red_after_sighting')),
)
_SIGHTING_CONTEXT_ALIASES = {
    'Lower eyes and face it': ('Lower your eyes and turn to face it',),
    'Run': ("Run and hope it didn't see you",),
    'Hide behind a tree': ('Duck behind a tree', 'Hide behind the nearest tree'),
    'Meet its gaze': ('Meet the red dragon’s gaze', 'Look it in the eye'),
}
_BROWN_SCREAM = _guide_choice('scream', 'Ignore the scream', aliases=(
    'Keep walking. The cadets are just as dangerous as the dragons today',
))
_RED_SCREAM = _guide_choice('scream', 'Investigate the scream', aliases=CHECKLIST_CHOICES['scream'])
_WALK_BEFORE_SCREAM = CHECKLIST_CHOICES['after_sighting']
_MEADOW_BLUE = _guide_choice('meadow', 'Approach the Blue', aliases=('Approach the Blue Dragon',))
_MEADOW_ORANGE = _guide_choice('meadow', 'Approach the Orange', aliases=('Approach the Orange Dragon',))
_MEADOW_BROWN = _guide_choice('meadow', 'Approach the Brown', aliases=('Approach the Brown Dragon',))
_REVIEW_CONTEXT_ALIASES = {
    **_SIGHTING_CONTEXT_ALIASES,
    'One Squadmate': CHECKLIST_CHOICES['company']['one'],
    'Two Squadmates': CHECKLIST_CHOICES['company']['two'],
    'East towards the roar': CHECKLIST_CHOICES['direction']['east'],
    'West towards the scent': CHECKLIST_CHOICES['direction']['west'],
    'Ignore the scream': _BROWN_SCREAM.alternatives,
    'Investigate the scream': _RED_SCREAM.alternatives,
    'Leave them': ('Play it safe and leave them to their own defense so you can find your dragon',),
    'Put yourself in the middle': ('Unsheathe your weapon and charge between the bigger cadet and your squadmate',),
    'Even the numbers': ('Charge the other cadet to even out the numbers',),
    'Ignore Dagger': CHECKLIST_CHOICES['cadet']['bigger'],
    'Squadmate’s revenge': _checklist_group('bullies', 'Squadmate’s revenge'),
    'The Dragons will sort it': ('Leave the bullies alive. The dragons will sort them out',),
    'West': ('Walk toward the west',),
    'East': ('Walk toward the east',),
    'Climb the tallest tree': CHECKLIST_CHOICES['tree'],
    'Is your dragon': ('This is your dragon', 'It is your dragon'),
    'Intervene and help': ('Intervene and help the cadet',),
}

_RULES = {
    BLUE_START: (_guide_choice('enter_threshing', 'Alone', aliases=CHECKLIST_CHOICES['company']['alone']),),
    'alone_direction': (_guide_choice('alone_direction', 'Towards forest center', next_stage='first_sighting', aliases=(
        'Head toward the center of the forest', 'Go toward the center of the forest',
        'Head toward the forest center', 'Toward the center of the forest',
    )),),
    'first_sighting': tuple(rule for _, rule in _FIRST_SIGHTINGS),
    'brown_after_sighting': (_BROWN_SCREAM, _ChoiceRule(_WALK_BEFORE_SCREAM[0], 'brown_scream', _WALK_BEFORE_SCREAM)),
    'red_after_sighting': (_RED_SCREAM, _ChoiceRule(_WALK_BEFORE_SCREAM[0], 'red_scream', _WALK_BEFORE_SCREAM)),
    'brown_scream': (_BROWN_SCREAM,),
    'red_scream': (_RED_SCREAM,),
    'injured_cadet': (_guide_choice('injured_cadet', 'Leave them to die', next_stage='fork_in_the_forest', aliases=(
        'Leave the injured cadet to die', 'Leave the cadet to die',
    )),),
    'bully': (_guide_choice('bully', 'Help them', aliases=CHECKLIST_CHOICES['help']),),
    'bully_tactics': (_guide_choice('bully_tactics', 'Assess the situation', aliases=CHECKLIST_CHOICES['assess']),),
    'bully_target': (_guide_choice('bully_target', 'Engage Smaller Cadet', aliases=CHECKLIST_CHOICES['cadet']['smaller']),),
    'bully_aftermath': (_guide_choice('bully_aftermath', 'Kill the bullies yourself', aliases=(
        *_checklist_group('bullies', 'Kill the bullies yourself'), 'End the lives of the bullies yourself',
    )),),
    'fork_in_the_road': (_guide_choice('fork_in_the_road', 'Deeper into the Forest', next_stage='fork_in_the_forest',
                                       aliases=_checklist_group('fork', 'Deeper into the Forest')),),
    'fork_in_the_forest': (_guide_choice('fork_in_the_forest', 'Continue to Valley Center', aliases=(
        'Continue toward the center of the valley', 'Continue to the center of the valley',
    )),),
    'red_valley_bonding': (_guide_choice('red_valley_bonding', 'Is not your dragon, leave', aliases=(
        'This is not your dragon, leave', 'It is not your dragon, leave', "This isn’t your dragon. Leave.",
    )),),
    'red_valley_departure': (_guide_choice('red_valley_departure', 'That was close'),),
    'meadow': (_MEADOW_BLUE, _MEADOW_ORANGE),
    'orange_dragon_bonding': (_guide_choice('orange_dragon_bonding', 'Absolutely sure Orange', aliases=(
        'Absolutely, Orange Dragon', 'Absolutely sure about the Orange Dragon',
    )),),
    'orange_dragon_approach': (_guide_choice('orange_dragon_approach', 'Run, this was a mistake',
                                            next_stage='orange_result', aliases=('Run away, this was a mistake',)),),
    'blue_dragon_bonding': (_guide_choice('blue_dragon_bonding', 'Absolutely, Blue Dragon', aliases=(
        'Absolutely sure Blue', 'Absolutely sure about the Blue Dragon',
    )),),
    'blue_dragon_approach': (_guide_choice('blue_dragon_approach', 'Hold glare and advance', aliases=(
        'Hold your gaze and advance', 'Hold its gaze and advance',
    )),),
    'blue_dragon_cadet': (_guide_choice('blue_dragon_cadet', 'Do nothing'),),
    'blue_dragon_advance_response': (_guide_choice('blue_dragon_advance_response', 'Hold glare and watch', aliases=(
        'Hold your gaze and watch', 'Hold its gaze and watch',
    )),),
    'blue_dragon_watch_response': (_guide_choice('blue_dragon_watch_response', 'Straighten your spine'),),
    'blue_dragon_spine_response': (_guide_choice('blue_dragon_spine_response', 'Launch yourself right',
                                               aliases=('Launch yourself to the right',)),),
    'blue_dragon_purpose': (_guide_choice('blue_dragon_purpose', 'Bring down an empire'),),
    'blue_dragon_mount': (_guide_choice('blue_dragon_mount', 'Move slowly forward', next_stage='blue_result',
                                      aliases=('Move forward slowly',)),),
}


def _matches(labels, rule):
    return [BlueChoice(labels[index], rule.next_stage, index) for index in story_matches(labels, rule.alternatives)]


def _guide_menu_matches(scene, labels):
    choices = SCENES[scene]['choices']
    if len(choices) != len(labels):
        return False
    indices = [story_matches(labels, (choice['label'], *choice.get('aliases', ()),
                                      *_REVIEW_CONTEXT_ALIASES.get(choice['label'], ()))) for choice in choices]
    return all(len(match) == 1 for match in indices) and len({match[0] for match in indices}) == len(labels)


def _meadow_candidates(labels):
    blue = _matches(labels, _MEADOW_BLUE)
    brown = _matches(labels, _MEADOW_BROWN)
    orange = _matches(labels, _MEADOW_ORANGE)
    if blue:
        if len(blue) > 1 or brown or orange:
            return blue
        # The shorter label also occurs on a different encounter in the guide.
        return [choice for choice in blue if normalized(choice.label) in ('approach the blue', 'approach the blue dragon')]
    if len(labels) == 2 and len(brown) == 1:
        return orange
    return []


def blue_expected(stage):
    """Return the guide labels the route accepts at this stage."""
    return tuple(rule.label for rule in _RULES.get(stage, ()))


def blue_candidates(stage, labels):
    """Match visible choices against the expected stage and its menu evidence."""
    if stage == 'first_sighting':
        return [match for scene, rule in _FIRST_SIGHTINGS if _guide_menu_matches(scene, labels)
                for match in _matches(labels, rule)]
    if stage == 'meadow':
        return _meadow_candidates(labels)
    if stage in ('brown_after_sighting', 'red_after_sighting'):
        scream, walk = _RULES[stage]
        candidates = _matches(labels, scream)
        return _matches(labels, walk) if len(labels) == 1 and not candidates else candidates
    if stage == 'blue_dragon_cadet' and not story_matches(labels, ('Intervene and help', 'Intervene and help the cadet')):
        # "Do nothing" also appears on the later spine menu, where it is fatal.
        return []
    return [match for rule in _RULES.get(stage, ()) for match in _matches(labels, rule)]


def _remaining_guide_choice(scene, rule, labels):
    choices = SCENES[scene]['choices']
    if len(labels) < 2 or len(labels) != len(choices):
        return []
    matched = set()
    for choice in choices:
        label = choice['label']
        if label == rule.label:
            continue
        indices = story_matches(labels, (label, *choice.get('aliases', ()), *_REVIEW_CONTEXT_ALIASES.get(label, ())))
        if len(indices) != 1 or indices[0] in matched:
            return []
        matched.add(indices[0])
    remaining = set(range(len(labels))) - matched
    if len(remaining) != 1:
        return []
    index = remaining.pop()
    wording = normalized(labels[index])
    if not wording or sum(normalized(label) == wording for label in labels) != 1:
        return []
    return [BlueChoice(labels[index], rule.next_stage, index)]


def blue_review_candidates(stage, labels):
    """Offer an unfamiliar choice for email approval only within a verified menu."""
    if shadow(labels):
        return []
    candidates = blue_candidates(stage, labels)
    if candidates or stage == 'meadow':
        return candidates
    if stage == 'first_sighting':
        proven = [choice for scene, rule in _FIRST_SIGHTINGS for choice in _remaining_guide_choice(scene, rule, labels)]
        return proven if len(proven) == 1 else []
    if stage in ('brown_after_sighting', 'red_after_sighting', 'brown_scream', 'red_scream'):
        return _remaining_guide_choice('scream', _RULES[stage][0], labels)
    rules = _RULES.get(stage, ())
    return _remaining_guide_choice(stage, rules[0], labels) if len(rules) == 1 else []


def choose_blue(stage, labels):
    candidates = blue_candidates(stage, labels)
    if len(candidates) != 1:
        raise StoryPositionError(f'Expected one Blue route option at {stage.replace("_", " ")}, found {len(candidates)}')
    return candidates[0]


def recognized_blue_menu(stage, labels):
    """Require a complete guide menu before rechecking an unanswered review."""
    return (stage in SCENES and not shadow(labels) and _guide_menu_matches(stage, labels)
            and len(blue_candidates(stage, labels)) == 1)
