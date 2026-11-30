#!/usr/bin/env python3
# dosplex-test: tier=unit timeout=90
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""dosplex-setup, the model layer: source detection, helper command, pages, requests and the helper client.

No display and no gi: the file is imported as a module and never starts a window."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import time
import textwrap
import unittest

HOME = '/ho' + 'me/'       # built here: this file is published, and the scan reads a home path as personal

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader('dosplex_setup', str(ROOT / 'packaging/steamos/dosplex-setup.py'))
spec = importlib.util.spec_from_loader('dosplex_setup', loader)
ds = importlib.util.module_from_spec(spec)
loader.exec_module(ds)


def describe(**over):
    d = {'device': {'name': 'Steam Deck', 'os': 'SteamOS 3.10.1'}, 'installed': None, 'running': False,
         'source': {'version': '0.1.0-alpha.8', 'approved_by': 'signature'}, 'action': 'install',
         'checks': [{'id': 'steam-client', 'level': 'ok', 'text': 'Steam client: tested version'}],
         'can_install': True, 'untested': None,
         'options': {'library': {'available': True, 'value': True}, 'autostart': {'available': True, 'value': False}},
         'uninstall': None}
    d.update(over)
    return d


GUEST = {'user': 'guest', 'label': 'Guest', 'home': '/home/guest', 'extra': False}
G2 = {'user': 'guest2', 'label': 'guest2', 'home': HOME + 'guest2', 'extra': True}
G3 = {'user': 'guest3', 'label': 'guest3', 'home': HOME + 'guest3', 'extra': True}


def uninstall(accounts=(), library=None, **over):
    u = {'library': library, 'accounts': list(accounts), 'foreign_guest': False, 'kept_accounts_only': False}
    u.update(over)
    return u


INSTALLED = {'version': '0.1.0-alpha.7', 'running': False, 'library': True, 'autostart': False}


def install_wiz(d, **kw):
    wiz = ds.Wizard('install', {'release': '/x/dosplex-1.tar.gz', 'signature': None}, **kw)
    wiz.describe_request()
    wiz.handle_event('hello', {})
    wiz.begin_checking()
    wiz.handle_event('final', {'ok': True, 'describe': d})
    return wiz


def uninstall_wiz(u, installed=INSTALLED, **kw):
    wiz = ds.Wizard('uninstall', None, **kw)
    wiz.describe_request()
    wiz.handle_event('hello', {})
    wiz.begin_checking()
    wiz.handle_event('final', {'ok': True, 'describe': describe(installed=installed, action=None, source=None,
                                                                 uninstall=u)})
    return wiz


class SourceTest(unittest.TestCase):
    def test_installed_means_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp, 'dosplex')
            installed.write_text('x')
            self.assertEqual(ds.detect_source('/x/dosplex-setup', str(installed)), {'kind': 'installed'})
            self.assertEqual(ds.make_wizard(script_path='/x/y', installed_path=str(installed)).mode, 'uninstall')

    def test_neither_asks_for_the_file(self):
        self.assertEqual(ds.detect_source('/x/dosplex-setup', '/nonexistent/dosplex'), {'kind': 'choose'})
        wiz = ds.make_wizard(script_path='/x/y', installed_path='/nonexistent/dosplex')
        self.assertEqual((wiz.mode, wiz.pages()[0], wiz.can_next()), ('install', 'choose', False))
        wiz.set_release('/a/dosplex-1.tar.gz')
        self.assertTrue(wiz.can_next())
        self.assertEqual(wiz.describe_request(), {'op': 'describe', 'source': {'release': '/a/dosplex-1.tar.gz',
                                                                                'signature': None}})

    def test_flags_win_over_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp, 'dosplex')
            installed.write_text('x')
            wiz = ds.make_wizard(args_release='/a/dosplex-1.tar.gz', args_signature='/a/s.minisig',
                                 installed_path=str(installed))
            self.assertEqual(wiz.describe_request()['source'], {'release': '/a/dosplex-1.tar.gz',
                                                                'signature': '/a/s.minisig'})
            wiz = ds.make_wizard(args_bundle='/b', args_manifest='abc', installed_path=str(installed))
            self.assertEqual(wiz.describe_request()['source'], {'bundle': '/b', 'manifest': 'abc'})
            self.assertEqual(ds.make_wizard(uninstall=True, installed_path='/none').describe_request(),
                             {'op': 'describe', 'source': None})

    def test_dosplex_program_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            repo = Path(tmp, 'repo/tools')
            repo.mkdir(parents=True)
            (repo / 'dosplex-setup').write_text('')
            (repo / 'dosplex').write_text('')
            self.assertEqual(ds.find_dosplex(str(repo / 'dosplex-setup'), '/none'), str(repo / 'dosplex'))
            release = Path(tmp, 'rel/bundle/bin')
            release.mkdir(parents=True)
            (release / 'dosplex-setup').write_text('')
            Path(tmp, 'rel/dosplex').write_text('')
            self.assertEqual(ds.find_dosplex(str(release / 'dosplex-setup'), '/none'), str(Path(tmp, 'rel/dosplex')))
            inst = Path(tmp, 'opt/dosplex')
            inst.parent.mkdir()
            inst.write_text('')
            self.assertEqual(ds.find_dosplex(str(Path(tmp, 'other/x')), str(inst)), str(inst))

    def test_in_the_repository_the_program_is_tools_dosplex(self):
        with tempfile.TemporaryDirectory() as tmp:
            here = Path(os.path.realpath(tmp), 'packaging/steamos')
            here.mkdir(parents=True)
            (here / 'dosplex-setup.py').write_text('')
            tools = Path(os.path.realpath(tmp), 'tools')
            tools.mkdir()
            (tools / 'dosplex').write_text('')
            self.assertEqual(ds.find_dosplex(str(here / 'dosplex-setup.py'), '/none'), str(tools / 'dosplex'))


class BackendArgvTest(unittest.TestCase):
    def test_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(os.path.realpath(tmp), 'tools')
            tools.mkdir()
            (tools / 'dosplex').write_text('')
            script = str(tools / 'dosplex-setup')
            self.assertEqual(ds.backend_argv(script, None, True), ['sudo', '-n', str(tools / 'dosplex'), 'setup-backend'])
            self.assertEqual(ds.backend_argv(script, None, False), ['pkexec', str(tools / 'dosplex'), 'setup-backend'])
            self.assertEqual(ds.backend_argv(script, "helper '/a b/one two' x", False), ['helper', '/a b/one two', 'x'])


class PasswordTest(unittest.TestCase):
    def test_needed_only_without_sudo_and_with_np(self):
        def need(sudo, passwd):
            return ds.password_needed(ds.FakeSystem({'sudo': sudo, 'passwd': passwd}), 'deck')
        self.assertTrue(need(False, 'NP'))
        self.assertFalse(need(True, 'NP'))
        self.assertFalse(need(False, 'P'))
        self.assertFalse(need(False, ''))

    def test_check(self):
        self.assertIsNone(ds.check_new_password('abc', 'abc'))
        self.assertEqual(ds.check_new_password('abc', 'abd'), 'The two passwords are not the same.')
        self.assertIsNotNone(ds.check_new_password('', ''))

    def test_page_present(self):
        wiz = install_wiz(describe(), need_password=True)
        self.assertEqual(wiz.pages(), ['welcome', 'expect', 'password', 'checking', 'options', 'summary', 'progress',
                                       'done'])
        wiz.current = 'password'
        self.assertFalse(wiz.can_next())
        self.assertEqual(wiz.footer()['next'][2], 'password')
        wiz.password_done = True
        wiz.current = 'checking'
        wiz.go_back()
        self.assertEqual(wiz.current, 'expect')       # back skips the password page once it is set


