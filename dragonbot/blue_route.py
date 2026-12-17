"""Scene-specific choices for the forest-center Blue and Brown routes."""
import re
from dataclasses import dataclass

from .checklist import choice_wording, story_matches
from .core import StoryPositionError, normalized, shadow
from .threshing_guide import CHECKLIST_CHOICES, SCENES


BLUE_START = 'enter_threshing'
BLUE_TERMINALS = {'blue_result', 'brown_result', 'orange_result'}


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
    'Meet its gaze': ('Show your bravery by meeting its gaze', 'Meet the red dragon’s gaze', 'Look it in the eye'),
}
_IGNORE_SCREAM = _guide_choice('scream', 'Ignore the scream', aliases=(
    'Keep walking. The cadets are just as dangerous as the dragons today',
))
_INVESTIGATE_SCREAM = _guide_choice('scream', 'Investigate the scream', aliases=CHECKLIST_CHOICES['scream'])
_WALK_BEFORE_SCREAM = CHECKLIST_CHOICES['after_sighting']
_WALK_TO_BROWN_SCREAM = _ChoiceRule(_WALK_BEFORE_SCREAM[0], 'brown_scream', _WALK_BEFORE_SCREAM)
_MEADOW_BLUE = _guide_choice('meadow', 'Approach the Blue', aliases=('Approach the Blue Dragon',))
_MEADOW_ORANGE = _guide_choice('meadow', 'Approach the Orange', aliases=('Approach the Orange Dragon',))
_MEADOW_BROWN = _guide_choice('meadow', 'Approach the Brown', aliases=('Approach the Brown Dragon',))
_REVIEW_CONTEXT_ALIASES = {
    **_SIGHTING_CONTEXT_ALIASES,
    'One Squadmate': CHECKLIST_CHOICES['company']['one'],
    'Two Squadmates': CHECKLIST_CHOICES['company']['two'],
    'East towards the roar': CHECKLIST_CHOICES['direction']['east'],
    'West towards the scent': CHECKLIST_CHOICES['direction']['west'],
    'Ignore the scream': _IGNORE_SCREAM.alternatives,
    'Investigate the scream': _INVESTIGATE_SCREAM.alternatives,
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
    **{rule.label: rule.alternatives for rule in (_MEADOW_BLUE, _MEADOW_ORANGE, _MEADOW_BROWN)},
}

_SHARED_RULES = {
    BLUE_START: (_guide_choice('enter_threshing', 'Alone', aliases=CHECKLIST_CHOICES['company']['alone']),),
    'alone_direction': (_guide_choice('alone_direction', 'Towards forest center', next_stage='first_sighting', aliases=(
        'Head toward the center of the forest', 'Go toward the center of the forest',
        'Head toward the forest center', 'Toward the center of the forest',
    )),),
    'first_sighting': tuple(rule for _, rule in _FIRST_SIGHTINGS),
    'red_after_sighting': (_INVESTIGATE_SCREAM, _ChoiceRule(_WALK_BEFORE_SCREAM[0], 'red_scream', _WALK_BEFORE_SCREAM)),
    'red_scream': (_INVESTIGATE_SCREAM,),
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
}

