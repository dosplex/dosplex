#!/usr/bin/env python3
# dosplex-test: tier=unit timeout=120
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""packaging/setup/install-dosplex.desktop: the file people double-click in Desktop mode to install DosPlex.

The test reads the Exec line the way the Desktop Entry Specification says (string escapes first, then the quoting of
an argument, then the field codes), puts the folder of a desktop file in place of %k and runs the argv it gets in a
temporary folder. The archive is a fake; `python3`, `kdialog` and `zenity` are stubs, first on PATH, that write down
what they were asked.
"""
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / 'packaging' / 'setup' / 'install-dosplex.desktop'
NO_ARCHIVE = 'Put dosplex-VERSION.tar.gz and its .minisig file in the same folder as this file. Then start it again.'
NO_SETUP = 'This release has no visual installer. Install it from a terminal: see dosplex.org'
RESERVED = set(' \t\n"\'\\><~|&;$*?#()`')


def entries(path):
    """The keys of the [Desktop Entry] group, as written (no unescaping yet)."""
    found, group = {}, None
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        if line.startswith('['):
            group = line.strip()
        elif group == '[Desktop Entry]':
            key, _, value = line.partition('=')
            found[key] = value
    return found


def unescape_string(value):
    """The escape rule of values of type string: \\s \\n \\t \\r and \\\\."""
    table = {'s': ' ', 'n': '\n', 't': '\t', 'r': '\r', '\\': '\\'}
    return re.sub(r'\\(.)', lambda m: table.get(m.group(1), m.group(0)), value)


def split_exec(text):
    """The arguments of an Exec value, after the string escapes: [(argument, quoted)]. An argument is cut at a space
    that is not inside double quotes; inside them a backslash makes the next character (one of " ` $ \\) literal."""
    arguments, current, quoted, inside, index = [], '', False, False, 0
    started = False
    while index < len(text):
        char = text[index]
        if inside:
            if char == '\\':
                index += 1
                if index >= len(text) or text[index] not in '"`$\\':
                    raise ValueError('a backslash inside quotes has to be followed by one of " ` $ \\')
                current += text[index]
            elif char == '"':
                inside = False
            else:
                current += char
        elif char == '"':
            inside, quoted, started = True, True, True
        elif char == ' ':
            if started:
                arguments.append((current, quoted))
                current, quoted, started = '', False, False
        elif char in RESERVED:
            raise ValueError('the reserved character %r is outside quotes' % char)
        else:
            current += char
            started = True
        index += 1
    if inside:
        raise ValueError('a quote is not closed')
    if started:
        arguments.append((current, quoted))
    return arguments


def expand(arguments, location):
    """Field codes: %k is the location, %% a percent sign. Another code in this file is a mistake. Field codes are
    not allowed inside a quoted argument."""
    result = []
    for argument, quoted in arguments:
        out, index = '', 0
        while index < len(argument):
            char = argument[index]
            if char != '%':
                out += char
            else:
                if quoted:
                    raise ValueError('a field code or % inside a quoted argument: %r' % argument[:60])
                index += 1
                code = argument[index] if index < len(argument) else ''
                if code == '%':
                    out += '%'
                elif code == 'k':
                    out += str(location)
                else:
                    raise ValueError('field code %%%s is not expected' % code)
            index += 1
        result.append(out)
    return result


def make_archive(path, version, with_setup=True):
    base = 'dosplex-%s' % version
    members = {base + '/dosplex': b'#!/usr/bin/env python3\n', base + '/manifest.json': b'{}',
               base + '/bundle/bin/other-tool': b'not to be extracted',
               base + '/bundle/share/dosplex/other/file': b'not to be extracted',
               base + '/bundle/libexec/dosplex-session-manager.py': b'not to be extracted'}
    if with_setup:
        members.update({base + '/bundle/bin/dosplex-setup': b'#!/usr/bin/env python3\n',
                        base + '/bundle/share/dosplex/setup/window.ui': b'<interface/>',
                        base + '/bundle/share/dosplex/icons/dosplex.png': b'png'})
    with tarfile.open(path, 'w:gz') as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(data))
    return path


STUB = '''#!/bin/sh
{ printf '%s' "$(basename "$0")"; for a in "$@"; do printf '\\t%s' "$a"; done; printf '\\n'; } >> "$STUB_LOG"
'''
STUB_PYTHON = STUB + '''(cd "$(dirname "$1")/../../.." && find . -type f | sed 's|^\\./||' | sort) >> "$STUB_LOG.files"
exit "${STUB_EXIT:-0}"
'''