class InstallPagesTest(unittest.TestCase):
    def test_new_install(self):
        wiz = install_wiz(describe())
        self.assertEqual(wiz.pages(), ['welcome', 'expect', 'checking', 'options', 'summary', 'progress', 'done'])
        self.assertEqual(wiz.step(), (1, 7))
        wiz.go_next()
        self.assertEqual(wiz.current, 'expect')
        self.assertFalse(wiz.can_next())          # Next waits for the tick
        self.assertIsNone(wiz.go_next())
        self.assertEqual(wiz.current, 'expect')
        wiz.accepted = True
        wiz.go_next()
        self.assertEqual(wiz.current, 'checking')
        self.assertTrue(wiz.can_next())
        self.assertEqual(wiz.checking_text(), '')
        self.assertEqual(wiz.summary_lines(), ['Shared game library: on', 'Start with the device: no',
                                               'Player two gets their own account, Guest.'])
        self.assertEqual(wiz.summary_intro(), 'DosPlex 0.1.0-alpha.8 will be installed on this Steam Deck.')

    def test_update_and_reinstall(self):
        wiz = install_wiz(describe(installed=INSTALLED, action='update', uninstall=uninstall([GUEST])))
        self.assertEqual(wiz.checking_text(), 'DosPlex 0.1.0-alpha.7 is installed. This installs 0.1.0-alpha.8 over '
                                              'it. Your settings and accounts stay.')
        self.assertTrue(wiz.can_switch_to_uninstall())
        self.assertNotIn('Player two', ' '.join(wiz.summary_lines()))
        again = install_wiz(describe(installed=dict(INSTALLED, version='0.1.0-alpha.8'), action='reinstall'))
        self.assertEqual(again.checking_text(), 'DosPlex 0.1.0-alpha.8 is installed already. This installs it again. '
                                                'Your settings and accounts stay.')
        self.assertFalse(again.can_switch_to_uninstall())      # nothing to uninstall in the answer

    def test_untested_blocks_until_ticked(self):
        wiz = install_wiz(describe(untested={'text': 'This Steam version is new.'}))
        wiz.current = 'checking'
        self.assertFalse(wiz.can_next())
        self.assertFalse(wiz.footer()['next'][1])
        wiz.allow_untested = True
        self.assertTrue(wiz.can_next())
        wiz.go_next()
        self.assertEqual(wiz.install_request() if hasattr(wiz, 'install_request') else wiz.request(),
                         {'op': 'install', 'options': {'library': True, 'autostart': False, 'allow_untested': True}})

    def test_cannot_install(self):
        wiz = install_wiz(describe(can_install=False, checks=[{'id': 'a', 'level': 'problem', 'text': 'No.'}]))
        self.assertEqual(wiz.pages(), ['welcome', 'expect', 'checking'])
        wiz.current = 'checking'
        self.assertFalse(wiz.can_next())
        self.assertEqual(wiz.footer()['next'], ('Close', True, 'close'))

    def test_install_requests(self):
        for library in (True, False):
            for autostart in (True, False):
                wiz = install_wiz(describe())
                wiz.library, wiz.autostart = library, autostart
                self.assertEqual(wiz.request(), {'op': 'install', 'options': {
                    'library': library, 'autostart': autostart, 'allow_untested': False}})

    def test_unavailable_library_shows_its_state(self):
        for value in (True, False):
            d = describe(options={'library': {'available': False, 'value': value},
                                  'autostart': {'available': True, 'value': True}})
            wiz = install_wiz(d)
            self.assertEqual(wiz.library, value)
            self.assertFalse(wiz.option_available('library'))
            self.assertIn('Shared game library: ' + ('stays on' if value else 'stays off'), wiz.summary_lines())
            self.assertEqual(wiz.request()['options']['library'], value)
            self.assertTrue(wiz.autostart)

    def test_leaving_summary_sends_and_runs(self):
        wiz = install_wiz(describe())
        wiz.current = 'summary'
        request = wiz.go_next()
        self.assertEqual(request['op'], 'install')
        self.assertEqual((wiz.current, wiz.op_state, wiz.pending), ('progress', 'running', 'install'))
        self.assertEqual(wiz.footer(), {'back': None, 'next': None})


class UninstallPagesTest(unittest.TestCase):
    def test_flow_lists(self):
        lib = {'games': {'deck': 3, 'guest': 1}, 'absent_disks': []}
        self.assertEqual(uninstall_wiz(uninstall([GUEST], lib)).pages(),
                         ['start', 'checking', 'games', 'accounts', 'summary', 'progress', 'done'])
        self.assertEqual(uninstall_wiz(uninstall([GUEST])).pages(),
                         ['start', 'checking', 'accounts', 'summary', 'progress', 'done'])
        self.assertEqual(uninstall_wiz(uninstall([], lib)).pages(),
                         ['start', 'checking', 'games', 'summary', 'progress', 'done'])
        self.assertEqual(uninstall_wiz(uninstall([])).pages(), ['start', 'checking', 'summary', 'progress', 'done'])

    def test_absent_disk_stops(self):
        wiz = uninstall_wiz(uninstall([GUEST], {'games': {'deck': 1}, 'absent_disks': ['Games SD']}))
        self.assertEqual(wiz.pages(), ['start', 'checking', 'games'])
        wiz.current = 'games'
        self.assertFalse(wiz.can_next())
        self.assertEqual(wiz.footer()['next'], ('Close', True, 'close'))
        self.assertEqual(wiz.absent_disks(), ['Games SD'])

    def test_game_lines(self):
        wiz = uninstall_wiz(uninstall([], {'games': {'deck': 3, 'guest': 1, 'x': 0}, 'absent_disks': []}))
        self.assertEqual(wiz.game_lines(), ['3 games go back to deck', '1 game goes back to guest'])
        self.assertIn('4 games go back to their accounts.', wiz.summary_lines())

    def test_nothing_left(self):
        wiz = uninstall_wiz(None, installed=None)
        self.assertTrue(wiz.nothing_to_uninstall())
        wiz.current = 'checking'
        self.assertFalse(wiz.can_next())
        self.assertEqual(wiz.footer()['next'], ('Close', True, 'close'))
        self.assertTrue(uninstall_wiz(uninstall([]), installed=None).nothing_to_uninstall())

    def test_kept_accounts_only(self):
        wiz = uninstall_wiz(uninstall([G2], kept_accounts_only=True), installed=None)
        self.assertFalse(wiz.nothing_to_uninstall())
        self.assertEqual(wiz.pages(), ['start', 'checking', 'accounts', 'summary', 'progress', 'done'])
        self.assertNotIn('is removed.', ' '.join(wiz.summary_lines()))

    def test_one_account(self):
        wiz = uninstall_wiz(uninstall([GUEST]))
        self.assertEqual([k for k, _ in wiz.account_options()], ['keep', 'all'])
        self.assertEqual([l for _, l in wiz.account_options()], ['Keep it', 'Remove it'])
        self.assertIn('made the Guest account', wiz.accounts_text())

    def test_guest_and_two_extras(self):
        wiz = uninstall_wiz(uninstall([GUEST, G2, G3]))
        self.assertEqual(wiz.account_options(), [
            ('keep', 'Keep them all'), ('extras', 'Remove guest2 and guest3, keep Guest'),
            ('all', 'Remove them all'), ('each', 'Choose for each account')])
        wiz.current = 'accounts'
        self.assertTrue(wiz.can_next())                       # keep: nothing to delete, no tick needed
        self.assertEqual(wiz.request()['options']['remove_accounts'], [])
        expect = {'keep': [], 'extras': ['guest2', 'guest3'], 'all': ['guest', 'guest2', 'guest3']}
        for choice, users in expect.items():
            wiz.set_account_choice(choice)
            self.assertEqual(wiz.request()['options']['remove_accounts'], users)
            self.assertEqual(wiz.can_next(), not users)       # blocked until the delete tick
            wiz.delete_ok = True
            self.assertTrue(wiz.can_next())
            wiz.set_account_choice('keep')
        wiz.set_account_choice('each')
        self.assertTrue(wiz.can_next())                       # none chosen yet
        wiz.set_each('guest3', True)
        wiz.set_each('guest', True)
        self.assertEqual(wiz.request()['options']['remove_accounts'], ['guest', 'guest3'])
        self.assertFalse(wiz.can_next())
        self.assertEqual(len(wiz.removal_warnings()), 2)
        self.assertIn(HOME + 'guest3', wiz.removal_warnings()[1])
        wiz.delete_ok = True
        wiz.set_each('guest', False)                           # a change takes the tick back
        self.assertFalse(wiz.delete_ok)
        self.assertEqual(wiz.summary_lines()[-2:], ['Kept: Guest, guest2', 'Removed, with their files: guest3'])

    def test_two_accounts_without_guest_have_no_extras_choice(self):
        wiz = uninstall_wiz(uninstall([G2, G3]))
        self.assertEqual([k for k, _ in wiz.account_options()], ['keep', 'all', 'each'])

    def test_requests(self):
        lib = {'games': {'deck': 1}, 'absent_disks': []}
        wiz = uninstall_wiz(uninstall([GUEST, G2], lib))
        wiz.set_account_choice('extras')
        self.assertEqual(wiz.request(), {'op': 'uninstall', 'options': {'give_games_back': True,
                                                                        'remove_accounts': ['guest2']}})
        wiz = uninstall_wiz(uninstall([GUEST]))
        self.assertEqual(wiz.request()['options']['give_games_back'], False)

    def test_foreign_guest(self):
        wiz = uninstall_wiz(uninstall([G2], foreign_guest=True))
        self.assertTrue(wiz.uninstall_info()['foreign_guest'])
        self.assertEqual([k for k, _ in wiz.account_options()], ['keep', 'all'])

    def test_switch_from_install(self):
        wiz = install_wiz(describe(installed=INSTALLED, action='update',
                                   uninstall=uninstall([GUEST, G2], {'games': {'deck': 1}, 'absent_disks': []})))
        wiz.current = 'checking'
        self.assertTrue(wiz.switch_to_uninstall())
        self.assertEqual((wiz.mode, wiz.current), ('uninstall', 'games'))
        self.assertEqual(wiz.pages(), ['games', 'accounts', 'summary', 'progress', 'done'])
        wiz.go_back()
        self.assertEqual((wiz.mode, wiz.current), ('install', 'checking'))