_BLUE_RULES = {
    'brown_after_sighting': (_INVESTIGATE_SCREAM, _WALK_TO_BROWN_SCREAM),
    'brown_scream': (_INVESTIGATE_SCREAM,),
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

_BROWN_RULES = {
    'brown_after_sighting': (_IGNORE_SCREAM, _WALK_TO_BROWN_SCREAM),
    'brown_scream': (_IGNORE_SCREAM,),
    'meadow': (_MEADOW_BROWN,),
    'blue_dragon_bonding': (_guide_choice('blue_dragon_bonding', 'Change to Brown',
                                         aliases=('Switch to the Brown dragon',)),),
    'brown_dragon_bonding': (_guide_choice('brown_dragon_bonding', 'Run after the Brown',
                                          aliases=('Run after the Brown dragon', 'Run after it')),),
    'brown_dragon_confirmation': (_guide_choice('brown_dragon_confirmation', 'Your heart is sure.'),),
    'brown_dragon_chase': (_guide_choice('brown_dragon_chase', 'Mount the Brown’s tail',
                                        aliases=('Mount the Brown dragon’s tail', 'Mount its tail')),),
    'brown_dragon_tail_mount': (_guide_choice('brown_dragon_tail_mount', 'Throw your weight',
                                             aliases=('Throw your weight into it',)),),
    'brown_dragon_tail_response': (_guide_choice('brown_dragon_tail_response', 'You’ll charm it',
                                                next_stage='brown_result', aliases=('Charm it',)),),
}
_TARGET_RULES = {'blue': _BLUE_RULES, 'brown': _BROWN_RULES}


# Compare complete directives so actions like “advance” and “halt advance”
# stay distinct even when the guide and live menu use different wording.
_HOLD_BLUE_GAZE = (r"(?:hold (?:blue(?: dragon)?'s|dragon's|its) (?:glare|gaze)"
                   r"|maintain eye contact|keep eyes on (?:it|dragon))")
_PARAPHRASES = {label: re.compile(pattern) for label, pattern in {
    'Alone': r'(?:set out|go|enter)(?: valley)? (?:by yourself|on own|without (?:company|squadmates))',
    'Towards forest center': r'(?:(?:head|walk|go|continue) )?(?:to|toward|into) (?:middle|heart|center) of (?:forest|woods)',
    'Hide behind a tree': r'(?:hide|duck|take cover) behind (?:(?:nearest|closest|nearby) )?tree',
    'Meet its gaze': r"(?:(?:show|prove|demonstrate) (?:bravery|courage) by )?"
                     r"(?:meet(?:ing)? (?:its|red dragon's) gaze|look(?:ing)? it in eye)",
    'Lower eyes and face it': r'(?:look down|lower eyes|avert gaze) and (?:turn to )?face (?:it|brown dragon)',
    'Run': r"(?:run|flee|bolt)(?: away)? and hope (?:it|dragon) (?:did not|didn't) (?:see|notice) you",
    'Lower eyes and hold still': r'(?:look down|lower eyes|avert gaze) and (?:freeze|remain still|stay motionless)',
    'Lower eyes in respect': r'(?:respectfully (?:look down|lower eyes|avert gaze)|(?:look down|avert gaze) out of respect)',
    'Ignore the scream': r'(?:ignore (?:cry|scream) and (?:keep going|keep walking)|(?:walk|keep going) past (?:cry|scream))',
    'Investigate the scream': r'(?:find out who screamed|(?:find|seek) (?:source of )?(?:cry|scream))',
    'Leave them to die': r'leave (?:injured )?(?:cadet|them) (?:behind )?to die',
    'Assess the situation': r'(?:study|observe|survey) (?:scene|situation) before (?:you act|acting)',
    'Continue to Valley Center': r'(?:continue|head|make way|go) (?:to|toward) (?:middle|heart|center) of valley',
    'Is your dragon': r'(?:this dragon is (?:yours|meant for you)|(?:begin|start) bonding with (?:this|red) dragon)',
    'Is not your dragon, leave': (
        r"(?:this(?: is not| isn't) dragon|(?:it|this) is not meant for you) "
        r'(?:and )?(?:(?:you )?(?:must|need to) )?(?:leave|retreat|back away|get out(?: of here)?)'),
    'That was close': r'(?:that was (?:close call|narrow escape)|you (?:barely|narrowly) escaped)',
    'Hold glare and advance': rf'(?:{_HOLD_BLUE_GAZE}|keep staring) and (?:advance|move forward|step closer)',
    'Do nothing': r"(?:stay (?:right )?where you are and do nothing|(?:do not|don't) intervene|take no action)",
    'Hold glare and watch': (
        rf'{_HOLD_BLUE_GAZE} and (?:watch|observe|wait and watch)'
        r'(?: (?:as|while) (?:it|dragon|blue(?: dragon)?) crushes cadet(?: to death)?)?'),
    'Help the cadet': r'(?:show|prove|demonstrate) honou?r by helping cadet',
    'Lower your eyes': r"(?:lower (?:eyes|gaze)|look down|avert gaze) for cadet's dignity",
    'Straighten your spine': (
        r'(?:stand up straight|stand tall|straighten (?:spine|up|back|posture))'
        r'(?: and wait for (?:it|dragon|blue(?: dragon)?) to speak(?: first)?)?'),
    'Speak first': r'speak first (?:claiming|and claim) dragon(?: as yours)?',
    'Hold steady': r'(?:hold|stand) (?:ground|firm|steady)',
    'Launch yourself right': (
        r'(?:leap|jump|spring|dive|(?:throw|launch) yourself) (?:to )?right(?: side)?'
        r'(?: out of way| to (?:dodge|avoid) (?:blow|strike|attack))?'),
    'You already know': r'you already know (?:answer|why)',
    'Bring down an empire': r'(?:(?:i (?:want|need|intend) )?to )?(?:bring down|overthrow|topple) empire',
    'Defend the helpless': r'(?:(?:i want )?to )?(?:protect|defend) helpless',
    'I want revenge': r'(?:i (?:seek|need) revenge|to (?:get|take) revenge|revenge)',
    'Hold still': r'(?:stay|remain) (?:still|motionless)',
    'Seize chance to mount': r'(?:take|seize) (?:this )?(?:chance|opportunity) to mount(?: it| dragon)?',
    'Move slowly forward': (
        r'(?:take (?:careful|slow|cautious) step forward|(?:step|walk|move) forward (?:cautiously|slowly|carefully)'
        r'|(?:step|walk|move) slowly forward|slowly (?:step|walk|move) forward)'
        r'(?: one step at time| toward (?:it|dragon|blue(?: dragon)?))?'),
    'Run after the Brown': r'(?:chase|pursue|follow) (?:brown(?: dragon)?|it)',
    # The Blue confirmation spells out both alternatives as refusals. The Brown
    # answer also mentions Blue, so matching a color alone would switch routes.
    'Absolutely, Blue Dragon': (
        r"(?:absolutely|yes)(?!.*(?:\b(?:no|nope|not|never|brown|orange|leave|run)\b|n't\b))(?: .+)?"),
    'Change to Orange': r'(?:no|nope) (?:i have )?better odds with orange(?: dragon)?',
    'Change to Brown': (
        r"(?:switch|change) (?:over )?to brown(?: dragon)?|"
        r"(?:no|nope) (?:i'd|i would) rather live bonded to brown than die pursuing blue"),
    'Your heart is sure.': r"(?:you(?: are|'re) (?:sure|certain) (?:this|it) is dragon|heart knows this is dragon)",
    'Mount the Brown’s tail': r"(?:climb|jump|leap) (?:on|onto) (?:brown(?: dragon)?'s|its) tail",
    'Throw your weight': r'(?:throw|shift) (?:all of )?weight (?:into it|forward)',
    'You’ll charm it': r"(?:you(?:'ll| will) )?win (?:it|brown(?: dragon)?) over",
    **{f'Approach the {color.title()}': rf'(?:walk|step|go|head|move) (?:to|toward) {color}(?: dragon)?'
       for color in ('brown', 'orange', 'blue')},
}.items()}

_NEGATION = re.compile(r"\b(?:no|not|never|without|avoid|refuse|nothing|instead of|rather than)\b|n't\b")
_NEGATIVE_ACTIONS = {'Alone', 'Ignore the scream', 'Leave them to die', 'Is not your dragon, leave', 'Do nothing'}
_BREAK_GAZE = r'look(?:ing)? away|(?:lower|avert) (?:your )?(?:eyes|gaze)|(?:eyes|gaze) lowered|retreat|back away'
_OPPOSITES = {
    'Lower eyes in respect': re.compile(r'\b(?:retreat|withdraw|back away|flee|run|hide|duck|charge|approach)\b'),
    'Lower eyes and hold still': re.compile(r'\b(?:retreat|withdraw|back away|flee|run|face|charge|approach)\b'),
    'Hold glare and advance': re.compile(rf'\b(?:{_BREAK_GAZE}|halt|watch|observe)\b'),
    'Hold glare and watch': re.compile(
        rf'\b(?:{_BREAK_GAZE}|advance|move forward|step closer|help(?:ing)?|intervene|rescue)\b'),
    'Straighten your spine': re.compile(
        r'^speak\b|\b(?:(?:and|then|you) speak|speak before|claim(?:ing)? (?:the )?dragon|slouch|bow|do nothing)\b'),
    'Launch yourself right': re.compile(r'\b(?:left|hold steady|hold your ground)\b'),
    'Bring down an empire': re.compile(r'\b(?:revenge|defend|protect|save|already know)\b'),
    'Move slowly forward': re.compile(r'\b(?:quickly|fast|rush|charge|backwards?|hold still|mount)\b'),
    'Is not your dragon, leave': re.compile(r"\b(?:(?:start|begin) bonding|(?:keep|continue) approaching|"
                                          r"(?:don't|do not|never) (?:leave|retreat|back away))\b"),
    'Your heart is sure.': re.compile(r'\b(?:second thought|doubt|unsure|uncertain|turn back|leave)\b'),
    'Mount the Brown’s tail': re.compile(r'\b(?:shout|wait|hesitate|back|head|neck|wing)\b'),
    'Throw your weight': re.compile(r'\b(?:wait|hold still)\b'),
    'You’ll charm it': re.compile(r'\b(?:death|die|fight|attack|retreat)\b'),
}
_BROWN_ACTION_EVIDENCE = {label: re.compile(pattern) for label, pattern in {
    'Change to Brown': r'\b(?:switch|change|choose|pick)\b.*\bbrown\b',
    'Your heart is sure.': r'\b(?:sure|certain|convinced)\b',
    'Mount the Brown’s tail': r'\b(?:mount|climb|jump|leap)\b.*\btail\b',
    'Throw your weight': r'\b(?:throw|shift|hurl|lean|fling)\b.*\b(?:weight|body)\b',
    'You’ll charm it': r'\b(?:charm|win .* over|sweet-talk)\b',
}.items()}
_RED_DEPARTURE = re.compile(r'\b(?:leave|retreat|back away|walk away|slip away|get out|escape|withdraw)\b')
_RED_REJECTION = re.compile(r"\b(?:is not|isn't|no way|wrong dragon|not meant|doesn't belong|does not belong)\b")
_DRAGON_COLOR = re.compile(r'\b(?:blue|brown|orange|red|green|black|gold|silver|purple)\b')
_APPROACH = re.compile(r'\b(?:approach|(?:walk|head|move|go|step|stride|edge|advance) (?:up )?(?:to|towards?)|close the distance)\b')
_APPROACH_CONFLICT = re.compile(r'\b(?:away|avoid|attack|fight|leave|retreat|flee|charge|stop|halt)\b')


def _matches(labels, rule):
    return [BlueChoice(labels[index], rule.next_stage, index) for index in story_matches(labels, rule.alternatives)]


def _guide_alternatives(choice, rule=None):
    label = choice['label']
    return (label, *choice.get('aliases', ()), *_REVIEW_CONTEXT_ALIASES.get(label, ()),
            *(rule.alternatives if rule and label == rule.label else ()))


def _guide_menu_matches(scene, labels):
    choices = SCENES[scene]['choices']
    if len(choices) != len(labels):
        return False
    indices = [story_matches(labels, _guide_alternatives(choice)) for choice in choices]
    return all(len(match) == 1 for match in indices) and len({match[0] for match in indices}) == len(labels)


def _rules_for(stage, target):
    rules = _TARGET_RULES.get(target)
    return rules.get(stage, _SHARED_RULES.get(stage, ())) if rules is not None else ()


def _fallback_scenes(stage, target):
    rules = _rules_for(stage, target)
    if not rules:
        return ()
    if stage == 'first_sighting':
        return _FIRST_SIGHTINGS
    if stage in ('brown_after_sighting', 'red_after_sighting', 'brown_scream', 'red_scream'):
        return (('scream', rules[0]),)
    return ((stage, rules[0]),) if stage in SCENES else ()


def _fallback_menus(stage, labels, target):
    if stage != 'meadow':
        return [(scene, rule, SCENES[scene]['choices']) for scene, rule in _fallback_scenes(stage, target)]
    color_mentions = [_DRAGON_COLOR.findall(normalized(label)) for label in labels]
    colors = {matches[0] for matches in color_mentions if len(matches) == 1}
    if len(colors) != len(labels) or len(colors) < 2 or not colors <= {'blue', 'brown', 'orange'}:
        return []
    if target == 'brown':
        if not {'brown', 'orange'} <= colors:
            return []
        rule = _MEADOW_BROWN
    elif target == 'blue':
        rule = _MEADOW_BLUE if 'blue' in colors else _MEADOW_ORANGE
    else:
        return []
    choices = [choice for choice in SCENES[stage]['choices'] if choice['label'].lower().split()[-1] in colors]
    return [(stage, rule, choices)]


def _known_guide_choices(choices, labels, wording, rule):
    known = {}
    for index, choice in enumerate(choices):
        matches = set(story_matches(labels, _guide_alternatives(choice, rule)))
        pattern = _PARAPHRASES.get(choice['label'])
        if pattern:
            matches.update(i for i, text in enumerate(wording) if pattern.fullmatch(text))
        if len(matches) > 1 or matches.intersection(known.values()):
            return None
        if matches:
            known[index] = matches.pop()
    return known


def _contradicts_action(guide_label, visible_label):
    wording = normalized(visible_label)
    opposite = _OPPOSITES.get(guide_label)
    return ((guide_label not in _NEGATIVE_ACTIONS and _NEGATION.search(wording) is not None)
            or (opposite is not None and opposite.search(wording) is not None))


def _meadow_choices_match(guide_labels, labels, mapping):
    for guide_label, index in zip(guide_labels, mapping):
        wording = normalized(labels[index])
        if (set(_DRAGON_COLOR.findall(wording)) != {guide_label.lower().split()[-1]}
                or not _APPROACH.search(wording) or _APPROACH_CONFLICT.search(wording)
                or _NEGATION.search(wording)):
            return False
    return True


def _close_directive(rule, label):
    """Allow reordered wording and light modifiers when the other choices are known."""
    if rule.label in _NEGATIVE_ACTIONS or _contradicts_action(rule.label, label):
        return False
    modifiers = {'and', 'now', 'then', 'just', 'carefully', 'steadily', 'very', 'slowly'}
    actual = choice_wording(label).split()
    for alternative in rule.alternatives:
        expected = set(choice_wording(alternative).split())
        # Keep every action and direction. Only extra modifiers may be discarded.
        if (len(expected - modifiers) >= 2 and expected.issubset(actual)
                and set(actual) - expected <= modifiers):
            return True
    return False


def blue_guide_fallback(stage, labels, advisor=None, *, target='blue'):
    """Match a complete scene or ask the advisor to finish a known scene's mapping."""
    labels = tuple(labels)
    wording = tuple(choice_wording(label) for label in labels)
    if not labels or shadow(labels) or not all(wording) or len(set(wording)) != len(labels):
        return None, None

    complete = []
    partial = []
    for scene, rule, choices in _fallback_menus(stage, labels, target):
        if len(choices) != len(labels):
            continue
        guide_labels = tuple(choice['label'] for choice in choices)
        target_index = guide_labels.index(rule.label)
        known = _known_guide_choices(choices, labels, wording, rule)
        if not known:
            continue
        if (scene != 'meadow' and len(known) == len(labels) - 1 and target_index not in known):
            remaining = (set(range(len(labels))) - set(known.values())).pop()
            if _close_directive(rule, labels[remaining]):
                known[target_index] = remaining
        if len(known) == len(labels):
            mapping = tuple(known[index] for index in range(len(labels)))
            if scene != 'meadow' or _meadow_choices_match(guide_labels, labels, mapping):
                index = mapping[target_index]
                complete.append(BlueChoice(labels[index], rule.next_stage, index))
        else:
            partial.append((scene, rule, guide_labels, target_index, known))

    if complete:
        return (complete[0], 'guide') if len(complete) == 1 else (None, None)
    if advisor is None or len(partial) != 1:
        return None, None

    scene, rule, guide_labels, target_index, known = partial[0]
    mapping = advisor(scene, guide_labels, labels)
    if (mapping is None or sorted(mapping) != list(range(len(labels)))
            or any(mapping[index] != visible for index, visible in known.items())
            or (scene == 'meadow' and not _meadow_choices_match(guide_labels, labels, mapping))):
        return None, 'openai'
    index = mapping[target_index]
    if target_index not in known:
        text = normalized(labels[index])
        brown_action = _BROWN_ACTION_EVIDENCE.get(rule.label)
        if (_contradicts_action(rule.label, text) or (stage == 'red_valley_bonding'
                and not (_RED_REJECTION.search(text) and _RED_DEPARTURE.search(text)))
                or (brown_action is not None and not brown_action.search(text))):
            return None, 'openai'
    return BlueChoice(labels[index], rule.next_stage, index), 'openai'


def _meadow_candidates(labels, target):
    blue = _matches(labels, _MEADOW_BLUE)
    brown = _matches(labels, _MEADOW_BROWN)
    orange = _matches(labels, _MEADOW_ORANGE)
    if target == 'brown':
        if len(labels) not in (2, 3) or len(brown) != 1 or len(orange) != 1:
            return []
        return brown if len(blue) == len(labels) - 2 else []
    if blue:
        if len(blue) > 1 or brown or orange:
            return blue
        # The shorter label also occurs on a different encounter in the guide.
        return [choice for choice in blue if normalized(choice.label) in ('approach the blue', 'approach the blue dragon')]
    if len(labels) == 2 and len(brown) == 1:
        return orange
    return []


def blue_expected(stage, *, target='blue'):
    """Return the guide labels the route accepts at this stage."""
    return tuple(rule.label for rule in _rules_for(stage, target))


def blue_candidates(stage, labels, *, target='blue'):
    """Match visible choices against the expected stage and its menu evidence."""
    rules = _rules_for(stage, target)
    if not rules or shadow(labels):
        return []
    if stage == 'first_sighting':
        return [match for scene, rule in _FIRST_SIGHTINGS if _guide_menu_matches(scene, labels)
                for match in _matches(labels, rule)]
    if stage == 'meadow':
        return _meadow_candidates(labels, target)
    if stage in ('brown_after_sighting', 'red_after_sighting'):
        scream, walk = rules
        candidates = _matches(labels, scream)
        return _matches(labels, walk) if len(labels) == 1 and not candidates else candidates
    if stage == 'blue_dragon_cadet' and not story_matches(labels, ('Intervene and help', 'Intervene and help the cadet')):
        # "Do nothing" also appears on the later spine menu, where it is fatal.
        return []
    return [match for rule in rules for match in _matches(labels, rule)]


def _remaining_guide_choice(scene, rule, labels):
    choices = SCENES[scene]['choices']
    if len(labels) < 2 or len(labels) != len(choices):
        return []
    matched = set()
    for choice in choices:
        label = choice['label']
        if label == rule.label:
            continue
        indices = story_matches(labels, _guide_alternatives(choice, rule))
        if len(indices) != 1 or indices[0] in matched:
            return []
        matched.add(indices[0])
    remaining = set(range(len(labels))) - matched
    if len(remaining) != 1:
        return []
    index = remaining.pop()
    wording = normalized(labels[index])
    if (not wording or sum(normalized(label) == wording for label in labels) != 1
            or _contradicts_action(rule.label, labels[index])):
        return []
    return [BlueChoice(labels[index], rule.next_stage, index)]


def blue_review_candidates(stage, labels, *, target='blue'):
    """Offer an unfamiliar choice for email approval only within a verified menu."""
    if shadow(labels):
        return []
    candidates = blue_candidates(stage, labels, target=target)
    if candidates or stage == 'meadow':
        return candidates
    proven = [choice for scene, rule in _fallback_scenes(stage, target)
              for choice in _remaining_guide_choice(scene, rule, labels)]
    return proven if len(proven) == 1 else []


def choose_blue(stage, labels, *, target='blue'):
    candidates = blue_candidates(stage, labels, target=target)
    if len(candidates) != 1:
        stage_name = stage.replace('_', ' ')
        raise StoryPositionError(f'Expected one {target.title()} route option at {stage_name}, found {len(candidates)}')
    return candidates[0]


def recognized_blue_menu(stage, labels, *, target='blue'):
    """Require a complete guide menu before rechecking an unanswered review."""
    return ((stage in SCENES and not shadow(labels) and _guide_menu_matches(stage, labels)
             and len(blue_candidates(stage, labels, target=target)) == 1)
            or blue_guide_fallback(stage, labels, target=target)[0] is not None)


def recognized_post_red_meadow(labels):
    """Require the Brown and Orange choices, with an optional Blue choice."""
    choice, _ = blue_guide_fallback('meadow', labels, target='brown')
    return choice is not None