class Launcher(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dosplex-launcher-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.stubs = self.root / 'stubs'
        self.stubs.mkdir()
        for name, text in (('python3', STUB_PYTHON), ('kdialog', STUB), ('zenity', STUB)):
            (self.stubs / name).write_text(text)
            (self.stubs / name).chmod(0o755)
        # the real tools the script uses, and no kdialog or zenity of this machine
        self.tools = self.root / 'tools'
        self.tools.mkdir()
        for name in ('sh', 'tar', 'gzip', 'mktemp', 'ls', 'head', 'dirname', 'basename', 'rm', 'find', 'sed', 'sort',
                     'stat', 'cat', 'dash', 'bash'):
            found = shutil.which(name)
            if found:
                (self.tools / name).symlink_to(found)
        self.log = self.root / 'calls.log'
        self.runtime = self.root / 'run time'          # a folder with a space, as XDG_RUNTIME_DIR may be
        self.runtime.mkdir()

    def argv(self, folder):
        value = entries(LAUNCHER)['Exec']
        arguments = split_exec(unescape_string(value))
        return expand(arguments, Path(folder) / 'install-dosplex.desktop')

    def run_launcher(self, folder, runtime=True, **extra):
        env = {'PATH': '%s:%s' % (self.stubs, self.tools), 'STUB_LOG': str(self.log), 'HOME': str(self.root)}
        if runtime:
            env['XDG_RUNTIME_DIR'] = str(self.runtime)
        env.update(extra)
        proc = subprocess.run(self.argv(folder), cwd=self.root, env=env, capture_output=True, text=True, timeout=60)
        return proc

    def calls(self):
        try:
            return [line.split('\t') for line in self.log.read_text().splitlines()]
        except OSError:
            return []

    def downloads(self, name='downloads', archives=(('0.1.0-alpha.8', True),)):
        folder = self.root / name
        folder.mkdir()
        for version, with_setup in archives:
            make_archive(folder / ('dosplex-%s.tar.gz' % version), version, with_setup)
            (folder / ('dosplex-%s.manifest.json.minisig' % version)).write_text('signature')
        return folder

    # --- the file itself ---------------------------------------------------------------------------------------
    def test_the_desktop_entry_says_what_it_is(self):
        found = entries(LAUNCHER)
        self.assertEqual({key: found[key] for key in ('Type', 'Name', 'Comment', 'Icon', 'Terminal')},
                         {'Type': 'Application', 'Name': 'Install DosPlex',
                          'Comment': 'Install DosPlex from the release file in this folder',
                          'Icon': 'system-software-install', 'Terminal': 'false'})
        lines = LAUNCHER.read_text(encoding='utf-8').splitlines()
        self.assertEqual(lines[0], '# SPDX-License-Identifier: AGPL-3.0-or-later')
        self.assertTrue(lines[1].startswith('# Copyright 2026 '))

    def test_the_exec_line_follows_the_quoting_rules_of_the_specification(self):
        arguments = split_exec(unescape_string(entries(LAUNCHER)['Exec']))
        self.assertEqual([a for a, _ in arguments][:2], ['sh', '-c'])
        self.assertEqual([a for a, _ in arguments][3:], ['sh', '%k'])
        script, quoted = arguments[2]
        self.assertTrue(quoted)
        self.assertEqual([q for _, q in arguments], [False, False, True, False, False])
        self.assertNotIn('%', script)                   # no field code (and no stray percent sign) in the script
        self.assertEqual(self.argv('/some/folder')[-1], '/some/folder/install-dosplex.desktop')
        # a $ is written as \\$ in the file: the string escape makes it \$, the quoting rule makes it $
        self.assertIn('\\\\$', entries(LAUNCHER)['Exec'])

    def test_the_script_only_extracts_what_the_setup_program_needs(self):
        script = self.argv('/x')[2]
        for pattern in ('*/dosplex', '*/bundle/bin/dosplex-setup', '*/bundle/share/dosplex/setup/*',
                        '*/bundle/share/dosplex/icons/*'):
            self.assertIn("'%s'" % pattern, script)
        self.assertEqual(script.count("'*/"), 4)

    # --- running it --------------------------------------------------------------------------------------------
    def test_it_extracts_the_few_files_and_runs_the_setup_program_on_the_archive(self):
        folder = self.downloads()
        proc = self.run_launcher(folder)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        name, program, flag, archive = calls[0]
        self.assertEqual((name, flag), ('python3', '--release'))
        self.assertEqual(archive, str(folder / 'dosplex-0.1.0-alpha.8.tar.gz'))
        self.assertTrue(program.startswith(str(self.runtime) + '/dosplex-setup.'), program)
        self.assertTrue(program.endswith('/dosplex-0.1.0-alpha.8/bundle/bin/dosplex-setup'), program)
        extracted = (self.root / 'calls.log.files').read_text().split()
        self.assertEqual(extracted, ['dosplex-0.1.0-alpha.8/bundle/bin/dosplex-setup',
                                     'dosplex-0.1.0-alpha.8/bundle/share/dosplex/icons/dosplex.png',
                                     'dosplex-0.1.0-alpha.8/bundle/share/dosplex/setup/window.ui',
                                     'dosplex-0.1.0-alpha.8/dosplex'])
        self.assertEqual(list(self.runtime.iterdir()), [])          # the private folder is removed afterwards
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['dosplex-0.1.0-alpha.8.manifest.json.minisig', 'dosplex-0.1.0-alpha.8.tar.gz'])

    def test_the_temporary_folder_is_private_and_falls_back_to_tmp(self):
        folder = self.downloads()
        seen = self.root / 'seen'
        (self.stubs / 'python3').write_text(
            '#!/bin/sh\nstat -c "%a %n" "$(dirname "$(dirname "$(dirname "$(dirname "$1")")")")" > ' + str(seen) + '\n')
        proc = self.run_launcher(folder, runtime=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        mode, place = seen.read_text().split(' ', 1)
        self.assertEqual(mode, '700')
        self.assertTrue(place.startswith('/tmp/dosplex-setup.'), place)

    def test_a_folder_with_a_space_works(self):
        folder = self.downloads('my downloads & more')
        proc = self.run_launcher(folder)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.calls()[0][3], str(folder / 'dosplex-0.1.0-alpha.8.tar.gz'))

    def test_a_file_url_for_the_location_works_too(self):
        folder = self.downloads()
        script = self.argv(folder)
        script[-1] = 'file://' + script[-1]
        env = {'PATH': '%s:%s' % (self.stubs, self.tools), 'STUB_LOG': str(self.log), 'XDG_RUNTIME_DIR': str(self.runtime)}
        self.assertEqual(subprocess.run(script, env=env, cwd=self.root, capture_output=True).returncode, 0)
        self.assertEqual(self.calls()[0][3], str(folder / 'dosplex-0.1.0-alpha.8.tar.gz'))

    def test_the_newest_archive_wins(self):
        folder = self.downloads(archives=(('0.1.0-alpha.7', True), ('0.1.0-alpha.8', True)))
        now = time.time()
        os.utime(folder / 'dosplex-0.1.0-alpha.8.tar.gz', (now - 1000, now - 1000))
        os.utime(folder / 'dosplex-0.1.0-alpha.7.tar.gz', (now, now))
        self.assertEqual(self.run_launcher(folder).returncode, 0)
        self.assertEqual(self.calls()[0][3], str(folder / 'dosplex-0.1.0-alpha.7.tar.gz'))
        self.assertTrue(self.calls()[0][1].endswith('/dosplex-0.1.0-alpha.7/bundle/bin/dosplex-setup'))

    def test_without_an_archive_it_says_where_to_put_the_files_and_starts_nothing(self):
        folder = self.root / 'empty'
        folder.mkdir()
        (folder / 'notes.tar.gz').write_text('not ours')
        proc = self.run_launcher(folder)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.calls(), [['kdialog', '--sorry', NO_ARCHIVE]])
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_an_archive_without_the_setup_program_says_to_use_the_terminal(self):
        folder = self.downloads(archives=(('0.1.0-alpha.7', False),))
        proc = self.run_launcher(folder)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.calls(), [['kdialog', '--sorry', NO_SETUP]])
        self.assertEqual(list(self.runtime.iterdir()), [])          # nothing is left behind

    def test_zenity_is_the_fallback_when_there_is_no_kdialog(self):
        (self.stubs / 'kdialog').unlink()
        folder = self.root / 'empty'
        folder.mkdir()
        proc = self.run_launcher(folder)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.calls(), [['zenity', '--error', '--text', NO_ARCHIVE]])

    def test_the_exit_status_of_the_setup_program_is_the_one_of_the_launcher(self):
        folder = self.downloads()
        self.assertEqual(self.run_launcher(folder, STUB_EXIT='3').returncode, 3)

    def test_the_resume_script_takes_out_the_same_four_patterns(self):
        """The window's one-time restart script (packaging/steamos/dosplex-setup.py) repeats the launcher's tar call."""
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('dosplex_setup_for_launcher',
                                                      str(ROOT / 'packaging/steamos/dosplex-setup.py'))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        exec_line = LAUNCHER.read_text(encoding='utf-8')
        after = exec_line.split('--no-wildcards-match-slash', 1)[1].split(';', 1)[0]
        launcher = tuple(re.findall(r"'([^']+)'", after))
        self.assertEqual(len(launcher), 4)
        self.assertEqual(launcher, module.TAR_PATTERNS)
        script = module.build_resume({'mode': 'install', 'release': '/x/a.tar.gz', 'signature': None}, '/fake-home',
                                     1, 'b')['script']
        tar_line = [l for l in script.splitlines() if l.startswith('tar ')][0]
        self.assertEqual(tuple(re.findall(r"'([^']+)'", tar_line)), launcher)
        self.assertIn('--wildcards --no-wildcards-match-slash', tar_line)


if __name__ == '__main__':
    unittest.main()