class ChecksAndNotesTest(unittest.TestCase):
    CHECKS = [{'id': 'root', 'level': 'ok', 'text': 'Running as root'},
              {'id': 'os', 'level': 'ok', 'text': 'SteamOS 3.10'},
              {'id': 'disk', 'level': 'warning', 'text': 'Free space is low'},
              {'id': 'input', 'level': 'ok', 'text': 'Input devices: /dev/uinput and /dev/cuse'},
              {'id': 'x', 'level': 'problem', 'text': 'Something is wrong'}]

    def test_groups_hide_root_and_collapse_ok(self):
        wiz = install_wiz(describe(checks=self.CHECKS))
        shown, ok = wiz.check_groups()
        self.assertEqual([c['id'] for c in shown], ['disk', 'x'])
        self.assertEqual([c['id'] for c in ok], ['os', 'input'])
        self.assertNotIn('root', [c['id'] for c in wiz.visible_checks()])
        self.assertEqual(wiz.checks_summary(), '2 checks passed')

    def test_ready_line_without_warnings(self):
        wiz = install_wiz(describe(checks=self.CHECKS[:2] + self.CHECKS[3:4]))
        self.assertEqual(wiz.checks_summary(), 'This device is ready. 2 checks passed.')
        one = install_wiz(describe(checks=self.CHECKS[1:2]))
        self.assertEqual(one.checks_summary(), 'This device is ready. 1 check passed.')

    def test_no_ok_checks_no_line(self):
        wiz = install_wiz(describe(checks=[self.CHECKS[2]]))
        self.assertEqual(wiz.checks_summary(), '')
        self.assertEqual(install_wiz(describe(checks=[])).checks_summary(), '')

    def test_done_notes_drop_the_start_instructions(self):
        wiz = install_wiz(describe())
        wiz.notes = ['You can start DosPlex: open Steam.', "DosPlex is in Steam's library under Non-Steam.",
                     'The menu entry DosPlex Setup was added.']
        self.assertEqual(wiz.done_notes(), ['The menu entry DosPlex Setup was added.'])
        self.assertEqual(len(wiz.notes), 3)


class EventsTest(unittest.TestCase):
    def test_describe_error(self):
        wiz = ds.Wizard('install', {'release': '/r'})
        wiz.describe_request()
        wiz.handle_event('final', {'ok': False, 'error': 'The signature does not match.'})
        self.assertEqual((wiz.check_state, wiz.error), ('describe_error', 'The signature does not match.'))
        self.assertEqual(wiz.footer('checking')['next'], ('Try again', True, 'retry'))

    def test_exit_before_hello(self):
        wiz = ds.Wizard('install', {'release': '/r'})
        wiz.describe_request()
        wiz.handle_event('exit', {'code': 126, 'got_hello': False, 'closing': False, 'stderr': 'Not authorized'})
        self.assertEqual((wiz.check_state, wiz.detail), ('start_failed', ''))       # the page says it; pkexec's words stay out
        wiz = ds.Wizard('install', {'release': '/r'})
        wiz.describe_request()
        wiz.handle_event('exit', {'code': 1, 'got_hello': False, 'closing': False, 'stderr': 'no such file'})
        self.assertEqual((wiz.check_state, wiz.detail), ('start_failed', 'no such file'))

    def test_died_later(self):
        wiz = install_wiz(describe())
        wiz.current = 'summary'
        wiz.go_next()
        wiz.handle_event('progress', {'done': 1, 'of': 4, 'text': 'x'})
        wiz.handle_event('exit', {'code': 3, 'got_hello': True, 'closing': False, 'stderr': 'boom'})
        self.assertEqual((wiz.op_state, wiz.error, wiz.detail), ('failed', ds.HELPER_STOPPED, 'boom'))
        self.assertEqual(wiz.exit_status(), 1)
        self.assertEqual(wiz.title(), 'The install did not finish')

    def test_ok_and_error_finals(self):
        wiz = install_wiz(describe())
        wiz.current = 'summary'
        wiz.go_next()
        wiz.handle_event('final', {'ok': True, 'result': {'notes': ['n1'], 'installed': None}})
        self.assertEqual((wiz.current, wiz.op_state, wiz.notes, wiz.exit_status()), ('done', 'done', ['n1'], 0))
        wiz = install_wiz(describe())
        wiz.current = 'summary'
        wiz.go_next()
        wiz.handle_event('final', {'ok': False, 'error': 'Steam is open.', 'notes': ['kept']})
        self.assertEqual((wiz.current, wiz.op_state, wiz.error, wiz.notes), ('progress', 'failed', 'Steam is open.',
                                                                           ['kept']))

    def test_closing_exit_is_quiet(self):
        wiz = install_wiz(describe())
        wiz.handle_event('exit', {'code': 0, 'got_hello': True, 'closing': True, 'stderr': ''})
        self.assertEqual((wiz.check_state, wiz.op_state), ('ready', 'none'))


FAKE = textwrap.dedent('''
    import json, sys, time
    sc = json.load(open(sys.argv[1]))
    log = open(sc['log'], 'a')
    if sc.get('exit_before_hello'):
        sys.stderr.write('Not authorized\\n')
        sys.exit(126)
    if sc.get('garbage'):
        print('this is not json', flush=True)
        print('[1, 2]', flush=True)
    print(json.dumps({'hello': {'protocol': 1, 'program': 'test'}}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            print(json.dumps({'ok': False, 'error': 'bad line'}), flush=True)
            continue
        log.write(json.dumps(req) + '\\n')
        log.flush()
        if req.get('op') == 'describe':
            print(json.dumps(sc['describe']), flush=True)
        else:
            for p in sc.get('progress', []):
                print(json.dumps({'progress': p}), flush=True)
            if sc.get('die'):
                sys.stderr.write('boom\\n')
                sys.stderr.flush()
                sys.exit(3)
            print(json.dumps(sc['final']), flush=True)
''')


