import io
import os
from contextlib import redirect_stdout
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dragonbot.macos_service import LABEL, LEGACY_UPDATE_LABEL, manage, service_definition, validate_location


@unittest.skipIf(os.name == 'nt', 'Mac launcher requires a Unix shell')
class MacLauncherUpdates(unittest.TestCase):
    def git(self, cwd, *args):
        return subprocess.run(['git', '-c', 'user.name=Tester', '-c', 'user.email=test@example.test',
                               '-c', 'commit.gpgsign=false', *args],
                              cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.origin = root / 'source'
        self.project = root / 'Dragonkind Project'
        self.git(root, 'init', '-b', 'main', str(self.origin))
        launcher = self.origin / 'scripts/service-mac.sh'
        launcher.parent.mkdir()
        launcher.write_bytes(Path('scripts/service-mac.sh').read_bytes())
        self.git(self.origin, 'add', '.')
        self.git(self.origin, 'commit', '-m', 'First version')
        self.git(root, 'clone', str(self.origin), str(self.project))
        self.git(self.origin, 'commit', '--allow-empty', '-m', 'Updated main')
        self.calls = root / 'calls'
        bin_dir = self.project / '.venv/bin'
        bin_dir.mkdir(parents=True)
        for name, body in [('uname', 'echo Darwin'), ('python', 'echo "$@" >> "$CALLS"')]:
            executable = bin_dir / name
            executable.write_text('#!/bin/sh\n' + body + '\n')
            executable.chmod(0o755)
        self.env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'], CALLS=str(self.calls))

    def launch(self, action):
        return subprocess.run(['bash', 'scripts/service-mac.sh', action], cwd=self.project,
                              env=self.env, capture_output=True, text=True)

    def test_update_switches_to_main_and_restarts_without_touching_local_data(self):
        self.git(self.project, 'switch', '-c', 'fix/adaptive-story-recovery')
        (self.project / 'data').mkdir()
        files = {'.env': 'MAIL_PASSWORD=PRIVATE', 'data/state.json': '{"next_run": 1234}', '.DS_Store': ''}
        for name, content in files.items():
            (self.project / name).write_text(content)
        result = self.launch('update')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.project, 'branch', '--show-current'), 'main')
        self.assertEqual(self.git(self.project, 'rev-parse', 'HEAD'), self.git(self.origin, 'rev-parse', 'HEAD'))
        self.assertIn('Updated main', result.stdout)
        self.assertNotIn('PRIVATE', result.stdout + result.stderr)
        self.assertEqual(self.calls.read_text().splitlines(),
                         [f'-m dragonbot.macos_service {action}' for action in ('stop', 'start', 'status')])
        for name, content in files.items():
            self.assertEqual((self.project / name).read_text(), content)

    def test_fetch_failure_leaves_service_running_and_restart_still_works_offline(self):
        self.git(self.project, 'remote', 'remove', 'origin')
        self.assertNotEqual(self.launch('update').returncode, 0)
        self.assertFalse(self.calls.exists())
        result = self.launch('restart')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('First version', result.stdout)
        self.assertEqual([line.split()[-1] for line in self.calls.read_text().splitlines()], ['stop', 'start', 'status'])

    def test_update_preserves_uncommitted_work_and_local_commits(self):
        launcher = self.project / 'scripts/service-mac.sh'
        launcher.write_text(launcher.read_text() + '# local edits\n')
        self.assertNotEqual(self.launch('update').returncode, 0)
        self.assertTrue(launcher.read_text().endswith('# local edits\n'))
        self.git(self.project, 'commit', '-am', 'Local work')
        self.assertNotEqual(self.launch('update').returncode, 0)
        self.assertEqual(self.git(self.project, 'log', '-1', '--format=%s'), 'Local work')
        self.assertFalse(self.calls.exists())


