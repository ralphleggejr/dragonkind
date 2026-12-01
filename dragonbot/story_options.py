"""Keep observed story choices available for later review."""
import json
from datetime import datetime

from .core import save_state


class StoryOptionHistory:
    def __init__(self, path):
        self.path = path
        self.scenes = []
        self.seen = set()
        self.available = True
        try:
            history = json.loads(path.read_text(encoding='utf-8'))
            self.scenes = history['scenes']
            self.seen = {self.scene_key(scene) for scene in self.scenes}
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError) as error:
            self.report_error(error)

    @staticmethod
    def scene_key(scene):
        choices = tuple(sorted((choice['text'], choice['visible']) for choice in scene['options']))
        return scene['stage'], scene['route'], choices

    def report_error(self, error):
        self.available = False
        print(f'Could not save story option history at {self.path} ({type(error).__name__}).', flush=True)

    def record(self, stage, route, options):
        if not self.available or not options:
            return
        scene = {
            'stage': stage,
            'route': route,
            'recorded_at': datetime.now().astimezone().isoformat(),
            'options': [{'text': option['text'], 'visible': option['painted']} for option in options],
        }
        key = self.scene_key(scene)
        if key in self.seen:
            return
        try:
            save_state(self.path, {'scenes': [*self.scenes, scene]})
        except OSError as error:
            self.report_error(error)
            return
        self.scenes.append(scene)
        self.seen.add(key)