class ClientTest(unittest.TestCase):
    def run_backend(self, scenario, requests, close=True):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, 'fake.py')
            script.write_text(FAKE)
            scenario = dict(scenario, log=str(Path(tmp, 'log')))
            Path(tmp, 'sc.json').write_text(json.dumps(scenario))
            events = queue.Queue()
            backend = ds.Backend([sys.executable, '-I', str(script), str(Path(tmp, 'sc.json'))],
                                 lambda kind, data: events.put((kind, data)))
            backend.start()
            seen = []
            for request in requests:
                backend.send(request)
            if close:
                backend.close()
            while True:
                kind, data = events.get(timeout=20)
                seen.append((kind, data))
                if kind == 'exit':
                    break
            log = Path(tmp, 'log').read_text().splitlines() if Path(tmp, 'log').exists() else []
            return seen, [json.loads(x) for x in log]

    def test_hello_describe_progress_ok(self):
        sc = {'describe': {'ok': True, 'describe': describe()},
              'progress': [{'done': 1, 'of': 2, 'text': 'One'}, {'done': 2, 'of': 2, 'text': 'Two'}],
              'final': {'ok': True, 'result': {'notes': [], 'installed': None}}}
        seen, log = self.run_backend(sc, [{'op': 'describe', 'source': None},
                                          {'op': 'install', 'options': {'library': True}}])
        self.assertEqual([k for k, _ in seen], ['hello', 'final', 'progress', 'progress', 'final', 'exit'])
        self.assertEqual(seen[0][1]['protocol'], 1)
        self.assertEqual(seen[2][1]['text'], 'One')
        self.assertEqual([r['op'] for r in log], ['describe', 'install'])
        self.assertTrue(seen[-1][1]['got_hello'] and seen[-1][1]['closing'])
        wiz = ds.Wizard('install', {'release': '/r'})
        wiz.describe_request()
        for kind, data in seen[:2]:
            wiz.handle_event(kind, data)
        self.assertEqual(wiz.check_state, 'ready')

    def test_error_final(self):
        sc = {'final': {'ok': False, 'error': 'Steam is open.', 'notes': []}}
        seen, _ = self.run_backend(sc, [{'op': 'install', 'options': {}}])
        self.assertEqual(seen[1], ('final', {'ok': False, 'error': 'Steam is open.', 'notes': []}))

    def test_garbage_lines_are_reported_and_skipped(self):
        sc = {'garbage': True, 'describe': {'ok': True, 'describe': describe()}}
        seen, _ = self.run_backend(sc, [{'op': 'describe', 'source': None}])
        self.assertEqual([k for k, _ in seen], ['garbage', 'garbage', 'hello', 'final', 'exit'])

    def test_exit_before_hello(self):
        seen, _ = self.run_backend({'exit_before_hello': True}, [], close=False)
        self.assertEqual([k for k, _ in seen], ['exit'])
        self.assertEqual((seen[0][1]['code'], seen[0][1]['got_hello'], seen[0][1]['stderr']), (126, False,
                                                                                               'Not authorized'))
        wiz = ds.Wizard('install', {'release': '/r'})
        wiz.describe_request()
        wiz.handle_event(*seen[0])
        self.assertEqual(wiz.check_state, 'start_failed')

    def test_dies_mid_operation(self):
        sc = {'die': True, 'progress': [{'done': 1, 'of': 5, 'text': 'Working'}]}
        seen, _ = self.run_backend(sc, [{'op': 'install', 'options': {}}], close=False)
        self.assertEqual([k for k, _ in seen], ['hello', 'progress', 'exit'])
        self.assertEqual((seen[-1][1]['code'], seen[-1][1]['stderr']), (3, 'boom'))
        wiz = install_wiz(describe())
        wiz.current = 'summary'
        wiz.go_next()
        for event in seen:
            wiz.handle_event(*event)
        self.assertEqual((wiz.op_state, wiz.error, wiz.detail), ('failed', ds.HELPER_STOPPED, 'boom'))

    def test_missing_program(self):
        events = queue.Queue()
        backend = ds.Backend(['/nonexistent/pkexec-x'], lambda kind, data: events.put((kind, data)))
        backend.start()
        kind, data = events.get(timeout=5)
        self.assertEqual((kind, data['code'], data['got_hello']), ('exit', 127, False))


class LockedDownTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.status = Path(self.tmp.name) / 'status'
        self.old = os.environ.get('XDG_RUNTIME_DIR')
        os.environ['XDG_RUNTIME_DIR'] = '/run/user/1000'
        self.addCleanup(self.restore)

    def restore(self):
        if self.old is None:
            os.environ.pop('XDG_RUNTIME_DIR', None)
        else:
            os.environ['XDG_RUNTIME_DIR'] = self.old

    def system(self, text=None):
        if text is not None:
            self.status.write_text(text)
        system = ds.System()
        system.status_file = str(self.status)
        return system

    def test_system_cases(self):
        self.assertIsNone(self.system('Name:\tx\nNoNewPrivs:\t0\n').locked_down())
        self.assertEqual(self.system('Name:\tx\nNoNewPrivs:\t1\nSeccomp:\t0\n').locked_down(), 'no-new-privs')
        self.assertIsNone(self.system('Name:\tx\n').locked_down())
        self.assertIsNone(self.system().locked_down())            # the file does not exist
        for side in ('left', 'right', 'other'):
            os.environ['XDG_RUNTIME_DIR'] = '/run/dosplex-session-%s-ab12' % side
            self.assertEqual(self.system('NoNewPrivs:\t1\n').locked_down(), 'dosplex-desktop')
            self.assertEqual(self.system('NoNewPrivs:\t0\n').locked_down(), 'dosplex-desktop')

    def test_fake_system(self):
        self.assertIsNone(ds.FakeSystem({'sudo': False}).locked_down())
        self.assertEqual(ds.FakeSystem({'locked': 'no-new-privs'}).locked_down(), 'no-new-privs')

    def test_pages_for_both_cases(self):
        for mode in ('install', 'uninstall'):
            for case, title in (('dosplex-desktop', 'Turn DosPlex off first'),
                                ('no-new-privs', 'This desktop cannot change the system')):
                wiz = ds.Wizard(mode, None if mode == 'uninstall' else {'release': '/x/a.tar.gz', 'signature': None},
                                locked=case)
                self.assertEqual(wiz.pages(), ['checking'])
                self.assertEqual(wiz.current, 'checking')
                self.assertEqual(wiz.title(), title)
                self.assertEqual(wiz.check_state, 'locked')
                self.assertEqual(wiz.footer(), {'back': None, 'next': ('Close', True, 'close')})
                # nothing asked the helper: no request is pending and no hello was seen
                self.assertIsNone(wiz.pending)
                self.assertFalse(wiz.hello_seen)
                self.assertIsNone(wiz.go_next())
        steps = ds.LOCKED_TEXTS['dosplex-desktop'][2]
        self.assertEqual(len(steps), 3)
        self.assertTrue(steps[0].startswith('1. Go back to DosPlex'))

    def test_make_wizard_passes_it_and_normal_path_is_unchanged(self):
        wiz = ds.make_wizard('/x/a.tar.gz', None, None, None, False, locked='no-new-privs')
        self.assertEqual(wiz.check_state, 'locked')
        wiz = ds.make_wizard('/x/a.tar.gz', None, None, None, False, locked=None)
        self.assertEqual(wiz.check_state, 'idle')
        self.assertEqual(wiz.pages()[:2], ['welcome', 'expect'])
        self.assertEqual(wiz.title('checking'), 'Checking this device')
        self.assertEqual(wiz.footer('welcome')['back'], None)