class MacService(unittest.TestCase):
    def test_service_allows_screen_sleep_and_restarts_only_failures(self):
        definition = service_definition('/tmp/My Dragonkind Project', headless=True)
        args = definition['ProgramArguments']
        self.assertEqual(args[:3], ['/usr/bin/caffeinate', '-i', '/tmp/My Dragonkind Project/.venv/bin/python'])
        self.assertEqual(args[-2:], ['run-desktop', '--headless'])
        self.assertTrue(definition['RunAtLoad'])
        self.assertEqual(definition['KeepAlive'], {'SuccessfulExit': False})
        self.assertNotIn('StartInterval', definition)  # The Python scheduler owns per-account cooldowns.
        self.assertNotIn('EnvironmentVariables', definition)

    def test_protected_macos_folders_are_not_used_for_the_launch_agent(self):
        for folder in ('Downloads', 'Desktop', 'Documents'):
            with self.subTest(folder=folder), self.assertRaises(RuntimeError):
                validate_location('/Users/test/' + folder + '/dragonkind', '/Users/test')
        validate_location('/Users/test/Projects/dragonkind', '/Users/test')

    def test_install_writes_safe_plist_with_absolute_paths_and_no_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            project = home / 'Projects/Dragonkind Project'
            (project / '.venv/bin').mkdir(parents=True)
            (project / '.venv/bin/python').touch()
            (project / '.env').write_text('MAIL_PASSWORD=PRIVATE_TEST_VALUE')
            def launch(*args, **kwargs):
                return subprocess.CompletedProcess(args, 1 if args[0] == 'print' else 0, '', '')
            with patch('dragonbot.macos_service.platform.system', return_value='Darwin'), \
                 patch('dragonbot.macos_service.Path.home', return_value=home), \
                 patch('dragonbot.macos_service.os.getuid', return_value=501), \
                 patch('dragonbot.macos_service.launchctl', side_effect=launch) as control, \
                 redirect_stdout(io.StringIO()) as output:
                manage('install', project, headless=True)
            plist = home / 'Library/LaunchAgents' / f'{LABEL}.plist'
            definition = plistlib.loads(plist.read_bytes())
            self.assertEqual(definition['WorkingDirectory'], str(project))
            self.assertNotIn('PRIVATE_TEST_VALUE', plist.read_text() + output.getvalue())
            self.assertEqual((project / '.env').read_text(), 'MAIL_PASSWORD=PRIVATE_TEST_VALUE')
            self.assertIn(('bootstrap', 'gui/501', str(plist)), [call.args for call in control.call_args_list])

    def test_status_excludes_other_launchctl_environment_output(self):
        result = subprocess.CompletedProcess([], 0, 'state = running\nSECRET_ENV=PRIVATE\npid = 10\n', '')
        with patch('dragonbot.macos_service.platform.system', return_value='Darwin'), \
             patch('dragonbot.macos_service.launchctl', return_value=result), redirect_stdout(io.StringIO()) as output:
            manage('status', '/tmp/project')
        self.assertIn('state = running', output.getvalue())
        self.assertNotIn('PRIVATE', output.getvalue())

    def test_start_retires_the_legacy_email_helper_and_starts_the_main_service(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            project = home / 'Projects/dragonkind-git'
            agents = home / 'Library/LaunchAgents'
            agents.mkdir(parents=True)
            main_plist = agents / f'{LABEL}.plist'
            main_definition = plistlib.dumps(service_definition(project))
            main_plist.write_bytes(main_definition)
            legacy_plist = agents / f'{LEGACY_UPDATE_LABEL}.plist'
            legacy_plist.write_bytes(plistlib.dumps({'Label': LEGACY_UPDATE_LABEL}))
            legacy_target = f'gui/501/{LEGACY_UPDATE_LABEL}'
            main_target = f'gui/501/{LABEL}'
            with patch('dragonbot.macos_service.platform.system', return_value='Darwin'), \
                 patch('dragonbot.macos_service.Path.home', return_value=home), \
                 patch('dragonbot.macos_service.os.getuid', return_value=501), \
                 patch('dragonbot.macos_service.launchctl', return_value=subprocess.CompletedProcess([], 0)) as control, \
                 redirect_stdout(io.StringIO()):
                manage('start', project)
            self.assertFalse(legacy_plist.exists())
            self.assertEqual(main_plist.read_bytes(), main_definition)
            calls = [call.args for call in control.call_args_list]
            self.assertEqual(calls, [('print', legacy_target), ('bootout', legacy_target),
                                     ('enable', main_target), ('print', main_target), ('kickstart', main_target)])


if __name__ == '__main__':
    unittest.main()
