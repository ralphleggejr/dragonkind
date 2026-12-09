"""The published Threshing diagram and its checklist choice references."""
import json
from pathlib import Path


GUIDE_PATH = Path(__file__).with_name('threshing_options.json')
GUIDE = json.loads(GUIDE_PATH.read_text(encoding='utf-8'))
SCENES = {scene['id']: scene for scene in GUIDE['scenes']}
FIRST_SIGHTINGS = tuple(scene for scene in GUIDE['scenes'] if scene.get('stage') == 'sighting')


def _resolve_choices(group):
    if isinstance(group, dict):
        return {key: _resolve_choices(branch) for key, branch in group.items()}
    options = []
    for option in group:
        if isinstance(option, list):
            options.append(_resolve_choices(option))
        elif isinstance(option, dict):
            choices = SCENES[option['scene']]['choices']
            choice = next(choice for choice in choices if choice['label'] == option['label'])
            options.extend((choice['label'], *choice.get('aliases', ())))
        else:
            options.append(option)
    return tuple(dict.fromkeys(options))


CHECKLIST_CHOICES = _resolve_choices(GUIDE['checklist_choices'])