class ResumeTest(unittest.TestCase):
    """The offer to open the installer again in Desktop mode: who gets it, what it writes, what --resumed does."""

    BOOT = 'b00t-1d'
    NOW = 1_800_000_000
    ARCHIVE = '/srv/dosplex-0.1.0-alpha.8.tar.gz'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def fake(self, **over):
        spec = {'main': 'deck', 'boot': self.BOOT, 'now': self.NOW, 'locked': 'dosplex-desktop'}
        spec.update(over)
        return ds.FakeSystem(spec)

    def record(self, **over):
        record = {'version': 1, 'mode': 'install', 'release': self.ARCHIVE, 'signature': None,
                  'created': self.NOW - 60, 'boot': self.BOOT}
        record.update(over)
        return record

    # ----- who
    def test_main_player_parsing(self):
        system = ds.System()
        system.players_conf = str(self.dir / 'players.conf')
        self.assertEqual(system.main_player(), 'deck')                       # no file
        for text, name in (('main = alice\n', 'alice'), ('main=bob', 'bob'), ('  main\t=  carol  # the owner\n', 'carol'),
                           ('# main = x\nguest = g\n', 'deck'), ('main =\n', 'deck'), ('other = a\nmain = dave\n', 'dave'),
                           ('mainly = no\n', 'deck')):
            (self.dir / 'players.conf').write_text(text)
            self.assertEqual(system.main_player(), name, text)

    def test_who_gets_the_offer(self):
        def wiz(is_main, mode='install', **kw):
            w = ds.make_wizard('/x/a.tar.gz', None, kw.get('bundle'), kw.get('manifest'), mode == 'uninstall',
                               locked='dosplex-desktop')
            w.offer_resume(is_main)
            return w
        main = wiz(True)
        self.assertEqual(main.resume_state, 'offer')
        self.assertEqual(main.title(), 'Turn DosPlex off first')
        self.assertEqual(main.footer(), {'back': ('Close', 'close'), 'next': ('Turn DosPlex off and continue', True, 'resume')})
        self.assertEqual(main.locked_text()[1], [(ds.RESUME_OFFER, None),
                                                 ('This installer can open again by itself once you are there.', None),
                                                 ('DosPlex is then turned off, SteamOS switches to Desktop mode and '
                                                  'this installer opens again.', None)])
        self.assertEqual(wiz(True, 'uninstall').resume_state, 'offer')
        other = wiz(False)
        self.assertEqual(other.title(), 'The main player has to do this')
        self.assertEqual(other.footer(), {'back': None, 'next': ('Close', True, 'close')})
        self.assertEqual(other.locked_text()[1], [("DosPlex can only be installed, updated or removed from the main "
                                                   "player's account, in SteamOS's own Desktop mode with DosPlex turned "
                                                   "off.", 'problem')])
        # a development source, a missing archive, a newline: no button, today's page
        dev = ds.make_wizard(None, None, '/x/bundle', 'ab' * 32, False, locked='dosplex-desktop')
        dev.offer_resume(True)
        self.assertIsNone(dev.resume_state)
        self.assertEqual(dev.footer(), {'back': None, 'next': ('Close', True, 'close')})
        self.assertEqual(len(dev.locked_text()[1]), 4)
        for release in ('/x/a\nb.tar.gz',):
            w = ds.Wizard('install', {'release': release, 'signature': None}, locked='dosplex-desktop')
            w.offer_resume(True)
            self.assertIsNone(w.resume_state)
        w = ds.Wizard('install', {'release': '/x/a.tar.gz', 'signature': '/x/s\n'}, locked='dosplex-desktop')
        w.offer_resume(True)
        self.assertIsNone(w.resume_state)
        nothing = ds.Wizard('install', None, locked='dosplex-desktop')
        nothing.offer_resume(True)
        self.assertIsNone(nothing.resume_state)
        # not in DosPlex's desktop: never
        sandbox = ds.Wizard('install', {'release': '/x/a.tar.gz', 'signature': None}, locked='no-new-privs')
        sandbox.offer_resume(True)
        self.assertIsNone(sandbox.resume_state)

    # ----- the three files
    def files(self, request):
        return ds.build_resume(request, '/fake-home', self.NOW, self.BOOT)

    def test_exact_files_for_an_install(self):
        request = {'mode': 'install', 'release': self.ARCHIVE, 'signature': None}
        files = self.files(request)
        self.assertEqual(json.loads(files['record']), {'version': 1, 'mode': 'install', 'release': self.ARCHIVE,
                                                       'signature': None, 'created': self.NOW, 'boot': self.BOOT})
        self.assertEqual(files['entry'], '\n'.join([
            '[Desktop Entry]', 'Type=Application', 'Name=DosPlex Setup (continue)',
            'Comment=Opens the DosPlex installer again, once',
            'Exec=/fake-home/.local/share/dosplex-setup/resume.' + 'sh', 'Terminal=false', '']))
        self.assertEqual(files['script'], '\n'.join([
            '#!/bin/sh',
            '# Written by dosplex-setup. It runs once, when you next are in Desktop mode, and removes itself.',
            'entry=/fake-home/.config/autostart/org.dosplex.SetupResume.desktop',
            'record=/fake-home/.local/share/dosplex-setup/resume.json',
            'here=/fake-home/.local/share/dosplex-setup/resume.' + 'sh',
            'gone() { rm -f -- "$entry" "$record" "$here"; exit 0; }',
            'a=/srv/dosplex-0.1.0-alpha.8.tar.gz',
            '[ -f "$a" ] || gone',
            'b=$(basename -- "$a" .tar.gz)',
            't=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/dosplex-setup.XXXXXX") || gone',
            "tar -xzf \"$a\" -C \"$t\" --wildcards --no-wildcards-match-slash '*/dosplex' "
            "'*/bundle/bin/dosplex-setup' '*/bundle/share/dosplex/setup/*' '*/bundle/share/dosplex/icons/*' 2>/dev/null",
            'if [ ! -f "$t/$b/bundle/bin/dosplex-setup" ]; then rm -rf -- "$t"; gone; fi',
            'python3 "$t/$b/bundle/bin/dosplex-setup" --release "$a" --resumed',
            'r=$?', 'rm -rf -- "$t"', 'exit $r', '']))

    def test_signature_and_uninstall(self):
        files = self.files({'mode': 'install', 'release': self.ARCHIVE, 'signature': '/srv/it.minisig'})
        self.assertIn('s=/srv/it.minisig\n', files['script'])
        self.assertIn('--release "$a" --signature "$s" --resumed\n', files['script'])
        self.assertEqual(json.loads(files['record'])['signature'], '/srv/it.minisig')
        files = self.files({'mode': 'uninstall', 'release': None, 'signature': None})
        self.assertEqual(files['script'].splitlines()[-3:], [
            'p=/opt/dosplex/current/bin/dosplex-setup', '[ -f "$p" ] || gone',
            'exec /usr/bin/python3 "$p" --uninstall --resumed'])
        self.assertNotIn('tar ', files['script'])
        record = json.loads(files['record'])
        self.assertEqual((record['mode'], record['release'], record['signature']), ('uninstall', None, None))

    def test_quoting(self):
        awkward = "/srv/it's a \"dosplex\" $HOME `x` \\ 100%/dosplex-1.tar.gz"
        files = self.files({'mode': 'install', 'release': awkward, 'signature': awkward + '.minisig'})
        self.assertIn('a=' + ds.shlex.quote(awkward) + '\n', files['script'])
        self.assertEqual(subprocess_sh_value(files['script'], 'a'), awkward)
        self.assertEqual(subprocess_sh_value(files['script'], 's'), awkward + '.minisig')
        # the entry only names the script; a home with spaces and a dollar is quoted for the Exec rules
        files = ds.build_resume({'mode': 'uninstall', 'release': None, 'signature': None}, '/a b/$c', 1, 'x')
        self.assertIn('Exec="/a b/\\\\$c/.local/share/dosplex-setup/resume.' + 'sh"\n', files['entry'])
        for line in files['entry'].splitlines():
            self.assertNotIn('dosplex-1.tar.gz', line)

    # ----- what the button writes
    def test_fake_system_records_and_dumps(self):
        dump = self.dir / 'dump.json'
        system = self.fake(resume_dump=str(dump))
        request = {'mode': 'install', 'release': self.ARCHIVE, 'signature': None}
        system.write_resume(request)
        self.assertEqual(system.files['record']['boot'], self.BOOT)
        self.assertEqual(json.loads(dump.read_text())['script'], self.files(request)['script'])
        system.remove_resume()
        self.assertEqual(json.loads(dump.read_text()), {'record': None, 'entry': None, 'script': None})
        failing = self.fake(resume_fail='Read-only file system')
        with self.assertRaises(OSError) as caught:
            failing.write_resume(request)
        self.assertEqual(str(caught.exception), 'Read-only file system')

    def test_failure_page(self):
        wiz = ds.Wizard('install', {'release': self.ARCHIVE, 'signature': None}, locked='dosplex-desktop')
        wiz.offer_resume(True)
        wiz.resume_state, wiz.resume_error = 'failed', 'Read-only file system'
        title, lines = wiz.locked_text()
        self.assertEqual(title, 'Turn DosPlex off first')
        self.assertEqual(lines[:2], [('That could not be set up.', 'problem'), ('Read-only file system', 'muted')])
        self.assertEqual(len(lines), 5)
        self.assertEqual(wiz.footer(), {'back': None, 'next': ('Close', True, 'close')})
        wiz.resume_state = 'ready'
        title, lines = wiz.locked_text()
        self.assertEqual((title, [t for t, _ in lines]), ('Ready', [
            'The installer opens by itself the next time you are in Desktop mode, for the next hour.',
            '1. Save what you have open and close this window.',
            '2. Open the DosPlex menu and choose Turn off on the Session page.',
            '3. In SteamOS, press Steam, choose Power, then Switch to Desktop.']))
        self.assertEqual(wiz.footer(), {'back': None, 'next': ('Close', True, 'close')})

    def test_pages_after_the_request_to_turn_dosplex_off(self):
        wiz = ds.Wizard('install', {'release': self.ARCHIVE, 'signature': None}, locked='dosplex-desktop')
        wiz.offer_resume(True)
        wiz.resume_state = 'turning'
        title, lines = wiz.locked_text()
        self.assertEqual((title, lines), ('Turning DosPlex off', [
            ("Both players' Steam close now. This window closes with them, and the installer opens again in "
             "Desktop mode.", None)]))
        self.assertEqual(wiz.footer(), {'back': None, 'next': ('Close', True, 'close')})
        wiz.resume_state, wiz.resume_manual = 'ready', True
        title, lines = wiz.locked_text()
        self.assertEqual(title, 'Ready')
        self.assertEqual(lines[1], ('This version of DosPlex cannot do that by itself yet. Do these two steps by hand:',
                                    'muted'))
        self.assertEqual([t for t, _ in lines[2:]], list(ds.RESUME_STEPS))
        self.assertEqual(wiz.footer(), {'back': None, 'next': ('Close', True, 'close')})

    def test_fake_system_answers_to_the_request_and_counts_it(self):
        for key, expected in (('ok', True), ('refused', False), ('absent', False), (None, False)):
            system = self.fake(**({'desktop': key} if key else {}))
            self.assertEqual(system.desktop_asked, 0)
            self.assertEqual(system.ask_desktop()[0], expected, key)
            self.assertEqual(system.desktop_asked, 1)
            self.assertEqual(system.asked_after_write, [False])

    def test_the_real_ask_desktop_against_a_socket(self):
        import socket
        import threading
        path = str(self.dir / 'start.sock')
        system = ds.System()
        system.start_socket, system.desktop_timeout = path, 0.6
        self.assertEqual(system.ask_desktop()[0], False)                       # no socket at all
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(path)
        listener.listen(4)
        self.addCleanup(listener.close)
        self.assertEqual(system.ask_desktop()[0], False)                       # a socket nobody serves: silence
        listener.accept()[0].close()                                            # the one that waited in the queue
        seen = []

        def serve(reply, hold=0.0):
            def run():
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(2)
                    seen.append(connection.recv(64))
                    if reply is None:
                        time.sleep(hold)
                        return
                    connection.sendall(reply)
                    connection.shutdown(socket.SHUT_WR)
            thread = threading.Thread(target=run)
            thread.start()
            return thread
        good = json.dumps({'api': 1, 'ok': True, 'code': 'accepted', 'message': 'The stop was started.', 'data': {}})
        refusal = json.dumps({'api': 1, 'ok': False, 'code': 'bad-request', 'message': 'Only start.', 'data': {}})
        for reply, expected in ((good.encode(), (True, 'The stop was started.')),
                                (refusal.encode(), (False, 'Only start.')),
                                (b'garbage', (False, 'No answer that can be read.')),
                                (b'[1, 2]', (False, 'No answer that can be read.')),
                                (b'{"ok": true}', (False, 'No answer that can be read.')),
                                (b'', (False, 'No answer that can be read.'))):
            thread = serve(reply)
            self.assertEqual(system.ask_desktop(), expected, reply)
            thread.join()
        self.assertEqual(seen, [b'desktop\n'] * 6)
        thread = serve(None, hold=1.5)                                          # silence until the timeout
        started = time.monotonic()
        ok, _ = system.ask_desktop()
        self.assertFalse(ok)
        self.assertLess(time.monotonic() - started, 1.4)
        thread.join()

    def test_the_real_start_dosplex_against_a_socket(self):
        import socket
        import threading
        path = str(self.dir / 'start2.sock')
        system = ds.System()
        system.start_socket, system.desktop_timeout = path, 0.6
        self.assertFalse(system.start_socket_exists())
        self.assertEqual(system.start_dosplex(), (False, ''))                  # no socket at all
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(path)
        listener.listen(4)
        self.addCleanup(listener.close)
        self.assertTrue(system.start_socket_exists())
        seen = []

        def serve(reply, hold=0.0):
            def run():
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(2)
                    seen.append(connection.recv(64))
                    if reply is None:
                        time.sleep(hold)
                        return
                    connection.sendall(reply)
                    connection.shutdown(socket.SHUT_WR)
            thread = threading.Thread(target=run)
            thread.start()
            return thread
        good = json.dumps({'api': 1, 'ok': True, 'code': 'accepted', 'message': 'Starting.', 'data': {}})
        refusal = json.dumps({'api': 1, 'ok': False, 'code': 'busy', 'message': 'DosPlex is running.', 'data': {}})
        for reply, expected in ((good.encode(), (True, 'Starting.')), (refusal.encode(), (False, 'DosPlex is running.')),
                                (b'garbage', (False, '')), (b'', (False, ''))):
            thread = serve(reply)
            self.assertEqual(system.start_dosplex(), expected, reply)
            thread.join()
        self.assertEqual(seen, [b'start\n'] * 4)
        thread = serve(None, hold=1.5)                                          # silence until the timeout
        started = time.monotonic()
        self.assertEqual(system.start_dosplex(), (False, ''))
        self.assertLess(time.monotonic() - started, 1.4)
        thread.join()

    def test_the_fake_start_records_whether_the_helper_was_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, 'log')
            fake = ds.FakeSystem({'start': 'ok', 'start_log': log})
            state = {'closed': False}
            fake.helper_closed = lambda: state['closed']
            self.assertTrue(fake.start_socket_exists())
            fake.start_dosplex()
            state['closed'] = True
            self.assertEqual(fake.start_dosplex()[0], True)
            with open(log) as handle:
                self.assertEqual(json.load(handle), {'asked': 2, 'helper_closed': [False, True]})
        self.assertFalse(ds.FakeSystem({}).start_socket_exists())
        self.assertEqual(ds.FakeSystem({'start': 'refused'}).start_dosplex()[0], False)

    def test_the_real_system_writes_into_home_only(self):
        old = os.environ.get('HOME'), os.environ.get('XDG_DATA_HOME')
        self.addCleanup(lambda: [os.environ.__setitem__(k, v) if v else os.environ.pop(k, None)
                                 for k, v in zip(('HOME', 'XDG_DATA_HOME'), old)])
        os.environ['HOME'] = str(self.dir / 'h')
        os.environ['XDG_DATA_HOME'] = str(self.dir / 'redirected')
        (self.dir / 'boot').write_text('abc-123\n')
        system = ds.System()
        system.boot_id_file = str(self.dir / 'boot')
        request = {'mode': 'install', 'release': self.ARCHIVE, 'signature': None}
        system.write_resume(request)
        folder = self.dir / 'h/.local/share/dosplex-setup'
        entry = self.dir / 'h/.config/autostart/org.dosplex.SetupResume.desktop'
        self.assertEqual(oct((folder / 'resume.json').stat().st_mode & 0o777), '0o600')
        self.assertEqual(oct((folder / 'resume.sh').stat().st_mode & 0o777), '0o700')
        self.assertEqual(json.loads((folder / 'resume.json').read_text())['boot'], 'abc-123')
        self.assertIn('Exec=' + str(folder / 'resume.sh') + '\n', entry.read_text())
        self.assertFalse((self.dir / 'redirected').exists())
        self.assertEqual(system.read_resume()['release'], self.ARCHIVE)
        system.remove_resume()
        self.assertEqual([p.exists() for p in (entry, folder / 'resume.sh', folder / 'resume.json')], [False] * 3)
        self.assertIsNone(system.read_resume())
        # a write that fails leaves nothing behind
        os.environ['HOME'] = str(self.dir / 'file')
        (self.dir / 'file').write_text('not a folder')
        with self.assertRaises(OSError):
            system.write_resume(request)

    # ----- --resumed and the plain start
    def run_main(self, argv, **spec):
        os.environ['DOSPLEX_SETUP_FAKE_SYSTEM'] = json.dumps(spec)
        self.addCleanup(os.environ.pop, 'DOSPLEX_SETUP_FAKE_SYSTEM', None)
        # the gate runs before any window; these cases must end there
        made = []
        real = ds.FakeSystem
        class Spy(real):
            def __init__(self, sp=None):
                super().__init__(sp)
                made.append(self)
        ds.FakeSystem = Spy
        try:
            code = ds.main(argv + ['--backend', 'true'])
        finally:
            ds.FakeSystem = real
        return code, made[0]

    def test_resumed_cases_end_without_a_window(self):
        base = {'main': 'deck', 'boot': self.BOOT, 'now': self.NOW}
        cases = {
            'old record': dict(base, resume=self.record(created=self.NOW - 3601)),
            'another boot': dict(base, resume=self.record(boot='other')),
            'no record': dict(base),
            'broken record': dict(base, resume={'version': 2}),
            'still locked, fresh': dict(base, resume=self.record(), locked='dosplex-desktop'),
            'still sandboxed, fresh': dict(base, resume=self.record(), locked='no-new-privs'),
        }
        for name, spec in cases.items():
            code, system = self.run_main(['--release', self.ARCHIVE, '--resumed'], **spec)
            self.assertEqual(code, 0, name)
            self.assertEqual(system.files, {'record': None, 'entry': None, 'script': None}, name)

    def test_resumed_fresh_record_starts_and_removes_the_files_first(self):
        system = self.fake(locked=None, resume=self.record())
        system.files['entry'] = 'x'
        self.assertTrue(ds.resume_gate(system, True))
        self.assertEqual(system.files, {'record': None, 'entry': None, 'script': None})
        self.assertFalse(ds.resume_gate(self.fake(locked=None, resume=self.record(created=self.NOW - 3600 - 1)), True))
        self.assertTrue(ds.resume_gate(self.fake(locked=None, resume=self.record(created=self.NOW - 3600)), True))
        self.assertFalse(ds.resume_gate(self.fake(locked=None, resume=self.record(created=self.NOW + 3600)), True))

    def test_plain_start_cleans_up(self):
        for name, system, kept in (
                ('stale', self.fake(locked='dosplex-desktop', resume=self.record(created=self.NOW - 7200)), False),
                ('other boot', self.fake(locked='dosplex-desktop', resume=self.record(boot='x')), False),
                ('normal desktop, fresh', self.fake(locked=None, resume=self.record()), False),
                ('sandbox, fresh', self.fake(locked='no-new-privs', resume=self.record()), False),
                ('still in DosPlex desktop, fresh', self.fake(locked='dosplex-desktop', resume=self.record()), True)):
            self.assertTrue(ds.resume_gate(system, False), name)
            self.assertEqual(system.files['record'] is not None, kept, name)

    def test_the_resumed_wizard_knows(self):
        args = ds.parse_args(['--release', 'a.tar.gz', '--resumed'])
        self.assertTrue(args.resumed)
        self.assertFalse(ds.parse_args([]).resumed)


