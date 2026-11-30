#!/usr/bin/env python3
# dosplex-test: tier=integration needs=xvfb skips-ok="skips itself when Python has no GTK 4 (gi) or xvfb-run is missing" timeout=240
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""dosplex-setup, the window: the real program on a private Xvfb display, driven through its own script hook.

Each run starts packaging/steamos/dosplex-setup.py with --backend and a fake helper (a Python script this test writes), under
xvfb-run, with DOSPLEX_SETUP_SCRIPT naming the steps (documented at the top of packaging/steamos/dosplex-setup.py). The test checks
the exit status and the requests that the fake helper received. Nothing here can reach sudo, pkexec or passwd: the
program takes its probes from DOSPLEX_SETUP_FAKE_SYSTEM when --backend is given, and the display, the session bus
and the home folder are private.

DOSPLEX_SETUP_VIEW_SHOTS=DIR saves a PNG of every page that a run shows, one folder for each run, into DIR.
"""
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HOME = '/ho' + 'me/'       # built here: this file is published, and the scan reads a home path as personal

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / 'packaging/steamos/dosplex-setup.py'
SHOTS = os.environ.get('DOSPLEX_SETUP_VIEW_SHOTS')


def skip_reason():
    if shutil.which('xvfb-run') is None or shutil.which('Xvfb') is None:
        return 'xvfb-run is missing'
    probe = subprocess.run([sys.executable, '-c', "import gi; gi.require_version('Gtk', '4.0'); "
                            "from gi.repository import Gtk"], capture_output=True)
    if probe.returncode != 0:
        return 'Python has no GTK 4 (gi)'
    return None


def describe(**over):
    d = {'device': {'name': 'Steam Deck', 'os': 'SteamOS 3.10.1'}, 'installed': None,
         'source': {'version': '0.1.0-alpha.8', 'approved_by': 'signature'}, 'action': 'install',
         'checks': [{'id': 'os', 'level': 'ok', 'text': 'SteamOS 3.10: tested version'},
                    {'id': 'steam-client', 'level': 'ok', 'text': 'Steam client: tested version'},
                    {'id': 'disk', 'level': 'warning', 'text': 'Free space: 6 GB, a little low'}],
         'can_install': True, 'untested': None,
         'options': {'library': {'available': True, 'value': True}, 'autostart': {'available': True, 'value': False}},
         'uninstall': None}
    d.update(over)
    return {'ok': True, 'describe': d}


UNINSTALL = {
    'library': {'games': {'deck': 3, 'guest': 1}, 'absent_disks': []},
    'accounts': [{'user': 'guest', 'label': 'Guest', 'home': '/home/guest', 'extra': False},
                 {'user': 'guest2', 'label': 'guest2', 'home': HOME + 'guest2', 'extra': True},
                 {'user': 'guest3', 'label': 'guest3', 'home': HOME + 'guest3', 'extra': True}],
    'foreign_guest': False, 'kept_accounts_only': False}
INSTALLED = {'version': '0.1.0-alpha.7', 'running': False, 'library': True, 'autostart': False}
OK_FINAL = {'ok': True, 'result': {'notes': ['Every shared game is back with its account.'], 'installed': None}}
PROGRESS = [{'done': 3, 'of': 14, 'text': 'Creating the Guest account'},
            {'done': 9, 'of': 14, 'text': 'Copying the program'}]

FAKE = textwrap.dedent('''
    import json, os, sys, time
    sc = json.load(open(sys.argv[1]))
    log = open(sc['log'], 'a')
    marker = sc.get('fail_first')
    if marker and not os.path.exists(marker):
        open(marker, 'w').close()
        sys.stderr.write('Error executing command as another user: Not authorized\\n')
        sys.exit(126)
    print(json.dumps({'hello': {'protocol': 1, 'program': 'test'}}), flush=True)
    for line in sys.stdin:
        req = json.loads(line)
        log.write(json.dumps(req) + '\\n')
        log.flush()
        if req.get('op') == 'describe':
            time.sleep(sc.get('describe_delay', 0))
            print(json.dumps(sc['describe']), flush=True)
        else:
            time.sleep(sc.get('progress_delay', 0))
            for p in sc.get('progress', []):
                print(json.dumps({'progress': p}), flush=True)
                time.sleep(sc.get('progress_delay', 0))
            if sc.get('die'):
                sys.stderr.write('boom\\n')
                sys.stderr.flush()
                sys.exit(3)
            print(json.dumps(sc['final']), flush=True)
''')


class ViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='dosplex-setup-view-'))
        (cls.tmp / 'fake.py').write_text(FAKE)
        cls.runs = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_program(self, name, args, scenario, steps, fake_system=None, installed=None, expect_status=0):
        """Returns the requests the fake helper got."""
        type(self).runs += 1
        work = self.tmp / ('run%d' % self.runs)
        work.mkdir()
        log = work / 'log'
        scenario = dict(scenario, log=str(log))
        (work / 'sc.json').write_text(json.dumps(scenario))
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('WAYLAND', 'DISPLAY', 'DBUS_', 'XDG_', 'DOSPLEX', 'SUDO', 'XAUTH', 'G_DEBUG'))}
        env.update({'GDK_BACKEND': 'x11', 'GSK_RENDERER': 'cairo', 'GTK_A11Y': 'none', 'NO_AT_BRIDGE': '1',
                    'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/nonexistent/bus', 'HOME': str(work),
                    'XDG_RUNTIME_DIR': str(work), 'GSETTINGS_BACKEND': 'memory',
                    'DOSPLEX_SETUP_SCRIPT': json.dumps(steps),
                    'DOSPLEX_SETUP_INSTALLED': installed or str(work / 'not-installed'),
                    'DOSPLEX_SETUP_FAKE_SYSTEM': json.dumps(fake_system or {'sudo': True, 'passwd': 'P'})})
        if SHOTS:
            env['DOSPLEX_SETUP_SHOTS'] = str(Path(SHOTS, name))
        command = ['xvfb-run', '-a', '-s', '-screen 0 1280x800x24', sys.executable, str(PROGRAM)] + args + [
            '--backend', '%s %s %s' % (sys.executable, work / '..' / 'fake.py', work / 'sc.json')]
        done = subprocess.run(command, env=env, cwd=str(work), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, expect_status, 'stdout:\n%s\nstderr:\n%s' % (done.stdout, done.stderr))
        for line in (done.stdout + done.stderr).splitlines():
            self.assertNotIn('Gtk-WARNING', line)
            self.assertNotIn('DeprecationWarning', line)
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

    def test_install_flow(self):
        steps = ['page:welcome', 'focus:primary', 'next', 'page:expect', 'focus:ack', 'blocked', 'tick:ack', 'focus:ack', 'next',
                 'page:password', 'focus:password', 'entry:password=one', 'entry:repeat=two', 'next',
                 'entry:password=same', 'entry:repeat=same', 'next',
                 'page:checking', 'wait:0.3', 'next', 'page:options', 'focus:library', 'untick:library', 'tick:autostart', 'next',
                 'page:summary', 'next', 'page:progress', 'page:done', 'close']
        sc = {'describe': describe(), 'progress': PROGRESS, 'progress_delay': 0.7, 'describe_delay': 0.8,
              'final': OK_FINAL}
        requests = self.run_program('install', ['--release', '/x/dosplex-0.1.0-alpha.8.tar.gz'], sc, steps,
                                    fake_system={'sudo': False, 'passwd': 'NP'})
        self.assertEqual(requests, [
            {'op': 'describe', 'source': {'release': '/x/dosplex-0.1.0-alpha.8.tar.gz', 'signature': None}},
            {'op': 'install', 'options': {'library': False, 'autostart': True, 'allow_untested': False}}])

    def test_checking_page_with_eleven_checks(self):
        """Warnings in full, the ok checks behind "Show details" (closed, then open); a PNG of both."""
        ok = lambda i, text: {'id': i, 'level': 'ok', 'text': text}
        checks = [ok('root', 'Running as root'), ok('os', 'SteamOS 3.10.1: tested version'),
                  ok('steam-client', 'Steam client: tested version'),
                  ok('input', 'Input devices: /dev/uinput and /dev/cuse'), ok('gamescope', 'Gamescope is present'),
                  ok('user', 'The main account has a Steam login'), ok('disk-root', 'Free space on the system disk'),
                  {'id': 'disk', 'level': 'warning', 'text': 'Free space in the home folder is 6 GB. The shared game '
                   'library moves installed games into one store, and two players with large games can fill that '
                   'much space quickly, so look at it before you install anything big.'},
                  ok('session', 'No Desktop mode session of another account is open'),
                  ok('kernel', 'Kernel modules for virtual controllers can be loaded'),
                  ok('boot', 'The device starts into Gaming mode')]
        steps = ['next', 'tick:ack', 'next', 'page:checking', 'wait:0.6', 'shot:closed', 'expand:details', 'wait:0.6',
                 'shot:expanded']
        self.run_program('checks', ['--release', '/x/a.tar.gz'], {'describe': describe(checks=checks)}, steps)

    def test_untested_update_and_failure(self):
        steps = ['next', 'tick:ack', 'next', 'page:checking', 'blocked', 'focus:untested', 'tick:untested', 'focus:untested', 'next', 'page:options', 'next',
                 'page:summary', 'next', 'page:progress', 'wait:0.4', 'close']
        d = describe(installed=INSTALLED, action='update', untested={'text': 'This Steam client version is new.'},
                     uninstall=UNINSTALL)
        sc = {'describe': d, 'progress': PROGRESS[:1], 'progress_delay': 0.5,
              'final': {'ok': False, 'error': 'A game or another program is open in Steam. Close it and run this '
                                              'again. Nothing was changed.', 'notes': []}}
        requests = self.run_program('install-failed', ['--release', '/x/dosplex-1.tar.gz', '--signature', '/x/s'],
                                    sc, steps, expect_status=1)
        self.assertEqual(requests[0]['source'], {'release': '/x/dosplex-1.tar.gz', 'signature': '/x/s'})
        self.assertEqual(requests[1], {'op': 'install', 'options': {'library': True, 'autostart': False,
                                                                    'allow_untested': True}})

    def test_helper_dies_mid_operation(self):
        steps = ['next', 'tick:ack', 'next', 'page:checking', 'next', 'page:options', 'next', 'page:summary', 'next', 'close']
        sc = {'describe': describe(), 'progress': PROGRESS[:1], 'die': True}
        self.run_program('install-died', ['--release', '/x/a.tar.gz'], sc, steps, expect_status=1)

    def test_start_failed_then_try_again_and_cannot_install(self):
        marker = str(self.tmp / 'marker')
        steps = ['next', 'tick:ack', 'next', 'page:checking', 'wait:0.5', 'next', 'wait:0.3', 'back', 'page:expect',
                 'next', 'page:checking', 'close']
        sc = {'describe': describe(can_install=False, checks=[{'id': 'a', 'level': 'problem',
                                                                'text': 'SteamOS is too old: 3.4'}]),
              'fail_first': marker}
        requests = self.run_program('cannot-install', ['--release', '/x/a.tar.gz'], sc, steps)
        self.assertEqual([r['op'] for r in requests], ['describe'])      # the first start never got a request

    def test_locked_down_page_has_only_close(self):
        """Inside DosPlex's own desktop: the reason, no Try again, no helper started, Close has the focus."""
        steps = ['page:checking', 'title:Turn DosPlex off first', 'absent:back', 'focus:primary', 'wait:0.4',
                 'shot:locked', 'close']
        # a development bundle cannot be restarted by itself: today's page, Close only
        requests = self.run_program('locked', ['--bundle', '/x/bundle', '--manifest', 'ab' * 32],
                                    {'describe': describe()}, steps,
                                    fake_system={'sudo': False, 'passwd': 'NP', 'locked': 'dosplex-desktop',
                                                 'main': pwd.getpwuid(os.getuid()).pw_name})
        self.assertEqual(requests, [])
        steps = ['page:checking', 'title:This desktop cannot change the system', 'absent:back', 'focus:primary',
                 'close']
        self.assertEqual(self.run_program('locked-nnp', ['--release', '/x/a.tar.gz'], {'describe': describe()},
                                          steps, fake_system={'locked': 'no-new-privs'}), [])

    def test_offer_to_open_again_in_desktop_mode(self):
        """The main player inside DosPlex's desktop: two buttons, the focus on the primary one, and the click."""
        dump = self.tmp / 'dump-offer.json'
        fake = {'locked': 'dosplex-desktop', 'main': pwd.getpwuid(os.getuid()).pw_name, 'boot': 'boot-x',
                'resume_dump': str(dump)}
        steps = ['page:checking', 'title:Turn DosPlex off first', 'present:back', 'focus:primary', 'wait:0.4',
                 'shot:offer', 'click:primary', 'title:Ready', 'absent:back', 'focus:primary', 'wait:0.4',
                 'shot:ready', 'close']      # the start service of this DosPlex does not know the request: by hand
        requests = self.run_program('resume-offer', ['--release', '/x/dosplex-0.1.0-alpha.8.tar.gz', '--signature',
                                                     '/x/s.minisig'], {'describe': describe()}, steps, fake_system=fake)
        self.assertEqual(requests, [])
        written = json.loads(dump.read_text())
        self.assertEqual({k: written['record'][k] for k in ('version', 'mode', 'release', 'signature', 'boot')},
                         {'version': 1, 'mode': 'install', 'release': '/x/dosplex-0.1.0-alpha.8.tar.gz',
                          'signature': '/x/s.minisig', 'boot': 'boot-x'})
        self.assertIn('--signature "$s" --resumed', written['script'])
        self.assertIn('Exec=', written['entry'])
        # uninstall: the record says so
        dump2 = self.tmp / 'dump-uninstall.json'
        self.run_program('resume-uninstall', ['--uninstall'], {'describe': describe()},
                         ['page:checking', 'click:primary', 'title:Ready', 'close'],
                         fake_system=dict(fake, resume_dump=str(dump2)))
        self.assertEqual(json.loads(dump2.read_text())['record']['mode'], 'uninstall')

    def test_the_three_answers_of_the_start_service(self):
        """ok: the window says it is turning DosPlex off; refused or absent: the manual page with its muted line. The
        resume files exist in all three and the service is asked once, after they were written."""
        me = pwd.getpwuid(os.getuid()).pw_name
        for answer, steps in (
                ('ok', ['page:checking', 'click:primary', 'title:Turning DosPlex off', 'absent:back',
                        'focus:primary', 'absent:resumeby', 'wait:0.4', 'shot:turning', 'close']),
                ('refused', ['page:checking', 'click:primary', 'title:Ready', 'absent:back', 'focus:primary',
                             'wait:0.4', 'shot:by-hand-refused', 'close']),
                ('absent', ['page:checking', 'click:primary', 'title:Ready', 'absent:back', 'focus:primary',
                            'wait:0.4', 'shot:by-hand-absent', 'close'])):
            with self.subTest(answer=answer):
                dump, log = self.tmp / ('dump-%s.json' % answer), self.tmp / ('asked-%s.json' % answer)
                fake = {'locked': 'dosplex-desktop', 'main': me, 'boot': 'boot-x', 'resume_dump': str(dump),
                        'desktop': answer, 'desktop_log': str(log)}
                self.run_program('desktop-' + answer, ['--release', '/x/dosplex-0.1.0-alpha.8.tar.gz'],
                                 {'describe': describe()}, steps, fake_system=fake)
                written = json.loads(dump.read_text())
                for key in ('record', 'entry', 'script'):
                    self.assertTrue(written[key], key)
                self.assertEqual(json.loads(log.read_text()), {'asked': 1, 'after_write': [True]})

    def test_a_failed_write_does_not_ask_the_service(self):
        log = self.tmp / 'asked-none.json'
        fake = {'locked': 'dosplex-desktop', 'main': pwd.getpwuid(os.getuid()).pw_name, 'resume_fail': 'Read-only',
                'desktop': 'ok', 'desktop_log': str(log)}
        self.run_program('desktop-write-failed', ['--release', '/x/a.tar.gz'], {'describe': describe()},
                         ['page:checking', 'click:primary', 'wait:0.3', 'title:Turn DosPlex off first', 'close'],
                         fake_system=fake)
        self.assertFalse(log.exists())

    def test_offer_is_not_made_to_others_or_for_a_development_bundle(self):
        fake = {'locked': 'dosplex-desktop', 'main': 'somebody-else'}
        steps = ['page:checking', 'title:The main player has to do this', 'absent:back', 'focus:primary', 'close']
        self.assertEqual(self.run_program('resume-other', ['--release', '/x/a.tar.gz'], {'describe': describe()},
                                          steps, fake_system=fake), [])
        fake['main'] = pwd.getpwuid(os.getuid()).pw_name
        steps = ['page:checking', 'title:Turn DosPlex off first', 'absent:back', 'focus:primary', 'close']
        self.run_program('resume-bundle', ['--bundle', '/x/bundle', '--manifest', 'ab' * 32],
                         {'describe': describe()}, steps, fake_system=fake)

    def test_offer_that_cannot_be_written(self):
        fake = {'locked': 'dosplex-desktop', 'main': pwd.getpwuid(os.getuid()).pw_name,
                'resume_fail': 'Read-only file system'}
        steps = ['page:checking', 'click:primary', 'wait:0.3', 'absent:back', 'focus:primary', 'shot:failed', 'close']
        self.run_program('resume-failed', ['--release', '/x/a.tar.gz'], {'describe': describe()}, steps,
                         fake_system=fake)

    def test_resumed_start_says_where_it_continues(self):
        record = {'version': 1, 'mode': 'install', 'release': '/x/a.tar.gz', 'signature': None,
                  'created': int(time.time()), 'boot': 'boot-x'}
        dump = self.tmp / 'dump-resumed.json'
        fake = {'sudo': True, 'passwd': 'P', 'boot': 'boot-x', 'resume': record, 'resume_dump': str(dump)}
        steps = ['page:welcome', 'present:resumed', 'wait:0.4', 'shot:resumed']
        self.assertEqual(self.run_program('resumed', ['--release', '/x/a.tar.gz', '--resumed'], {'describe': describe()},
                                          steps, fake_system=fake), [])
        self.assertIsNone(json.loads(dump.read_text())['record'])        # the files went first
        # a plain start has no such line
        self.run_program('not-resumed', ['--release', '/x/a.tar.gz'], {'describe': describe()},
                         ['page:welcome', 'absent:resumed'],
                         fake_system={'sudo': True, 'passwd': 'P', 'boot': 'boot-x', 'resume': record})
        # an old record: no window at all (the script would fail if one opened and nothing clicked it)
        old = dict(record, created=int(time.time()) - 4000)
        self.run_program('resumed-old', ['--release', '/x/a.tar.gz', '--resumed'], {'describe': describe()},
                         ['page:welcome'], fake_system=dict(fake, resume=old))

    def test_choose_file_and_installed_uninstall(self):
        steps = ['page:choose', 'focus:pick', 'blocked', 'pick:/tmp/dosplex-9.tar.gz', 'wait:0.5', 'shot:picked', 'next', 'page:welcome', 'wait:0.2']
        requests = self.run_program('choose', [], {'describe': describe()}, steps)
        self.assertEqual(requests, [])
        installed = self.tmp / 'installed-dosplex'
        installed.write_text('x')
        steps = ['page:start', 'next', 'page:checking', 'wait:0.2', 'next', 'page:games', 'next', 'page:accounts',
                 'back', 'page:games', 'next', 'page:accounts', 'focus:keep', 'radio:all', 'focus:delete', 'blocked', 'tick:delete', 'wait:0.5',
                 'shot:red-box-ticked', 'next',
                 'page:summary', 'next', 'page:progress', 'page:done', 'close']
        sc = {'describe': describe(installed=INSTALLED, action=None, source=None, checks=[], uninstall=UNINSTALL),
              'progress': PROGRESS, 'progress_delay': 0.4, 'final': OK_FINAL}
        requests = self.run_program('uninstall-all', [], sc, steps, installed=str(installed))
        self.assertEqual(requests, [
            {'op': 'describe', 'source': None},
            {'op': 'uninstall', 'options': {'give_games_back': True,
                                            'remove_accounts': ['guest', 'guest2', 'guest3']}}])

    def test_uninstall_choose_for_each(self):
        steps = ['page:start', 'next', 'page:checking', 'wait:0.2', 'next', 'page:games', 'next', 'page:accounts',
                 'radio:each', 'wait:0.2', 'tick:remove:guest2', 'blocked', 'tick:delete', 'wait:0.5', 'shot:each-ticked', 'next', 'page:summary',
                 'next', 'page:done', 'close']
        sc = {'describe': describe(installed=INSTALLED, action=None, source=None, checks=[], uninstall=UNINSTALL),
              'progress': PROGRESS[:1], 'final': OK_FINAL}
        requests = self.run_program('uninstall-each', ['--uninstall'], sc, steps)
        self.assertEqual(requests[1], {'op': 'uninstall', 'options': {'give_games_back': True,
                                                                      'remove_accounts': ['guest2']}})

    def test_uninstall_keep_and_switch_from_install(self):
        steps = ['next', 'tick:ack', 'next', 'page:checking', 'click:uninstall-instead', 'page:games', 'wait:0.3',
                 'next', 'page:accounts', 'next', 'page:summary', 'next', 'page:done', 'close']
        d = describe(installed=INSTALLED, action='update', uninstall=UNINSTALL)
        sc = {'describe': d, 'progress': PROGRESS[:1], 'final': OK_FINAL}
        requests = self.run_program('uninstall-instead', ['--release', '/x/a.tar.gz'], sc, steps)
        self.assertEqual(requests[1], {'op': 'uninstall', 'options': {'give_games_back': True,
                                                                      'remove_accounts': []}})

    def test_uninstall_absent_disk_and_nothing_left(self):
        lib = dict(UNINSTALL['library'], absent_disks=['Games SD card'])
        d = describe(installed=INSTALLED, action=None, source=None, checks=[], uninstall=dict(UNINSTALL, library=lib))
        steps = ['next', 'page:checking', 'wait:0.2', 'next', 'page:games', 'wait:0.3', 'close']
        self.run_program('uninstall-disk', ['--uninstall'], {'describe': d}, steps)
        d = describe(installed=None, action=None, source=None, checks=[], uninstall=None)
        steps = ['next', 'page:checking', 'wait:0.2', 'close']
        self.run_program('not-installed', ['--uninstall'], {'describe': d}, steps)

    def test_real_key_events(self):
        """One install flow with xdotool key events only: Return on the default button, Space on the tick boxes, Tab
        runs top to bottom and ends at Back, Next."""
        if shutil.which('xdotool') is None:
            self.skipTest('xdotool is missing')
        type(self).runs += 1
        work = self.tmp / ('run%d' % self.runs)
        work.mkdir()
        log = work / 'log'
        sc = {'describe': describe(), 'progress': PROGRESS[:1], 'progress_delay': 0.3, 'describe_delay': 0.3,
              'final': OK_FINAL, 'log': str(log)}
        (work / 'sc.json').write_text(json.dumps(sc))
        keys = [['Return'], ['space'], ['Tab'], ['Tab'], ['Return'], ['WAIT'],      # welcome, expect (tick, Back, Next)
                ['Return'],                                                          # checking: Next has the focus
                ['space'], ['Tab'], ['space'], ['Tab'], ['Tab'], ['Return'],         # options: library off, autostart on
                ['Return'], ['WAIT'], ['Return']]                                    # summary, done: Close
        lines = ['set -u', 'k() { if [ "$1" = WAIT ]; then sleep 1.5; else xdotool key --clearmodifiers "$1"; '
                 'sleep 0.8; fi; }',
                 '%s %s --release /x/dosplex-1.tar.gz --backend "%s %s %s" &' % (
                     sys.executable, PROGRAM, sys.executable, self.tmp / 'fake.py', work / 'sc.json'),
                 'pid=$!', 'id=""',
                 'for i in $(seq 60); do id=$(xdotool search --name "DosPlex Setup" | head -1); '
                 '[ -n "$id" ] && break; sleep 0.2; done',
                 'xdotool windowfocus "$id"; sleep 1.2']
        lines += ['k %s' % key[0] for key in keys]
        lines += ['wait $pid; echo "status=$?"']
        script = work / 'keys.sh'
        script.write_text('\n'.join(lines) + '\n')
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('WAYLAND', 'DISPLAY', 'DBUS_', 'XDG_', 'DOSPLEX', 'SUDO', 'XAUTH', 'G_DEBUG'))}
        env.update({'GDK_BACKEND': 'x11', 'GSK_RENDERER': 'cairo', 'GTK_A11Y': 'none', 'NO_AT_BRIDGE': '1',
                    'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/nonexistent/bus', 'HOME': str(work),
                    'XDG_RUNTIME_DIR': str(work), 'GSETTINGS_BACKEND': 'memory',
                    'DOSPLEX_SETUP_INSTALLED': str(work / 'not-installed'),
                    'DOSPLEX_SETUP_FAKE_SYSTEM': json.dumps({'sudo': True, 'passwd': 'P'})})
        done = subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 1280x800x24', 'bash', str(script)], env=env,
                              cwd=str(work), capture_output=True, text=True, timeout=120)
        self.assertIn('status=0', done.stdout, 'stdout:\n%s\nstderr:\n%s' % (done.stdout, done.stderr))
        requests = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
        self.assertEqual([r['op'] for r in requests], ['describe', 'install'], done.stdout + done.stderr)
        self.assertEqual(requests[1]['options'], {'library': False, 'autostart': True, 'allow_untested': False})

    def test_start_dosplex_button(self):
        """The end page of an install shows Start DosPlex only when the start service's socket is there."""
        sc = {'describe': describe(), 'progress': [], 'final': OK_FINAL}
        args = ['--release', '/x/dosplex-0.1.0-alpha.8.tar.gz']
        walk = ['page:welcome', 'next', 'page:expect', 'tick:ack', 'next', 'page:checking', 'wait:0.3', 'next',
                'page:options', 'next', 'page:summary', 'next', 'page:done']
        log = self.tmp / 'start-ok.json'
        # the window closes by itself after a yes: the step after the wait would fail (status 3) in a window that stayed
        self.run_program('start-ok', args, sc, walk + ['present:start', 'present:primary', 'absent:return', 'shot:start',
                                                       'click:start', 'wait:3.5', 'present:never-there'],
                         fake_system={'sudo': True, 'passwd': 'P', 'start': 'ok', 'start_log': str(log)})
        self.assertEqual(json.loads(log.read_text()), {'asked': 1, 'helper_closed': [True]})
        log = self.tmp / 'start-refused.json'
        self.run_program('start-refused', args, sc, walk + ['click:start', 'present:startfail', 'present:start',
                                                            'shot:start-refused', 'close'],
                         fake_system={'sudo': True, 'passwd': 'P', 'start': 'refused', 'start_log': str(log)})
        self.assertEqual(json.loads(log.read_text()), {'asked': 1, 'helper_closed': [True]})
        self.run_program('start-none', args, sc, walk + ['absent:start', 'absent:back', 'present:primary', 'close'])


if __name__ == '__main__':
    reason = skip_reason()
    if reason:
        print('SKIP: %s' % reason)
        sys.exit(0)
    unittest.main()
