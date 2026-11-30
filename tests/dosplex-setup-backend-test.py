#!/usr/bin/env python3
# dosplex-test: tier=integration timeout=300
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""`dosplex setup-backend` (docs/setup-interface.md) and the "DosPlex Setup" menu entry, against a fake sysroot.

The same fake sysroot, fake commands and fake bundles as tests/dosplex-cli-test.py (this file loads that one). Every
test starts the helper as a process, writes its requests to standard input in one go and reads what it answered.
"""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
import importlib.machinery
import importlib.util

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'tools' / 'dosplex'


def load_module(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


cli_test = load_module('dosplex_cli_test_for_setup_backend', ROOT / 'tests' / 'dosplex-cli-test.py')
dosplex = cli_test.dosplex
ENTRY_ON = {'DOSPLEX_TEST_ENTRY': '1'}
SETUP = 'home/deck/.local/share/applications/org.dosplex.Setup.desktop'
SETUP_TEXT = """[Desktop Entry]
Type=Application
Name=DosPlex Setup
Comment=Install, update or remove DosPlex
Exec=/usr/bin/python3 /opt/dosplex/current/bin/dosplex-setup
Icon=/opt/dosplex/current/share/dosplex/icons/dosplex.png
Terminal=false
Categories=System;Settings;
StartupWMClass=org.dosplex.Setup
"""


class Answers:
    """What one helper session wrote: every line of standard output, parsed."""

    def __init__(self, proc):
        self.code, self.err, self.raw = proc.returncode, proc.stderr, proc.stdout
        self.lines = [json.loads(line) for line in proc.stdout.splitlines()]      # a line that is not JSON fails here

    @property
    def hello(self):
        return self.lines[0]

    @property
    def replies(self):
        return [line for line in self.lines[1:] if 'progress' not in line]

    @property
    def progress(self):
        return [line['progress'] for line in self.lines if 'progress' in line]


def describe(source=None):
    return {'op': 'describe', 'source': source}


def bundle_source(bundle):
    return {'bundle': str(bundle.path), 'manifest': bundle.sha256}


class Base(cli_test.Base):
    def session(self, world, *requests, raw=(), root=True, program=CLI, **extra):
        """Start the helper, send the requests (dicts) and then the raw lines, close its input, return Answers."""
        text = ''.join(json.dumps(r) + '\n' for r in requests) + ''.join(line + '\n' for line in raw)
        env = world.environment(**extra)
        if not root:
            env.pop('DOSPLEX_TEST_ROOT_UID')
        proc = subprocess.run([sys.executable, str(program), '--sysroot', str(world.tree), 'setup-backend'], input=text,
                              capture_output=True, text=True, env=env, timeout=240)
        return Answers(proc)

    def described(self, world, bundle):
        answers = self.session(world, describe(bundle_source(bundle)))
        self.assertTrue(answers.replies[0]['ok'], answers.replies[0])
        return answers.replies[0]['describe']

    def install_world(self, **options):
        world = self.world(**options)
        self.assertOk(world.install(world.bundle(), '--no-start', **ENTRY_ON))
        return world


class Protocol(Base):
    def test_the_first_line_is_hello_and_the_end_of_input_ends_it_with_exit_0(self):
        world = self.world()
        answers = self.session(world)
        self.assertEqual(answers.hello, {'hello': {'protocol': 1, 'program': dosplex.CLI_VERSION}})
        self.assertEqual(len(answers.lines), 1)
        self.assertEqual(answers.code, 0)

    def test_not_root_gives_the_usual_message_on_standard_error_and_nothing_on_standard_output(self):
        world = self.world()
        answers = self.session(world, describe(), root=False)
        self.assertNotEqual(answers.code, 0)
        self.assertEqual(answers.raw, '')
        self.assertIn('this needs root', answers.err)

    def test_a_bad_line_and_an_unknown_op_are_answered_and_the_helper_goes_on(self):
        world = self.world()
        answers = self.session(world, raw=['this is not json', '[1, 2]', '', '{"op": "dance"}', '{"nop": 1}'],
                               *[describe()])
        replies = answers.replies
        self.assertEqual(len(replies), 5)
        self.assertTrue(replies[0]['ok'])
        for reply in replies[1:]:
            self.assertIs(reply['ok'], False)
            self.assertTrue(reply['error'])
        self.assertEqual(answers.code, 0)

    def test_an_uninstall_with_nothing_to_remove_is_an_error_answer(self):
        world = self.world()
        answers = self.session(world, {'op': 'uninstall', 'options': {}})
        self.assertIs(answers.replies[0]['ok'], False)
        self.assertIn('Nothing was changed', answers.replies[0]['error'])

    def test_nothing_but_protocol_lines_reaches_standard_output_whatever_reused_code_prints(self):
        world = self.world()
        bundle = world.bundle()
        wrapper = Path(world.root) / 'wrapper.py'
        wrapper.write_text(textwrap.dedent('''
            import importlib.machinery, importlib.util, os, subprocess, sys
            loader = importlib.machinery.SourceFileLoader('dosplex_wrapped', sys.argv[1])
            spec = importlib.util.spec_from_loader('dosplex_wrapped', loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            for name in ('load_verified', 'preflight', 'ensure_library_units'):
                original = getattr(module, name)
                def noisy(*args, _original=original, _name=name, **kw):
                    print('STRAY PRINT in ' + _name)
                    sys.stdout.write('STRAY WRITE in ' + _name + '\\n')
                    os.write(1, b'STRAY RAW in ' + _name.encode() + b'\\n')
                    subprocess.run(['/bin/echo', 'STRAY CHILD in ' + _name])
                    return _original(*args, **kw)
                setattr(module, name, noisy)
            sys.exit(module.main(sys.argv[2:]))
        '''))
        requests = [describe(bundle_source(bundle)),
                    {'op': 'install', 'options': {'library': True, 'autostart': False, 'allow_untested': False}},
                    describe()]
        text = ''.join(json.dumps(r) + '\n' for r in requests)
        proc = subprocess.run([sys.executable, str(wrapper), str(CLI), '--sysroot', str(world.tree), 'setup-backend'],
                              input=text, capture_output=True, text=True, env=world.environment(), timeout=240)
        answers = Answers(proc)            # every line parses as JSON
        for line in proc.stdout.splitlines():
            self.assertTrue(line.startswith('{'), line)
        # what a describe prints, and what any function writes to descriptor 1 or a program it starts prints, goes to
        # standard error; what the install prints is what the terminal would have said, so it comes back as notes
        for where in ('load_verified', 'preflight', 'ensure_library_units'):
            self.assertIn('STRAY RAW in ' + where, proc.stderr)
            self.assertIn('STRAY CHILD in ' + where, proc.stderr)
        self.assertIn('STRAY PRINT in load_verified', proc.stderr)
        self.assertIn('STRAY PRINT in ensure_library_units', '\n'.join(answers.replies[1]['result']['notes']))
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertEqual(answers.code, 0)

    def test_an_unexpected_exception_is_an_error_answer_without_a_traceback(self):
        world = self.world()
        wrapper = Path(world.root) / 'boom.py'
        wrapper.write_text(textwrap.dedent('''
            import importlib.machinery, importlib.util, sys
            loader = importlib.machinery.SourceFileLoader('dosplex_boom', sys.argv[1])
            spec = importlib.util.spec_from_loader('dosplex_boom', loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            def boom(*args, **kw):
                raise KeyError('nobody expected this')
            module.setup_device = boom
            sys.exit(module.main(sys.argv[2:]))
        '''))
        text = json.dumps(describe()) + '\n'
        proc = subprocess.run([sys.executable, str(wrapper), str(CLI), '--sysroot', str(world.tree), 'setup-backend'],
                              input=text, capture_output=True, text=True, env=world.environment(), timeout=60)
        answers = Answers(proc)
        self.assertIs(answers.replies[0]['ok'], False)
        self.assertIn('unexpected KeyError', answers.replies[0]['error'])
        self.assertNotIn('Traceback', proc.stdout)
        self.assertEqual(answers.code, 0)


class Describe(Base):
    def test_without_a_source_on_a_clean_system(self):
        world = self.world()
        answers = self.session(world, describe())
        reply = answers.replies[0]
        self.assertTrue(reply['ok'])
        found = reply['describe']
        self.assertEqual((found['installed'], found['source'], found['action'], found['untested'], found['uninstall']),
                         (None, None, None, None, None))
        self.assertIs(found['can_install'], False)
        self.assertEqual(found['device']['os'], 'SteamOS 3.9.2')
        self.assertEqual(found['options']['autostart'], {'available': True, 'value': False})
        self.assertEqual(found['options']['library'], {'available': True, 'value': True})
        self.assertTrue(found['checks'])
        for check in found['checks']:
            self.assertEqual(sorted(check), ['id', 'level', 'text'])
            self.assertIn(check['level'], ('ok', 'warning', 'problem'))
        self.assertNothingChanged(world)

    def test_an_open_main_home_is_a_problem_and_stops_the_install(self):
        world = self.world()
        bundle = world.bundle()
        (world.tree / 'home/deck').chmod(0o755)
        found = self.described(world, bundle)
        self.assertIs(found['can_install'], False)
        (check,) = [c for c in found['checks'] if c['id'] == 'main-user']
        self.assertEqual(check['level'], 'problem')
        self.assertIn('/home/deck', check['text'])

    def test_the_device_name_comes_from_the_product_name(self):
        world = self.world()
        world.write('sys/class/dmi/id/product_name', 'Jupiter\n')
        self.assertEqual(self.session(world, describe()).replies[0]['describe']['device'],
                         {'name': 'Steam Deck', 'os': 'SteamOS 3.9.2'})
        world.write('sys/class/dmi/id/product_name', 'Fremont\n')
        self.assertEqual(self.session(world, describe()).replies[0]['describe']['device']['name'], 'Steam Machine')
        world.write('sys/class/dmi/id/product_name', 'Some Mini PC\n')
        self.assertEqual(self.session(world, describe()).replies[0]['describe']['device']['name'], 'Some Mini PC')

    def test_without_a_source_on_an_installed_system(self):
        world = self.install_world()
        found = self.session(world, describe()).replies[0]['describe']
        self.assertEqual(found['installed'], {'version': '0.1.0-test', 'running': False, 'library': False,
                                              'autostart': False})
        self.assertIsNone(found['action'])

    def test_a_good_bundle_is_described_and_nothing_changes(self):
        world = self.world()
        bundle = world.bundle()
        world.reset_baseline()
        found = self.described(world, bundle)
        self.assertEqual(found['source'], {'version': '0.1.0-test', 'approved_by': 'manifest'})
        self.assertEqual(found['action'], 'install')
        self.assertIs(found['can_install'], True)
        self.assertIsNone(found['untested'])
        self.assertNotIn('problem', [c['level'] for c in found['checks']])
        self.assertIn('steam-client', [c['id'] for c in found['checks']])
        self.assertNothingChanged(world)

    def test_a_bad_manifest_digest_is_an_error_answer_and_the_helper_lives_on(self):
        world = self.world()
        bundle = world.bundle()
        answers = self.session(world, describe({'bundle': str(bundle.path), 'manifest': '0' * 64}),
                               describe(bundle_source(bundle)), {'op': 'install', 'options': {}},
                               describe({'bundle': str(bundle.path), 'manifest': '0' * 64}), {'op': 'install', 'options': {}})
        bad, good, installed, bad_again, refused = answers.replies
        self.assertIs(bad['ok'], False)
        self.assertTrue(bad['error'])
        self.assertTrue(good['ok'])
        self.assertTrue(installed['ok'], installed)
        self.assertIs(bad_again['ok'], False)
        self.assertIs(refused['ok'], False)            # a failed describe forgets the source
        self.assertEqual(answers.code, 0)

    def test_a_source_that_is_not_one_is_an_error_answer(self):
        world = self.world()
        answers = self.session(world, describe('somewhere'), describe({}), describe({'bundle': '/nonexistent', 'manifest': 'a' * 64}),
                               describe({'release': 3}))
        for reply in answers.replies:
            self.assertIs(reply['ok'], False, reply)
            self.assertTrue(reply['error'])

    def test_the_action_is_install_update_or_reinstall(self):
        world = self.world()
        bundle = world.bundle()
        self.assertEqual(self.described(world, bundle)['action'], 'install')
        self.assertOk(world.install(bundle, '--no-start', **ENTRY_ON))
        found = self.described(world, bundle)
        self.assertEqual(found['action'], 'reinstall')
        self.assertEqual(found['installed']['version'], '0.1.0-test')
        newer = world.bundle('newer', version='0.1.0-next')
        found = self.described(world, newer)
        self.assertEqual((found['action'], found['source']['version']), ('update', '0.1.0-next'))

    def test_untested_versions_are_a_word_to_ask_for_and_not_a_problem(self):
        world = self.world()
        bundle = world.bundle(tested_versions=cli_test.tested(gamescope=['9.9.9']))
        found = self.described(world, bundle)
        self.assertIs(found['can_install'], True)
        self.assertEqual(list(found['untested']), ['text'])
        self.assertIn('Gamescope', found['untested']['text'])
        self.assertIn('may still work', found['untested']['text'])
        by_id = {c['id']: c['level'] for c in found['checks']}
        self.assertEqual(by_id['gamescope'], 'warning')
        self.assertNotIn('problem', by_id.values())

    def test_a_real_failure_stops_the_install_whatever_else_is_said(self):
        world = self.world()
        bundle = world.bundle(tested_versions=cli_test.tested(gamescope=['9.9.9']))
        (world.tree / 'dev/uinput').unlink()
        found = self.described(world, bundle)
        self.assertIs(found['can_install'], False)
        self.assertEqual({c['id']: c['level'] for c in found['checks']}['devices'], 'problem')
        self.assertIsNotNone(found['untested'])

    def test_an_interrupted_operation_is_a_problem_and_not_an_install(self):
        world = self.world()
        bundle = world.bundle()
        crashed = world.install(bundle, '--no-start', DOSPLEX_TEST_CRASH_AT='install:done:guest')
        self.assertNotEqual(crashed.code, 0)
        found = self.described(world, bundle)
        self.assertIs(found['can_install'], False)
        self.assertIn('problem', [c['level'] for c in found['checks']])


class Options(Base):
    STORE = {'bin/dosplex-game-store.py': cli_test.FAKE_STORE.encode()}

    def store_world(self):
        world = self.world()
        (world.tree / 'etc/udev/rules.d').mkdir(parents=True)
        (world.tree / 'etc/systemd/system/multi-user.target.wants').mkdir()
        (world.tree / 'etc/systemd/system/timers.target.wants').mkdir()
        world.reset_baseline()
        return world

    def install_request(self, **options):
        return {'op': 'install', 'options': options}

    def test_the_library_is_a_choice_on_a_first_install_and_fixed_over_an_install(self):
        world = self.store_world()
        bundle = world.bundle(extra=self.STORE)
        first = self.described(world, bundle)
        self.assertEqual(first['options']['library'], {'available': True, 'value': True})
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(library=True))
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertTrue(answers.replies[1]['result']['installed']['library'])
        self.assertEqual(world.state()['game_store'], '/home/dosplex-library')
        again = self.described(world, bundle)
        self.assertEqual(again['options']['library'], {'available': False, 'value': True})
        self.assertEqual(again['installed']['library'], True)

    def test_an_install_over_an_install_without_the_library_keeps_it_off(self):
        world = self.store_world()
        self.assertOk(world.install(world.bundle(extra=self.STORE), '--no-start', '--no-library'))
        found = self.described(world, world.bundle('newer', version='0.1.0-next', extra=self.STORE))
        self.assertEqual(found['options']['library'], {'available': False, 'value': False})
        answers = self.session(world, describe(bundle_source(world.bundle('newer', version='0.1.0-next', extra=self.STORE))),
                               self.install_request(library=True))
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertNotIn('game_store', world.state())           # "on" is ignored where it is not available

    def test_the_terminal_install_and_the_helper_leave_the_same_state(self):
        for library in (True, False):
            with self.subTest(library=library):
                terminal = self.store_world()
                self.assertOk(terminal.install(terminal.bundle(extra=self.STORE), '--no-start', *(() if library else ('--no-library',))))
                helper = self.store_world()
                bundle = helper.bundle(extra=self.STORE)
                answers = self.session(helper, describe(bundle_source(bundle)), self.install_request(library=library))
                self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
                first, second = terminal.state(), helper.state()
                for state in (first, second):
                    for key in ('installed_utc', 'cli'):
                        state.pop(key, None)
                self.assertEqual(second, first)
                self.assertEqual('game_store' in second, library)
                self.assertEqual(sorted(helper.snapshot()), sorted(terminal.snapshot()))

    def test_untested_versions_need_the_word_and_then_install(self):
        world = self.world()
        bundle = world.bundle(tested_versions=cli_test.tested(gamescope=['9.9.9']))
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(allow_untested=False))
        refused = answers.replies[1]
        self.assertIs(refused['ok'], False)
        self.assertIn('Nothing was changed', refused['error'])
        self.assertNotIn('--allow-untested', refused['error'])
        self.assertFalse((world.tree / 'opt/dosplex/current').exists())
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(allow_untested=True))
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertEqual(world.state()['untested'], ['gamescope'])

    def test_a_real_failure_is_an_error_answer_with_notes_and_changes_nothing(self):
        world = self.world()
        bundle = world.bundle()
        (world.tree / 'dev/uinput').unlink()
        world.reset_baseline()
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(allow_untested=True))
        failed = answers.replies[1]
        self.assertIs(failed['ok'], False)
        self.assertIn('preflight failed', failed['error'])
        self.assertEqual(failed['notes'], [])
        self.assertNothingChanged(world)

    def test_autostart_on_is_written_and_the_present_state_is_what_describe_shows(self):
        world = self.world()
        bundle = world.bundle()
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(autostart=True), describe(bundle_source(bundle)))
        installed = answers.replies[1]
        self.assertTrue(installed['ok'], installed)
        self.assertTrue(installed['result']['installed']['autostart'])
        self.assertIs(world.state()['autostart'], True)
        self.assertEqual(answers.replies[2]['describe']['options']['autostart'], {'available': True, 'value': True})
        self.assertTrue(any('starts at every boot' in note for note in installed['result']['notes']))
        # and off again, through a second install that asks for it
        again = self.session(world, describe(bundle_source(bundle)), self.install_request(autostart=False))
        self.assertTrue(again.replies[1]['ok'], again.replies[1])
        self.assertFalse(world.state().get('autostart'))

    def test_a_failing_autostart_change_leaves_the_install_a_success_with_a_note(self):
        world = self.world()
        bundle = world.bundle()
        unit = world.tree / 'etc/systemd/system'
        (unit / 'dosplex-autostart.service').write_text('[Unit]\nDescription=somebody else\'s\n')
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request(autostart=True))
        reply = answers.replies[1]
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(world.state()['version'], '0.1.0-test')
        self.assertFalse(reply['result']['installed']['autostart'])
        self.assertTrue(any('could not be turned on' in note for note in reply['result']['notes']), reply['result']['notes'])

    def test_an_install_without_a_describe_is_an_error_answer(self):
        world = self.world()
        answers = self.session(world, self.install_request(), self.install_request(library=True))
        for reply in answers.replies:
            self.assertIs(reply['ok'], False)
            self.assertTrue(reply['error'])
        self.assertNothingChanged(world)

    def test_notes_keep_what_matters_after_the_fact_and_drop_the_chatter(self):
        world = self.store_world()
        bundle = world.bundle(extra=self.STORE)
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request())
        notes = answers.replies[1]['result']['notes']
        text = '\n'.join(notes)
        self.assertIn('The shared game library is on', text)
        self.assertIn('You can start DosPlex:\n  in a terminal', text)
        for chatter in ('Verified', 'Precheck', 'Installed DosPlex'):
            self.assertNotIn(chatter, text)

    def test_progress_lines_are_well_formed_and_the_final_line_comes_last(self):
        world = self.world()
        bundle = world.bundle()
        answers = self.session(world, describe(bundle_source(bundle)), self.install_request())
        self.assertTrue(answers.progress)
        for line in answers.progress:
            self.assertEqual(sorted(line), ['done', 'of', 'text'])
            self.assertIsInstance(line['done'], int)
            self.assertIsInstance(line['of'], int)
            self.assertTrue(0 <= line['done'] <= line['of'])
            self.assertTrue(line['text'])
        self.assertIn('result', answers.lines[-1])
        self.assertEqual(answers.progress[-1]['done'], answers.progress[-1]['of'])
        last_progress = max(i for i, line in enumerate(answers.lines) if 'progress' in line)
        self.assertLess(last_progress, len(answers.lines) - 1)

    def test_a_later_describe_after_an_operation_shows_the_new_state(self):
        world = self.world()
        bundle = world.bundle()
        answers = self.session(world, describe(), describe(bundle_source(bundle)), self.install_request(), describe())
        self.assertIsNone(answers.replies[0]['describe']['installed'])
        self.assertIsNone(answers.replies[1]['describe']['installed'])
        self.assertTrue(answers.replies[2]['ok'], answers.replies[2])
        self.assertEqual(answers.replies[3]['describe']['installed']['version'], '0.1.0-test')


class ProgressText(unittest.TestCase):
    """The progress of a transaction, read the way the helper reads it."""

    def line(self, plan, done, ended=None, committed=True):
        records = [{'kind': 'begin', 'op': 'install', 'i': 0}]
        for step in ('defaults', 'stage') + tuple(done):
            records += [{'kind': 'intent', 'step': step, 'data': {}}, {'kind': 'done', 'step': step, 'data': {}}]
        if committed:
            records.append({'kind': 'commit', 'plan': [{'step': s, 'data': {}} for s in plan]})
        if ended:
            records.append({'kind': 'end', 'outcome': ended})
        tx = dosplex.Tx(None, '0001-install.jsonl', records, None)
        return dosplex.SetupProgress.line(tx)

    def test_steps_are_counted_and_named(self):
        plan = ['release', 'guest', 'current', 'state', 'prune']
        self.assertEqual(self.line(plan, ('release',)), {'done': 3, 'of': 7, 'text': 'Creating the Guest account'})
        self.assertEqual(self.line(plan, ()), {'done': 2, 'of': 7, 'text': 'Installing the release'})
        self.assertEqual(self.line(plan, plan, ended='complete'), {'done': 7, 'of': 7, 'text': 'Finishing up'})

    def test_an_unknown_step_is_working(self):
        self.assertEqual(self.line(['something-new'], ())['text'], 'Working…')

    def test_no_transaction_yet_is_the_check_of_the_files(self):
        self.assertEqual(dosplex.SetupProgress.line(None)['text'], 'Checking the files')

    def test_every_step_the_install_plan_can_have_has_a_text(self):
        for step in ('release', 'guest-group:audio', 'guest', 'current', 'cli', 'state', 'prune', 'defaults', 'stage'):
            self.assertNotEqual(self.line([step], ())['text'] if step not in ('defaults', 'stage') else 'x', 'Working…', step)
            self.assertIn(step.split(':')[0], dosplex.SETUP_STEP_TEXT)


class MenuEntry(Base):
    def test_an_install_writes_it_and_uninstall_takes_it_away(self):
        world = self.world()
        self.assertOk(world.install(world.bundle(), '--no-start', **ENTRY_ON))
        path = world.tree / SETUP
        self.assertEqual(path.read_text(), SETUP_TEXT)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        self.assertTrue((world.tree / 'home/deck/.local/share/applications/dosplex.desktop').is_file())
        self.assertOk(world.run('uninstall'))
        self.assertFalse(os.path.lexists(path))
        self.assertFalse((world.tree / 'home/deck/.local/share/applications').exists())

    def test_no_launcher_for_setup_is_put_on_the_desktop(self):
        world = self.world()
        (world.tree / 'home/deck/Desktop').mkdir()
        self.assertOk(world.install(world.bundle(), '--no-start', **ENTRY_ON))
        self.assertEqual(sorted(p.name for p in (world.tree / 'home/deck/Desktop').iterdir()), ['DosPlex.desktop'])

    def test_a_file_the_user_changed_is_left_alone_by_an_install_and_by_what_removes_the_entry(self):
        world = self.install_world()
        mine = '[Desktop Entry]\nName=DosPlex Setup, my way\nExec=/bin/true\n'
        path = world.tree / SETUP
        path.write_text(mine)
        self.assertOk(world.install(world.bundle(), '--no-start', **ENTRY_ON))
        self.assertEqual(path.read_text(), mine)
        self.assertOk(world.run('entry', 'off'))
        self.assertEqual(path.read_text(), mine)
        self.assertOk(world.run('uninstall'))
        self.assertEqual(path.read_text(), mine)

    def test_an_update_writes_it_where_it_is_missing_or_an_earlier_text_of_ours(self):
        world = self.install_world()
        path = world.tree / SETUP
        path.unlink()                                                  # what a device from alpha.7 looks like
        self.assertOk(world.install(world.bundle('newer', version='0.1.0-next'), '--no-start', **ENTRY_ON))
        self.assertEqual(path.read_text(), SETUP_TEXT)
        self.assertEqual(world.run('entry', 'status').out.strip(), "Start from Steam's library: ready, not yet added to Steam's library (sudo %s entry on adds it)" % (world.tree / 'opt/dosplex/bin/dosplex'))

    def test_a_menu_entry_that_is_missing_does_not_make_the_status_say_not_set_up(self):
        world = self.install_world()
        (world.tree / SETUP).unlink()
        self.assertIn('ready', world.run('entry', 'status').out)
        self.assertOk(world.run('entry', 'on'))
        self.assertEqual((world.tree / SETUP).read_text(), SETUP_TEXT)

    def test_the_helper_writes_it_too(self):
        world = self.world()
        bundle = world.bundle()
        answers = self.session(world, describe(bundle_source(bundle)), {'op': 'install', 'options': {}}, **ENTRY_ON)
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertEqual((world.tree / SETUP).read_text(), SETUP_TEXT)

    def test_an_entry_that_is_turned_off_takes_the_menu_entry_with_it_and_an_install_does_not_bring_it_back(self):
        world = self.install_world()
        self.assertOk(world.run('entry', 'off'))
        self.assertFalse(os.path.lexists(world.tree / SETUP))
        self.assertOk(world.install(world.bundle(), '--no-start', **ENTRY_ON))
        self.assertFalse(os.path.lexists(world.tree / SETUP))


HOME = '/' + 'home'
PLAIN_UNINSTALL = ("Uninstalling DosPlex.\nDosPlex is uninstalled.\nGuest's account and home were kept: " + HOME + "/guest\n"
                   "To remove them later, take the dosplex program out of a release archive as for an install and run: "
                   "sudo ./dosplex-VERSION/dosplex uninstall --remove-guest\n"
                   "DosPlex's settings and its record that it created Guest stay in /var/lib/dosplex. They go away when "
                   "you remove Guest.\n")
STATUS = {'config': {'mode': 'on'}, 'apps': {'620': {'appid': '620', 'name': 'Portal 2', 'shared_by': 'deck'},
                                             '70': {'appid': '70', 'name': 'Half-Life', 'shared_by': 'deck'},
                                             '10': {'appid': '10', 'name': 'Counter-Strike', 'shared_by': 'guest'}}}
STORE = {'bin/dosplex-game-store.py': cli_test.FAKE_STORE.encode()}


def uninstall_request(*accounts, give_games_back=False):
    return {'op': 'uninstall', 'options': {'give_games_back': give_games_back, 'remove_accounts': list(accounts)}}


class UninstallBase(Base):
    def plain_world(self, *flags):
        world = self.world()
        self.assertOk(world.install(world.bundle(), '--no-start', *flags))
        return world

    def quad_world(self):
        world = self.plain_world()
        self.assertOk(world.run('start', '--quadplex'))
        self.assertOk(world.run('stop'))
        return world

    def library_world(self):
        world = self.world()
        (world.tree / 'etc/udev/rules.d').mkdir(parents=True)
        (world.tree / 'etc/systemd/system/multi-user.target.wants').mkdir()
        (world.tree / 'etc/systemd/system/timers.target.wants').mkdir()
        self.assertOk(world.install(world.bundle(extra=STORE), '--no-start'))
        self.assertIn('game_store', world.state())
        world.reset_baseline()
        return world

    def uninstall_view(self, world):
        return self.session(world, describe()).replies[0]['describe']['uninstall']

    def homes(self, world):
        return sorted(n for n in ('guest', 'guest2', 'guest3') if (world.tree / 'home' / n).is_dir())


class DescribeUninstall(UninstallBase):
    def test_nothing_installed_and_nothing_left_is_null(self):
        self.assertIsNone(self.uninstall_view(self.world()))

    def test_installed_with_the_library_off_and_only_guest(self):
        world = self.plain_world('--no-library')
        self.assertEqual(self.uninstall_view(world), {
            'library': None, 'accounts': [{'user': 'guest', 'label': 'Guest', 'home': HOME + '/guest', 'extra': False}],
            'foreign_guest': False, 'kept_accounts_only': False})

    def test_a_source_in_the_same_describe_fills_it_too(self):
        world = self.plain_world()
        bundle = world.bundle('again')
        found = self.described(world, bundle)
        self.assertEqual([a['user'] for a in found['uninstall']['accounts']], ['guest'])

    def test_the_library_on_counts_the_stored_games_and_names_absent_disks(self):
        world = self.library_world()
        (world.fake / 'store-status.json').write_text(json.dumps(STATUS))
        self.assertEqual(self.uninstall_view(world)['library'], {'games': {'deck': 2, 'guest': 1}, 'absent_disks': []})
        status = dict(STATUS, disks=[{'root': '/run/media/deck/USB/dosplex-library/disk', 'mount': '/run/media/deck/USB',
                                      'present': False, 'reason': 'not mounted'}])
        (world.fake / 'store-status.json').write_text(json.dumps(status))
        library = self.uninstall_view(world)['library']
        self.assertEqual(library['absent_disks'], ['/run/media/deck/USB'])
        self.assertEqual(world.snapshot(exclude=()), world.initial_full)

    def test_a_status_that_cannot_be_read_gives_an_empty_library(self):
        world = self.library_world()
        (world.fake / 'store-status.json').write_text('this is not json')
        self.assertEqual(self.uninstall_view(world)['library'], {'games': {}, 'absent_disks': []})

    def test_guest_comes_first_and_the_extra_accounts_follow(self):
        world = self.quad_world()
        view = self.uninstall_view(world)
        self.assertEqual([(a['user'], a['label'], a['extra']) for a in view['accounts']],
                         [('guest', 'Guest', False), ('guest2', 'guest2', True), ('guest3', 'guest3', True)])
        self.assertEqual(view['accounts'][1]['home'], HOME + '/guest2')

    def test_a_guest_that_was_there_before_dosplex_is_foreign_and_not_listed(self):
        world = self.world()
        cli_test.add_guest(world)
        self.assertOk(world.install(world.bundle(), '--no-start', '--adopt-guest-strip-groups'))
        self.assertEqual(self.uninstall_view(world), {'library': None, 'accounts': [], 'foreign_guest': True,
                                                      'kept_accounts_only': False})

    def test_accounts_left_by_an_uninstall_are_all_that_is_left(self):
        world = self.quad_world()
        self.assertOk(world.run('uninstall'))
        self.assertEqual(self.session(world, describe()).replies[0]['describe']['installed'], None)
        view = self.uninstall_view(world)
        self.assertTrue(view['kept_accounts_only'])
        self.assertEqual([a['user'] for a in view['accounts']], ['guest', 'guest2', 'guest3'])
        self.assertIsNone(view['library'])


class UninstallOp(UninstallBase):
    def test_keep_everything(self):
        world = self.plain_world()
        answers = self.session(world, uninstall_request())
        reply = answers.replies[0]
        self.assertTrue(reply['ok'], reply)
        self.assertIsNone(reply['result']['installed'])
        self.assertFalse((world.tree / 'opt/dosplex').exists())
        self.assertEqual(self.homes(world), ['guest'])
        text = '\n'.join(reply['result']['notes'])
        self.assertIn("Guest's account and home were kept: " + HOME + "/guest", text)
        self.assertNotIn('Uninstalling DosPlex.', text)
        self.assertEqual(answers.code, 0)

    def test_remove_the_extras_and_keep_guest(self):
        world = self.quad_world()
        reply = self.session(world, uninstall_request('guest2', 'guest3')).replies[0]
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(self.homes(world), ['guest'])

    def test_remove_all(self):
        world = self.quad_world()
        reply = self.session(world, uninstall_request('guest', 'guest2', 'guest3')).replies[0]
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(self.homes(world), [])
        self.assertIn("Guest's account and home were removed", '\n'.join(reply['result']['notes']))

    def test_remove_guest_only_keeps_the_extras(self):
        world = self.quad_world()
        self.assertTrue(self.session(world, uninstall_request('guest')).replies[0]['ok'])
        self.assertEqual(self.homes(world), ['guest2', 'guest3'])

    def test_an_unknown_account_is_refused_and_nothing_changes(self):
        world = self.quad_world()
        world.reset_baseline()
        for names in (['deck'], ['guest', 'nobody']):
            reply = self.session(world, uninstall_request(*names)).replies[0]
            self.assertIs(reply['ok'], False)
            self.assertIn('Nothing was changed', reply['error'])
            self.assertEqual(reply['notes'], [])
        self.assertEqual(world.snapshot(exclude=()), world.initial_full)
        self.assertEqual(world.state()['version'], '0.1.0-test')

    def test_accounts_that_are_not_a_list_of_names_are_refused(self):
        world = self.plain_world()
        for value in ('guest', [1], {'guest': True}, None):
            request = {'op': 'uninstall', 'options': {'remove_accounts': value}}
            reply = self.session(world, request).replies[0]
            if value is None:
                self.assertIs(reply['ok'], False)
            else:
                self.assertIs(reply['ok'], False, value)
                self.assertIn('Nothing was changed', reply['error'])
        self.assertEqual(world.state()['version'], '0.1.0-test')

    def test_the_library_on_without_the_word_is_refused(self):
        world = self.library_world()
        reply = self.session(world, uninstall_request()).replies[0]
        self.assertIs(reply['ok'], False)
        self.assertIn('shared game library is on', reply['error'])
        self.assertIn('Nothing was changed', reply['error'])
        self.assertEqual(world.snapshot(exclude=()), world.initial_full)
        self.assertEqual(world.events('library-leave'), [])

    def test_the_library_on_with_the_word_gives_the_games_back_and_removes_dosplex(self):
        world = self.library_world()
        answers = self.session(world, uninstall_request(give_games_back=True))
        reply = answers.replies[0]
        self.assertTrue(reply['ok'], reply)
        self.assertIn('Every shared game is back with its account.', reply['result']['notes'])
        self.assertTrue(world.events('library-leave'))
        self.assertFalse((world.tree / 'opt/dosplex').exists())
        self.assertEqual(answers.progress[0]['text'], 'Giving the shared games back')

    def test_a_disk_that_is_not_connected_is_refused(self):
        world = self.library_world()
        status = dict(STATUS, disks=[{'root': '/run/media/deck/USB/dosplex-library/disk', 'mount': '/run/media/deck/USB',
                                      'present': False, 'reason': 'not mounted'}])
        (world.fake / 'store-status.json').write_text(json.dumps(status))
        reply = self.session(world, uninstall_request(give_games_back=True)).replies[0]
        self.assertIs(reply['ok'], False)
        self.assertIn('not connected: /run/media/deck/USB', reply['error'])
        self.assertIn('Nothing was changed', reply['error'])
        self.assertEqual(world.events('library-leave'), [])
        self.assertEqual(world.state()['version'], '0.1.0-test')

    def test_when_only_kept_accounts_are_left_one_can_still_be_removed(self):
        world = self.quad_world()
        self.assertOk(world.run('uninstall'))
        reply = self.session(world, uninstall_request('guest2')).replies[0]
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(self.homes(world), ['guest', 'guest3'])
        view = self.uninstall_view(world)
        self.assertEqual([a['user'] for a in view['accounts']], ['guest', 'guest3'])

    def test_progress_is_well_formed_and_the_final_line_comes_last(self):
        world = self.quad_world()
        answers = self.session(world, uninstall_request('guest2'))
        self.assertTrue(answers.progress)
        for line in answers.progress:
            self.assertEqual(sorted(line), ['done', 'of', 'text'])
            self.assertTrue(0 <= line['done'] <= line['of'])
            self.assertTrue(line['text'])
        self.assertEqual(answers.progress[-1]['done'], answers.progress[-1]['of'])
        self.assertIn('result', answers.lines[-1])
        self.assertTrue(all('progress' in line for line in answers.lines[1:-1]))

    def test_the_helper_that_runs_from_the_installed_program_survives_the_uninstall(self):
        world = self.plain_world()
        program = world.tree / 'opt/dosplex/bin/dosplex'
        self.assertTrue(program.is_file())
        answers = self.session(world, describe(), uninstall_request(), describe(), describe(), program=program)
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertFalse(program.exists())
        for reply in answers.replies[2:]:
            self.assertTrue(reply['ok'], reply)
            self.assertIsNone(reply['describe']['installed'])
        self.assertTrue(answers.replies[2]['describe']['uninstall']['kept_accounts_only'])
        self.assertNotIn('Traceback', answers.err)
        self.assertEqual(answers.code, 0)

    def test_the_terminal_uninstall_says_what_it_said_before_the_split(self):
        world = self.plain_world()
        result = world.run('uninstall')
        self.assertOk(result)
        self.assertEqual(result.out.replace(str(world.tree), 'TREE'), PLAIN_UNINSTALL)
        self.assertEqual(result.err, '')


class ProgressTextUninstall(unittest.TestCase):
    def test_step_texts(self):
        text = dosplex.setup_uninstall_text
        self.assertEqual(text({'step': 'remove-autostart', 'data': {}}), 'Turning off the start at boot')
        self.assertEqual(text({'step': 'remove-entry', 'data': {}}), 'Removing DosPlex from the menus')
        self.assertEqual(text({'step': 'stop-session', 'data': {}}), 'Stopping DosPlex')
        self.assertEqual(text({'step': 'quad-account:guest2', 'data': {'user': 'guest2', 'action': 'remove'}}),
                         'Removing the account guest2')
        self.assertEqual(text({'step': 'guest', 'data': {'user': 'guest', 'action': 'keep'}}), 'Keeping the account guest')
        for step in ('remove-cli', 'remove-current', 'remove-release:0.1', 'remove-opt'):
            self.assertEqual(text({'step': step, 'data': {}}), 'Removing the program files')
        self.assertEqual(text({'step': 'remove-state', 'data': {}}), 'Working…')


class PlayersLine(Base):
    def test_a_kept_extra_account_is_said_to_be_made_by_dosplex_after_a_new_install(self):
        world = self.world()
        self.assertOk(world.install(world.bundle(), '--no-start'))
        self.assertOk(world.run('start', '--quadplex'))
        self.assertOk(world.run('stop'))
        self.assertOk(world.run('uninstall'))
        self.assertOk(world.install(world.bundle(), '--no-start'))
        lines = {line.split()[0]: line for line in world.run('players').out.splitlines()[1:]}
        for key in ('player3', 'player4'):
            self.assertIn('exists, created by DosPlex', lines[key])
        self.assertIn('exists, created by DosPlex', lines['guest'])

    def test_an_account_the_journal_does_not_know_stays_not_created_by_dosplex(self):
        world = self.world()
        passwd = world.tree / 'etc/passwd'
        passwd.write_text(passwd.read_text() + 'guest2:x:1700:1700::' + HOME + '/guest2:/bin/bash\n')
        (world.tree / 'home/guest2').mkdir()
        self.assertOk(world.install(world.bundle(), '--no-start'))
        lines = {line.split()[0]: line for line in world.run('players').out.splitlines()[1:]}
        self.assertIn('exists, not created by DosPlex', lines['player3'])


class SignedRelease(Base):
    """A release archive is verified by its signature, with the program that has the test key pinned."""

    @classmethod
    def setUpClass(cls):
        cls.updates = load_module('dosplex_update_test_for_setup_backend', ROOT / 'tests' / 'dosplex-update-test.py')
        cls.fixtures = cls.updates.Fixtures()

    @classmethod
    def tearDownClass(cls):
        cls.fixtures.cleanup()

    def test_a_signed_release_is_approved_by_its_signature_and_installs(self):
        world = self.world()
        one = self.fixtures.releases['one']
        source = {'release': str(one.archive), 'signature': None}
        answers = self.session(world, describe(source), {'op': 'install', 'options': {}}, describe(source),
                               program=self.fixtures.program)
        found = answers.replies[0]['describe']
        self.assertEqual(found['source'], {'version': '0.2.0-a', 'approved_by': 'signature'})
        self.assertEqual(found['action'], 'install')
        self.assertTrue(answers.replies[1]['ok'], answers.replies[1])
        self.assertEqual(world.state()['signed'], {'key_id': self.fixtures.key.key_id, 'sequence': 100})
        self.assertEqual(answers.replies[2]['describe']['action'], 'reinstall')

    def test_a_release_without_its_signature_is_an_error_answer(self):
        world = self.world()
        one = self.fixtures.releases['one']
        folder = Path(world.root) / 'download'
        folder.mkdir()
        (folder / one.archive.name).write_bytes(one.archive.read_bytes())
        answers = self.session(world, describe({'release': str(folder / one.archive.name), 'signature': None}),
                               program=self.fixtures.program)
        self.assertIs(answers.replies[0]['ok'], False)
        self.assertIn('signature', answers.replies[0]['error'])


if __name__ == '__main__':
    unittest.main()