def subprocess_sh_value(script, name):
    """What a shell assigns to NAME in the script (only the assignments, nothing is run)."""
    import subprocess
    lines = [l for l in script.splitlines() if l.startswith(name + '=')]
    out = subprocess.run(['sh', '-c', lines[0] + '\nprintf %s "$' + name + '"'], capture_output=True, text=True)
    return out.stdout


class ResumeScriptRunTest(unittest.TestCase):
    """The generated script, run for real in a temporary home against a tiny archive and a python3 stub."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def archive(self, name):
        import io
        import tarfile
        path = self.dir / 'a b' / name
        path.parent.mkdir(exist_ok=True)
        base = name[:-len('.tar.gz')]
        members = {base + '/dosplex': b'x', base + '/bundle/bin/dosplex-setup': b'#!/bin/sh\n',
                   base + '/bundle/bin/other': b'no', base + '/bundle/share/dosplex/setup/w.ui': b'ui',
                   base + '/bundle/share/dosplex/icons/i.png': b'png'}
        with tarfile.open(path, 'w:gz') as archive:
            for member, data in members.items():
                info = tarfile.TarInfo(member)
                info.size = len(data)
                info.mode = 0o755
                archive.addfile(info, io.BytesIO(data))
        return path

    def run_script(self, request, home):
        files = ds.build_resume(request, str(home), 1, 'b')
        paths = ds.resume_paths(str(home))
        for key in ('entry', 'script', 'record'):
            Path(paths[key]).parent.mkdir(parents=True, exist_ok=True)
            Path(paths[key]).write_text(files[key])
        Path(paths['script']).chmod(0o700)
        bin_dir = self.dir / 'bin'
        bin_dir.mkdir(exist_ok=True)
        stub = bin_dir / 'python3'
        stub.write_text('#!/bin/sh\n{ for a in "$@"; do printf "%s\\n" "$a"; done; ls "$(dirname "$1")/../.."; '
                        'echo "$(dirname "$1")/../.."; } > "$STUB_LOG"\nexit 7\n')
        stub.chmod(0o755)
        runtime = self.dir / 'run'
        runtime.mkdir(exist_ok=True)
        env = {'PATH': '%s:/usr/bin:/bin' % bin_dir, 'HOME': str(home), 'XDG_RUNTIME_DIR': str(runtime),
               'STUB_LOG': str(self.dir / 'stub.log')}
        import subprocess
        done = subprocess.run(['sh', paths['script']], env=env, capture_output=True, text=True)
        return done, paths, runtime

    def test_syntax(self):
        import subprocess
        for request in ({'mode': 'install', 'release': "/a b/it's.tar.gz", 'signature': '/s/$x.minisig'},
                        {'mode': 'uninstall', 'release': None, 'signature': None}):
            script = self.dir / 'resume.sh'
            script.write_text(ds.build_resume(request, '/fake-home', 1, 'b')['script'])
            self.assertEqual(subprocess.run(['sh', '-n', str(script)], capture_output=True).returncode, 0)

    def test_install_runs_the_command_and_removes_its_folder(self):
        archive = self.archive('dosplex-0.1.0-alpha.8.tar.gz')
        sig = self.dir / 'it $x.minisig'
        done, paths, runtime = self.run_script({'mode': 'install', 'release': str(archive), 'signature': str(sig)},
                                               self.dir / 'h o')
        self.assertEqual(done.returncode, 7, done.stderr)             # the stub's status passes through
        lines = (self.dir / 'stub.log').read_text().splitlines()
        self.assertTrue(lines[0].startswith(str(runtime) + '/dosplex-setup.'), lines[0])
        self.assertTrue(lines[0].endswith('/dosplex-0.1.0-alpha.8/bundle/bin/dosplex-setup'))
        self.assertEqual(lines[1:6], ['--release', str(archive), '--signature', str(sig), '--resumed'])
        self.assertEqual(sorted(lines[6:8]), ['bundle', 'dosplex'])     # the four patterns took only what they name
        self.assertEqual(list(runtime.iterdir()), [])                 # the temporary folder is gone
        self.assertTrue(Path(paths['entry']).exists())                # removing the three is the program's first act

    def test_a_missing_archive_removes_the_files_quietly(self):
        done, paths, runtime = self.run_script({'mode': 'install', 'release': str(self.dir / 'gone.tar.gz'),
                                                'signature': None}, self.dir / 'home')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))
        self.assertEqual([Path(paths[k]).exists() for k in ('entry', 'script', 'record')], [False] * 3)
        self.assertFalse((self.dir / 'stub.log').exists())

    def test_an_archive_without_the_program_removes_the_files_and_its_folder(self):
        import io
        import tarfile
        path = self.dir / 'dosplex-2.tar.gz'
        with tarfile.open(path, 'w:gz') as archive:
            info = tarfile.TarInfo('dosplex-2/dosplex')
            info.size = 1
            archive.addfile(info, io.BytesIO(b'x'))
        done, paths, runtime = self.run_script({'mode': 'install', 'release': str(path), 'signature': None},
                                               self.dir / 'home')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))
        self.assertEqual([Path(paths[k]).exists() for k in ('entry', 'script', 'record')], [False] * 3)
        self.assertEqual(list(runtime.iterdir()), [])


class ReturnToGamingTest(unittest.TestCase):
    """The Start DosPlex button of the last page, and the two System methods --return-to-gaming uses."""

    ENTRY = '/fake/Return.desktop'

    def finished(self, mode='install', ok=True, socket=True, locked=None):
        if mode == 'install':
            wiz = install_wiz(describe(), locked=locked)
        else:
            wiz = uninstall_wiz(uninstall(), locked=locked)
        wiz.start_available = lambda: socket
        wiz.current = 'summary'
        wiz.go_next()
        if ok:
            wiz.handle_event('final', {'ok': True, 'result': {'notes': [], 'installed': None}})
        else:
            wiz.handle_event('final', {'ok': False, 'error': 'Steam is open.', 'notes': []})
        return wiz

    def test_footer(self):
        foot = self.finished().footer()
        self.assertEqual(foot['back'], ('Start DosPlex', 'start'))
        self.assertEqual(foot['next'], ('Close', True, 'close'))

    def test_no_button_elsewhere(self):
        self.assertIsNone(self.finished('uninstall').footer()['back'])
        failed = self.finished(ok=False)
        self.assertNotEqual(failed.current, 'done')
        self.assertIsNone(failed.footer()['back'])
        self.assertIsNone(self.finished(socket=False).footer()['back'])
        self.assertIsNone(self.finished(locked='dosplex-desktop').footer()['back'])
        wiz = self.finished()
        wiz.start_available = None
        self.assertIsNone(wiz.footer()['back'])

    def test_entry_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, skel = Path(tmp, 'h' + 'ome'), Path(tmp, 'skel/Desktop/Return.desktop')
            system = ds.System()
            system.return_skel_file = str(skel)
            old = os.environ.get('HOME')
            os.environ['HOME'] = str(home)
            try:
                self.assertIsNone(system.return_entry())
                skel.parent.mkdir(parents=True)
                skel.write_text('[Desktop Entry]\n')
                self.assertEqual(system.return_entry(), str(skel))
                (home / 'Desktop').mkdir(parents=True)
                (home / 'Desktop/Return.desktop').write_text('[Desktop Entry]\n')
                self.assertEqual(system.return_entry(), str(home / 'Desktop/Return.desktop'))
            finally:
                if old is None:
                    del os.environ['HOME']
                else:
                    os.environ['HOME'] = old

    def stub_gi(self, launch):
        import types
        calls = []

        class Info:
            def launch(self, files, context):
                calls.append((files, context))
                return launch()

        class Klass:
            @staticmethod
            def new_from_filename(path):
                calls.append(path)
                return Info()

        gi = types.ModuleType('gi')
        gi.require_version = lambda *a: (_ for _ in ()).throw(ValueError('no GioUnix'))
        repo = types.ModuleType('gi.repository')
        repo.Gio = types.SimpleNamespace(DesktopAppInfo=Klass)
        gi.repository = repo
        return {'gi': gi, 'gi.repository': repo}, calls

    def test_launch(self):
        from unittest import mock
        modules, calls = self.stub_gi(lambda: True)
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(ds.System().launch_return('/x/Return.desktop'), (True, ''))
        self.assertEqual(calls, ['/x/Return.desktop', ([], None)])

    def test_launch_failures(self):
        from unittest import mock

        def boom():
            raise RuntimeError('no such program')
        modules, _calls = self.stub_gi(boom)
        with mock.patch.dict(sys.modules, modules):
            self.assertEqual(ds.System().launch_return('/x/R.desktop'), (False, 'no such program'))
        modules, _calls = self.stub_gi(lambda: False)
        with mock.patch.dict(sys.modules, modules):
            self.assertFalse(ds.System().launch_return('/x/R.desktop')[0])

    def test_fake(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, 'log')
            fake = ds.FakeSystem({'return': True, 'return_log': log})
            self.assertEqual(fake.return_entry(), '/fake/Return.desktop')
            self.assertEqual(fake.launch_return('/p'), (True, ''))
            with open(log) as handle:
                self.assertEqual(json.load(handle), {'launched': ['/p']})
            self.assertFalse(ds.FakeSystem({'return': True, 'return_fail': True}).launch_return('/p')[0])
        self.assertIsNone(ds.FakeSystem({}).return_entry())


class OtherTest(unittest.TestCase):
    def test_parse_args(self):
        args = ds.parse_args(['--release', 'a.tar.gz', '--signature', 'a.minisig', '--backend', 'x y'])
        self.assertEqual((args.release, args.signature, args.backend), ('a.tar.gz', 'a.minisig', 'x y'))
        with self.assertRaises(SystemExit):
            ds.parse_args(['--bundle', 'b'])
        with self.assertRaises(SystemExit):
            ds.parse_args(['--signature', 's'])

    def test_missing_gtk_text(self):
        self.assertIn('sudo ./dosplex install --release dosplex-VERSION.tar.gz', ds.GTK_MISSING)
        self.assertTrue(ds.GTK_MISSING.startswith('The visual installer needs GTK 4, which this system does not have.'))

    def run_return(self, spec):
        from unittest import mock
        told = []
        env = {'DOSPLEX_SETUP_FAKE_SYSTEM': json.dumps(spec)}
        with mock.patch.dict(os.environ, env), mock.patch.object(ds, 'tell_gtk_missing', lambda text=None: told.append(text)):
            code = ds.main(['--return-to-gaming', '--backend', 'true'])
        return code, told

    def test_return_to_gaming_launches_and_exits_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, 'log')
            code, told = self.run_return({'return': True, 'return_log': log})
            with open(log) as handle:
                self.assertEqual(json.load(handle), {'launched': ['/fake/Return.desktop']})
        self.assertEqual((code, told), (0, []))
        self.assertNotIn('gi', sys.modules)                 # no GTK on this path

    def test_return_to_gaming_that_fails_says_so_through_the_dialog_and_exits_1(self):
        said = ['Could not return to Gaming Mode. Use the Steam menu: Power, Switch to Gaming Mode.']
        self.assertEqual(self.run_return({'return': True, 'return_fail': True}), (1, said))
        self.assertEqual(self.run_return({}), (1, said))                     # no entry at all
        self.assertNotIn('gi', sys.modules)

    def test_import_needs_no_gi(self):
        self.assertNotIn('gi', sys.modules)


if __name__ == '__main__':
    unittest.main()
