#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""dosplex-setup: the visual installer and uninstaller of DosPlex for Desktop mode.

It asks the questions and shows the progress. It installs nothing itself: a root helper, `dosplex setup-backend`,
does the work and the two talk in JSON lines (docs/setup-interface.md).

    dosplex-setup [--release ARCHIVE [--signature FILE]] [--bundle DIR --manifest SHA256] [--uninstall]
                  [--resumed] [--backend COMMAND]
    dosplex-setup --return-to-gaming

--return-to-gaming opens no window and imports no GTK: it launches SteamOS's own Return to Gaming Mode desktop entry
(the target of DosPlex's "Return to Gaming Mode" menu entry) and exits 0, or says it could not and exits 1.

--resumed is only for the one-time autostart entry that the window arranges inside DosPlex's own desktop (see
write_resume): it removes that entry first and ends without a window when the record it left is missing, older than an
hour, from another boot, or when this is still a place that cannot install.

The file has two layers. The model (no gi import): source detection, the backend client and the Wizard, which knows
the pages, what Next may do and the exact request to send. The GTK 4 view, imported in main() only.

Hooks for tests (all of them are used by tests/dosplex-setup-view-test.py only):
  --backend COMMAND            replaces how the helper is started (shell-split). It also means that no sudo or passwd
                               probe runs on the machine; DOSPLEX_SETUP_FAKE_SYSTEM, a JSON object, then says what
                               the probes find: {"sudo": false, "passwd": "NP", "set_password": "ok"|"DETAIL",
                               "locked": "dosplex-desktop"|"no-new-privs"}. More keys, all optional, for the
                               offer to open again in Desktop mode: "main": the main player's account (default
                               "deck"), "boot": the current boot id (default "boot-1"), "now": the clock in Unix
                               seconds, "resume": an existing record (a JSON object), "resume_fail": text; writing
                               then fails with that text, "resume_dump": a file that gets a JSON object
                               {"record", "entry", "script"} after every write or removal (null once removed),
                               "desktop": "ok" | "refused" | "absent" (default): what the start service answers to
                               the request that turns DosPlex off and switches to Desktop mode (ask_desktop);
                               FakeSystem.desktop_asked counts how often it was asked, and "desktop_log" names a
                               file that gets {"asked": N, "after_write": [bool per ask: were the resume files
                               already in place]} after every ask.
                               "return": true|false (default false): whether SteamOS's Return to Gaming Mode
                               desktop entry exists (for --return-to-gaming); "return_fail": true: launching it
                               fails; "return_log": a file that gets {"launched": [path, ...]} after every launch.
                               "start": "ok" | "refused" | "absent" (default): whether the start service's socket
                               is there and what it answers to "start" (start_dosplex); "absent" means there is no
                               Start DosPlex button on the last page. FakeSystem.start_asked counts the requests;
                               "start_log" names a file that gets {"asked": N, "helper_closed": [bool per ask: was
                               the helper's input already closed]} after every ask.
                               Nothing is written to the real home folder.
  DOSPLEX_SETUP_INSTALLED      path that stands for /opt/dosplex/bin/dosplex (also the last place the helper is sought).
  DOSPLEX_SETUP_SCRIPT         a JSON list of steps the view runs by itself, one every 100 ms, each retried for up to
                               15 s: "page:ID", "tick:NAME", "untick:NAME", "radio:NAME", "click:NAME",
                               "entry:NAME=TEXT", "pick:PATH", "focus:NAME" (the control has the focus),
                               "absent:NAME" (there is no such control), "present:NAME" (there is one), "title:TEXT" (the page title),
                               "expand:NAME" (open the Show details expander), "shot:LABEL" (a PNG of the page as
                               it is now), "next", "back", "close", "blocked" (the primary button must be
                               disabled), "wait:SECONDS". A step that fails ends the program with 3.
  DOSPLEX_SETUP_SHOTS          a directory; a PNG of every page is saved there while a script runs.
"""
import json
import os
import pwd
import shlex
import socket
import subprocess
import sys
import threading
import time

TITLE = 'DosPlex Setup'
APP_ID = 'org.dosplex.Setup'
INSTALLED_DOSPLEX = '/opt/dosplex/bin/dosplex'
DISCORD_URI = 'https://discord.gg/Z7xnSNsxwd'
DISCORD_SHORT = 'discord.gg/Z7xnSNsxwd'
GTK_MISSING = ('The visual installer needs GTK 4, which this system does not have. Install from a terminal '
               'instead: sudo ./dosplex install --release dosplex-VERSION.tar.gz')

START_FAILED = 'That did not work. The dialog was closed or the password was wrong.'
DOSPLEX_SESSION_PREFIX = '/run/dosplex-session-'
PROC_STATUS = '/proc/self/status'
# What the window says when nothing here can ever become root: case -> (title, body, steps)
LOCKED_TEXTS = {
    'dosplex-desktop': (
        'Turn DosPlex off first',
        'This is the desktop inside DosPlex. Nothing here can change the system, so DosPlex cannot be installed, '
        'updated or removed from here.',
        ('1. Go back to DosPlex and choose Turn off on the Session page of its menu.',
         '2. In SteamOS, press Steam, choose Power, then Switch to Desktop.',
         '3. Open this installer again.')),
    'no-new-privs': (
        'This desktop cannot change the system',
        'This program was started in a place where nothing can get administrator rights (a sandbox). Start it '
        'from the SteamOS desktop itself: press Steam, choose Power, then Switch to Desktop.',
        ()),
}
CONTINUING = 'Continuing from where you left off.'
RESUME_MAX_AGE = 3600
PLAYERS_CONF = '/etc/dosplex/players.conf'
BOOT_ID = '/proc/sys/kernel/random/boot_id'
INSTALLED_SETUP = '/opt/dosplex/current/bin/dosplex-setup'
# the same four patterns as packaging/setup/install-dosplex.desktop (tests/setup-launcher-test.py compares them)
TAR_PATTERNS = ('*/dosplex', '*/bundle/bin/dosplex-setup', '*/bundle/share/dosplex/setup/*',
                '*/bundle/share/dosplex/icons/*')
RESUME_OFFER = ('This is the desktop inside DosPlex. Nothing here can change the system, so the installer has to run '
                'in SteamOS\'s own Desktop mode, with DosPlex turned off. Turning DosPlex off closes both players\' '
                'games.')
RESUME_OFF_THEN = 'DosPlex is then turned off, SteamOS switches to Desktop mode and this installer opens again.'
RESUME_TURNING = "Both players' Steam close now. This window closes with them, and the installer opens again in Desktop mode."
RESUME_BY_HAND = 'This version of DosPlex cannot do that by itself yet. Do these two steps by hand:'
START_SOCKET = '/run/dosplex-start.sock'
DESKTOP_ANSWER_TIMEOUT = 5
DESKTOP_ANSWER_LIMIT = 64 * 1024
RESUME_STEPS = ('1. Save what you have open and close this window.',
                '2. Open the DosPlex menu and choose Turn off on the Session page.',
                '3. In SteamOS, press Steam, choose Power, then Switch to Desktop.')
HELPER_STOPPED = 'The setup helper stopped unexpectedly.'
CANNOT_INSTALL = 'DosPlex cannot be installed on this device as it is.'
NOT_INSTALLED = 'DosPlex is not installed.'


# --- Model: source, helper command, probes ---------------------------------------------------------------

def detect_source(script_path, installed_path=INSTALLED_DOSPLEX):
    """What the person is here for, when no flag names a source.

    {'kind': 'installed'}   DosPlex is installed: uninstall
    {'kind': 'choose'}      it is not: ask for the release file
    """
    if os.path.exists(installed_path):
        return {'kind': 'installed'}
    return {'kind': 'choose'}


def find_dosplex(script_path, installed_path=INSTALLED_DOSPLEX):
    """The dosplex program: BIN/dosplex, BIN/../../dosplex (extracted release), BIN/../../tools/dosplex (repository),
    else the installed one."""
    bin_dir = os.path.dirname(os.path.realpath(script_path))
    for candidate in (os.path.join(bin_dir, 'dosplex'), os.path.join(bin_dir, '..', '..', 'dosplex'),
                      os.path.join(bin_dir, '..', '..', 'tools', 'dosplex'), installed_path):
        candidate = os.path.normpath(candidate) if candidate != installed_path else candidate
        if os.path.isfile(candidate):
            return candidate
    return installed_path


def backend_argv(script_path, override=None, passwordless=False, installed_path=INSTALLED_DOSPLEX):
    """The command that starts the root helper."""
    if override:
        return shlex.split(override)
    dosplex = find_dosplex(script_path, installed_path)
    if passwordless:
        return ['sudo', '-n', dosplex, 'setup-backend']
    return ['pkexec', dosplex, 'setup-backend']


def current_user():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get('USER', 'user')


class System:
    """What the program asks the machine. A test replaces it."""

    status_file = PROC_STATUS
    players_conf = PLAYERS_CONF
    boot_id_file = BOOT_ID
    start_socket = START_SOCKET
    helper_closed = None                 # set by the view: whether the helper's input is closed (for the fake's log)
    desktop_timeout = DESKTOP_ANSWER_TIMEOUT
    return_user_file = 'Desktop/Return.desktop'          # under HOME
    return_skel_file = '/etc/skel/Desktop/Return.desktop'

    def return_entry(self):
        """SteamOS's own Return to Gaming Mode desktop entry: the person's copy, else the skeleton's, else None."""
        home = os.environ.get('HOME')
        for candidate in (os.path.join(home, self.return_user_file) if home else None, self.return_skel_file):
            if candidate and os.path.isfile(candidate):
                return candidate
        return None

    def launch_return(self, path):
        """Launch that entry the way a double-click does: (ok, message). Its Exec is SteamOS's, not ours."""
        try:
            import gi
            try:
                # Newer GLib has it here, and PyGObject then warns about the old name (seen on SteamOS 3.9.5).
                gi.require_version('GioUnix', '2.0')
                from gi.repository import GioUnix
                info_class = GioUnix.DesktopAppInfo
            except (ImportError, ValueError, AttributeError):
                from gi.repository import Gio
                info_class = Gio.DesktopAppInfo
            info = info_class.new_from_filename(path)
            if info is None:
                return False, 'The desktop entry could not be read.'
            if not info.launch([], None):
                return False, 'The desktop entry did not start.'
            return True, ''
        except Exception as error:      # gi missing or a GLib.Error: a no, never a crash
            return False, str(error)

    def locked_down(self):
        """'dosplex-desktop', 'no-new-privs' or None: whether this place can never become root."""
        if os.environ.get('XDG_RUNTIME_DIR', '').startswith(DOSPLEX_SESSION_PREFIX):
            return 'dosplex-desktop'
        try:
            with open(self.status_file, encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    if line.startswith('NoNewPrivs:'):
                        return 'no-new-privs' if line.split(':', 1)[1].strip() == '1' else None
        except OSError:
            return None
        return None

    def main_player(self):
        """The main player's account: `main = NAME` in the players file, else deck."""
        try:
            with open(self.players_conf, encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    key, sign, value = line.split('#', 1)[0].partition('=')
                    if sign and key.strip() == 'main' and value.strip():
                        return value.strip()
        except OSError:
            pass
        return 'deck'

    def boot_id(self):
        try:
            with open(self.boot_id_file, encoding='utf-8') as handle:
                return handle.read().strip()
        except OSError:
            return ''

    def now(self):
        return time.time()

    def home(self):
        """HOME, as it is. Never XDG_DATA_HOME: DosPlex's desktop redirects that."""
        home = os.environ.get('HOME') or pwd.getpwuid(os.getuid()).pw_dir
        if not os.path.isabs(home) or '\n' in home:
            raise OSError('The home folder is not usable: %r' % home)
        return home

    def read_resume(self):
        """The record as a dict, or None when there is none that can be read."""
        try:
            with open(resume_paths(self.home())['record'], encoding='utf-8') as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) else None

    def write_resume(self, request):
        """Write the record, the script and the autostart entry. OSError when that fails (nothing is left behind)."""
        home = self.home()
        files = build_resume(request, home, int(self.now()), self.boot_id())
        paths = resume_paths(home)
        written = []
        try:
            os.makedirs(paths['dir'], mode=0o700, exist_ok=True)
            os.makedirs(os.path.dirname(paths['entry']), exist_ok=True)
            for key, mode in (('script', 0o700), ('record', 0o600), ('entry', 0o644)):
                temp = paths[key] + '.new'
                written.append(temp)
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    handle.write(files[key])
                os.chmod(temp, mode)
                os.replace(temp, paths[key])
                written.append(paths[key])
        except OSError:
            for path in written:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            raise

    def remove_resume(self):
        try:
            paths = resume_paths(self.home())
        except OSError:
            return
        for key in ('entry', 'script', 'record'):
            try:
                os.unlink(paths[key])
            except OSError:
                pass

    def ask_desktop(self):
        """Ask the start service to turn DosPlex off and switch SteamOS to Desktop mode: (ok, message). The service
        answers at once with `accepted` (the work runs in the background); a DosPlex from before this request
        answers with a refusal, and a missing, refused or silent socket is a no, never an error."""
        return self.ask_service(b'desktop\n')

    def start_socket_exists(self):
        return os.path.exists(self.start_socket)

    def start_dosplex(self):
        """Ask the start service to start DosPlex (the way the entry in Steam's library does): (ok, message), with
        the same answers and the same no as ask_desktop; a no that is not the service's own words has an empty
        message."""
        return self.ask_service(b'start\n', quiet=True)

    def ask_service(self, request, quiet=False):
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(self.desktop_timeout)
            connection.connect(self.start_socket)
            connection.sendall(request)
            chunks, size = [], 0
            deadline = time.monotonic() + self.desktop_timeout
            while size < DESKTOP_ANSWER_LIMIT:
                connection.settimeout(max(0.05, deadline - time.monotonic()))
                chunk = connection.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
            raw = b''.join(chunks)
        except (OSError, ValueError) as error:       # includes timeouts
            return False, '' if quiet else str(error)
        finally:
            connection.close()
        try:
            value = json.loads(raw.decode())
        except (UnicodeDecodeError, ValueError):
            return False, '' if quiet else 'No answer that can be read.'
        if not isinstance(value, dict) or not isinstance(value.get('message'), str) or not isinstance(value.get('ok'), bool):
            return False, '' if quiet else 'No answer that can be read.'
        return value['ok'], value['message']

    def sudo_passwordless(self):
        try:
            return subprocess.run(['sudo', '-n', 'true'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=20).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def passwd_status(self, user):
        """'NP' (no password), 'P' (one is set), 'L' (locked) or '' when unknown."""
        try:
            out = subprocess.run(['passwd', '-S', user], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=20).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return ''
        return out[1] if len(out) > 1 and out[0] == user else ''

    def set_password(self, user, password):
        """Run passwd as the person with the password twice on standard input. (ok, detail)."""
        try:
            done = subprocess.run(['passwd'], input=password + '\n' + password + '\n', capture_output=True,
                                  text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as error:
            return False, str(error)
        if done.returncode == 0:
            return True, ''
        detail = (done.stderr.strip() or done.stdout.strip()).splitlines()
        return False, detail[-1] if detail else 'passwd exited with status %d' % done.returncode


class FakeSystem(System):
    """For tests: DOSPLEX_SETUP_FAKE_SYSTEM. Never runs sudo or passwd."""

    def __init__(self, spec=None):
        self.spec = spec or {}
        self.set_calls = 0
        self.files = {'record': self.spec.get('resume'), 'entry': None, 'script': None}
        self.desktop_asked = 0
        self.launched = []
        self.start_asked = 0
        self.helper_closed_at_ask = []
        self.asked_after_write = []      # per ask: were the resume files in place already

    def locked_down(self):
        return self.spec.get('locked')

    def return_entry(self):
        return '/fake/Return.desktop' if self.spec.get('return') else None

    def launch_return(self, path):
        self.launched.append(path)
        if self.spec.get('return_log'):
            with open(self.spec['return_log'], 'w', encoding='utf-8') as handle:
                json.dump({'launched': self.launched}, handle)
        if self.spec.get('return_fail'):
            return False, 'The desktop entry did not start.'
        return True, ''

    def main_player(self):
        return self.spec.get('main', 'deck')

    def boot_id(self):
        return self.spec.get('boot', 'boot-1')

    def now(self):
        return self.spec.get('now', time.time())

    def home(self):
        return FAKE_HOME

    def read_resume(self):
        return self.files['record']

    def write_resume(self, request):
        if self.spec.get('resume_fail'):
            raise OSError(self.spec['resume_fail'])
        files = build_resume(request, self.home(), int(self.now()), self.boot_id())
        self.files = {'record': json.loads(files['record']), 'entry': files['entry'], 'script': files['script']}
        self.dump()

    def remove_resume(self):
        self.files = {'record': None, 'entry': None, 'script': None}
        self.dump()

    def dump(self):
        if self.spec.get('resume_dump'):
            with open(self.spec['resume_dump'], 'w', encoding='utf-8') as handle:
                json.dump(self.files, handle)

    def ask_desktop(self):
        self.desktop_asked += 1
        self.asked_after_write.append(all(self.files[key] is not None for key in ('record', 'entry', 'script')))
        if self.spec.get('desktop_log'):
            with open(self.spec['desktop_log'], 'w', encoding='utf-8') as handle:
                json.dump({'asked': self.desktop_asked, 'after_write': self.asked_after_write}, handle)
        answer = self.spec.get('desktop', 'absent')
        if answer == 'ok':
            return True, 'The stop was started in the background.'
        if answer == 'refused':
            return False, 'This service only starts DosPlex.'
        return False, 'No such file or directory'

    def start_socket_exists(self):
        return self.spec.get('start', 'absent') != 'absent'

    def start_dosplex(self):
        self.start_asked += 1
        closed = self.helper_closed() if self.helper_closed else None
        self.helper_closed_at_ask.append(closed)
        if self.spec.get('start_log'):
            with open(self.spec['start_log'], 'w', encoding='utf-8') as handle:
                json.dump({'asked': self.start_asked, 'helper_closed': self.helper_closed_at_ask}, handle)
        if self.spec.get('start', 'absent') == 'ok':
            return True, 'DosPlex is starting.'
        return False, 'This service cannot start DosPlex now.' if self.spec.get('start') == 'refused' else ''

    def sudo_passwordless(self):
        return bool(self.spec.get('sudo', True))

    def passwd_status(self, user):
        return self.spec.get('passwd', 'P')

    def set_password(self, user, password):
        self.set_calls += 1
        result = self.spec.get('set_password', 'ok')
        return (True, '') if result == 'ok' else (False, result)


FAKE_HOME = '/fake-home'


def resume_paths(home):
    folder = os.path.join(home, '.local/share/dosplex-setup')
    return {'dir': folder, 'record': os.path.join(folder, 'resume.json'), 'script': os.path.join(folder, 'resume.sh'),
            'entry': os.path.join(home, '.config/autostart/org.dosplex.SetupResume.desktop')}


def exec_quote(path):
    """A path as the one argument of a desktop entry's Exec: in double quotes unless it is plainly safe."""
    if path and all(c.isalnum() or c in '/._-+:@,=' for c in path):
        return path
    inner = ''.join('\\' + c if c in '"`$\\' else c for c in path.replace('%', '%%'))
    return '"' + inner.replace('\\', '\\\\') + '"'


def resume_script(request, paths):
    """The shell script that the autostart entry runs: what the launcher does, with the archive fixed."""
    q = shlex.quote
    lines = ['#!/bin/sh',
             '# Written by dosplex-setup. It runs once, when you next are in Desktop mode, and removes itself.',
             'entry=%s' % q(paths['entry']), 'record=%s' % q(paths['record']), 'here=%s' % q(paths['script']),
             'gone() { rm -f -- "$entry" "$record" "$here"; exit 0; }']
    if request['mode'] == 'uninstall':
        lines += ['p=%s' % q(INSTALLED_SETUP), '[ -f "$p" ] || gone',
                  'exec /usr/bin/python3 "$p" --uninstall --resumed']
        return '\n'.join(lines) + '\n'
    lines += ['a=%s' % q(request['release'])]
    if request['signature']:
        lines += ['s=%s' % q(request['signature'])]
    lines += ['[ -f "$a" ] || gone',
              'b=$(basename -- "$a" .tar.gz)',
              't=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/dosplex-setup.XXXXXX") || gone',
              'tar -xzf "$a" -C "$t" --wildcards --no-wildcards-match-slash %s 2>/dev/null'
              % ' '.join(q(x) for x in TAR_PATTERNS),
              'if [ ! -f "$t/$b/bundle/bin/dosplex-setup" ]; then rm -rf -- "$t"; gone; fi',
              'python3 "$t/$b/bundle/bin/dosplex-setup" --release "$a"%s --resumed'
              % (' --signature "$s"' if request['signature'] else ''),
              'r=$?', 'rm -rf -- "$t"', 'exit $r']
    return '\n'.join(lines) + '\n'


def build_resume(request, home, now, boot):
    """The text of the three files for a request {'mode', 'release', 'signature'}: {'record', 'script', 'entry'}."""
    paths = resume_paths(home)
    record = {'version': 1, 'mode': request['mode'], 'release': request['release'],
              'signature': request['signature'], 'created': now, 'boot': boot}
    entry = '\n'.join(['[Desktop Entry]', 'Type=Application', 'Name=DosPlex Setup (continue)',
                        'Comment=Opens the DosPlex installer again, once', 'Exec=' + exec_quote(paths['script']),
                        'Terminal=false', ''])
    return {'record': json.dumps(record, indent=2) + '\n', 'script': resume_script(request, paths), 'entry': entry}


def resume_fresh(record, system):
    """Whether a record is from this boot and not older than an hour."""
    if not isinstance(record, dict) or record.get('version') != 1 or not record.get('boot'):
        return False
    created = record.get('created')
    if isinstance(created, bool) or not isinstance(created, (int, float)):
        return False
    age = system.now() - created
    return -60 <= age <= RESUME_MAX_AGE and record['boot'] == system.boot_id()


def resume_gate(system, resumed):
    """Before any window. True: start normally. False: end quietly (exit 0).

    --resumed: the one-time files go first, whatever follows. A plain start: a record that is stale, or one that
    a normal desktop outlived (the person got there first), is removed; one inside DosPlex's desktop stays."""
    record = system.read_resume()
    fresh = resume_fresh(record, system)
    locked = system.locked_down()
    if resumed:
        system.remove_resume()
        return fresh and not locked
    if not (fresh and locked == 'dosplex-desktop'):
        system.remove_resume()
    return True


def password_needed(system, user):
    """The password page appears only when root is not available without one and the account has none."""
    return not system.sudo_passwordless() and system.passwd_status(user) == 'NP'


def check_new_password(first, second):
    """None when the two are the same and not empty, else the text to show."""
    if first != second or not first:
        return 'The two passwords are not the same.'
    return None


# --- Model: the helper client -----------------------------------------------------------------------------

class Backend:
    """Starts the helper, reads its answers on a thread and reports them to on_event(kind, data).

    kinds: 'hello' (dict), 'progress' (dict), 'final' (dict), 'garbage' (str), 'exit' (dict with 'code',
    'got_hello', 'closing', 'stderr'). on_event runs on the reader thread: a view hands over to its main loop.
    """

    def __init__(self, argv, on_event):
        self.argv = argv
        self.on_event = on_event
        self.proc = None
        self.got_hello = False
        self.closing = False
        self._stderr = []
        self._lock = threading.Lock()

    def start(self):
        try:
            self.proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace',
                                         bufsize=1)
        except OSError as error:
            self.on_event('exit', {'code': 127, 'got_hello': False, 'closing': False, 'stderr': str(error)})
            return
        self._err_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._err_thread.start()
        threading.Thread(target=self._read, daemon=True).start()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def send(self, request):
        if self.proc is None:
            return
        try:
            self.proc.stdin.write(json.dumps(request) + '\n')
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass            # the exit event follows

    def close(self):
        """End of input: the helper finishes what it is doing and ends."""
        self.closing = True
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except (OSError, ValueError):
                pass

    def stop(self):
        self.closing = True
        if self.alive():
            self.proc.terminate()

    def stderr_text(self):
        with self._lock:
            return ''.join(self._stderr[-12:]).strip()

    def _read_stderr(self):
        for line in self.proc.stderr:
            with self._lock:
                self._stderr.append(line)
                del self._stderr[:-50]

    def _read(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                obj = None
            if not isinstance(obj, dict):
                self.on_event('garbage', line)
            elif 'hello' in obj:
                self.got_hello = True
                self.on_event('hello', obj['hello'])
            elif 'progress' in obj and isinstance(obj['progress'], dict):
                self.on_event('progress', obj['progress'])
            elif 'ok' in obj:
                self.on_event('final', obj)
            else:
                self.on_event('garbage', line)
        code = self.proc.wait()
        self._err_thread.join(2)
        stderr = self.stderr_text()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        self.on_event('exit', {'code': code, 'got_hello': self.got_hello, 'closing': self.closing,
                               'stderr': stderr})


# --- Model: the wizard ------------------------------------------------------------------------------------

def join_names(names):
    names = list(names)
    if len(names) <= 1:
        return ''.join(names)
    return ', '.join(names[:-1]) + ' and ' + names[-1]


def disk_name(disk):
    if isinstance(disk, dict):
        return str(disk.get('name') or disk.get('label') or disk.get('path') or disk.get('id') or 'a disk')
    return str(disk)


class Wizard:
    """The pages of a flow, what Next may do and the requests. No display needed.

    mode        'install' or 'uninstall'
    source      {'release': P, 'signature': S|None} or {'bundle': D, 'manifest': M}, None to ask for it
                (install) or nothing (uninstall)
    check_state idle, waiting, ready, start_failed, describe_error, died
    op_state    none, running, done, failed
    """

    def __init__(self, mode='install', source=None, need_password=False, installed_hint=True, user='user', locked=None):
        self.mode = mode
        self.locked = locked
        self.resume_state = None     # offer, other, ready, failed: set by offer_resume() in DosPlex's own desktop
        self.resume_error = ''
        self.resume_manual = False   # the 'ready' page says first that DosPlex could not do the turning off itself
        self.resumed = False         # started by the one-time autostart entry
        self.start_available = None  # a callable: whether the start service's socket is there (set by main)
        self.source = source
        self.needs_choose = mode == 'install' and source is None
        self.need_password = need_password
        self.installed_hint = installed_hint
        self.user = user
        self.switched = False
        self.describe = None
        self.current = self.pages()[0]
        self.check_state = 'locked' if locked else 'idle'
        self.pending = None
        self.hello_seen = False
        self.op_state = 'none'
        self.progress = None
        self.error = ''
        self.detail = ''
        self.notes = []
        self.garbage = []
        self.password_done = False
        # the person's choices
        self.accepted = False
        self.allow_untested = False
        self.library = True
        self.autostart = False
        self.account_choice = 'keep'
        self.each = set()
        self.delete_ok = False

    # ----- pages
    def pages(self):
        d = self.describe
        u = (d or {}).get('uninstall')
        if self.locked:
            return ['checking']
        if self.mode == 'install':
            pages = (['choose'] if self.needs_choose else []) + ['welcome', 'expect']
            if self.need_password:
                pages.append('password')
            pages.append('checking')
            if d is None or d.get('can_install'):
                pages += ['options', 'summary', 'progress', 'done']
            return pages
        pages = [] if self.switched else ['start']
        if self.need_password and not self.switched:
            pages.append('password')
        if not self.switched:
            pages.append('checking')
        if d is not None and self.nothing_to_uninstall():
            return pages
        if d is None:
            return pages + ['summary', 'progress', 'done']
        if u and u.get('library'):
            pages.append('games')
            if self.absent_disks():
                return pages
        if u and u.get('accounts'):
            pages.append('accounts')
        return pages + ['summary', 'progress', 'done']

    def resume_request(self):
        """What a one-time restart in Desktop mode needs, or None: a development bundle, no archive yet or a
        path with a newline cannot be restarted that way."""
        if self.mode == 'uninstall':
            request = {'mode': 'uninstall', 'release': None, 'signature': None}
        elif self.source and self.source.get('release'):
            request = {'mode': 'install', 'release': self.source['release'],
                       'signature': self.source.get('signature')}
        else:
            return None
        if any('\n' in (request[k] or '') for k in ('release', 'signature')):
            return None
        return request

    def offer_resume(self, is_main):
        """Inside DosPlex's own desktop: who gets the button that arranges the restart."""
        if self.locked != 'dosplex-desktop':
            return
        if not is_main:
            self.resume_state = 'other'
        elif self.resume_request() is not None:
            self.resume_state = 'offer'

    def locked_text(self):
        """(title, [(text, css)]) of the page of a place that cannot install."""
        state = self.resume_state
        if state == 'other':
            return ('The main player has to do this',
                    [("DosPlex can only be installed, updated or removed from the main player's account, in "
                      "SteamOS's own Desktop mode with DosPlex turned off.", 'problem')])
        if state == 'offer':
            return ('Turn DosPlex off first', [(RESUME_OFFER, None),
                                               ('This installer can open again by itself once you are there.', None),
                                               (RESUME_OFF_THEN, None)])
        if state == 'turning':
            return ('Turning DosPlex off', [(RESUME_TURNING, None)])
        if state == 'ready':
            return ('Ready', [('The installer opens by itself the next time you are in Desktop mode, for the next '
                               'hour.', None)] + ([(RESUME_BY_HAND, 'muted')] if self.resume_manual else []) +
                    [(x, None) for x in RESUME_STEPS])
        title, body, steps = LOCKED_TEXTS[self.locked]
        if state == 'failed':
            return (title, [('That could not be set up.', 'problem')] +
                    ([(self.resume_error, 'muted')] if self.resume_error else []) + [(x, None) for x in steps])
        return title, [(body, 'problem')] + [(x, None) for x in steps]

    def step(self):
        """(number, count) for 'Step 2 of 7'."""
        pages = self.pages()
        if self.current in pages:
            return pages.index(self.current) + 1, len(pages)
        return 1, len(pages)

    def title(self, page=None):
        page = page or self.current
        install = self.mode == 'install'
        if page == 'checking' and self.locked:
            return self.locked_text()[0]
        if page == 'progress' and self.op_state == 'failed':
            return 'The install did not finish' if install else 'The uninstall did not finish'
        return {
            'choose': 'Choose the release file',
            'welcome': 'Welcome to DosPlex',
            'expect': 'What to expect',
            'password': 'Set a password for this device',
            'checking': 'Checking this device',
            'options': 'Options',
            'summary': 'Ready to install' if install else 'Ready to uninstall',
            'progress': 'Installing DosPlex' if install else 'Removing DosPlex',
            'done': 'DosPlex is installed' if install else 'DosPlex is removed',
            'start': TITLE,
            'games': 'Your games go back first',
            'accounts': 'The accounts',
        }[page]

    # ----- uninstall facts
    def uninstall_info(self):
        return (self.describe or {}).get('uninstall')

    def nothing_to_uninstall(self):
        d = self.describe
        if d is None:
            return False
        u = d.get('uninstall')
        return u is None or (d.get('installed') is None and not u.get('accounts'))

    def absent_disks(self):
        u = self.uninstall_info() or {}
        return [disk_name(x) for x in ((u.get('library') or {}).get('absent_disks') or [])]

    def accounts(self):
        return list((self.uninstall_info() or {}).get('accounts') or [])

    def game_lines(self):
        games = ((self.uninstall_info() or {}).get('library') or {}).get('games') or {}
        lines = []
        for user, count in games.items():
            if count:
                lines.append('%d game%s back to %s' % (count, ' goes' if count == 1 else 's go', user))
        return lines

    def games_total(self):
        games = ((self.uninstall_info() or {}).get('library') or {}).get('games') or {}
        return sum(int(n) for n in games.values())

    def account_options(self):
        """[(key, label)] for the choice on the accounts page."""
        accounts = self.accounts()
        one = len(accounts) == 1
        options = [('keep', 'Keep it' if one else 'Keep them all')]
        base = [a for a in accounts if not a.get('extra')]
        extras = [a for a in accounts if a.get('extra')]
        if base and extras:
            options.append(('extras', 'Remove %s, keep %s' % (join_names(a['label'] for a in extras),
                                                              base[0]['label'])))
        options.append(('all', 'Remove it' if one else 'Remove them all'))
        if len(accounts) >= 2:
            options.append(('each', 'Choose for each account'))
        return options

    def accounts_text(self):
        accounts = self.accounts()
        if len(accounts) == 1:
            return ('DosPlex made the %s account on this device. It has its own Steam library and saves in its '
                    'home folder.' % accounts[0]['label'])
        return ('DosPlex made these accounts on this device. Each has its own Steam library and saves in its '
                'home folder.')

    def removal_users(self):
        accounts = self.accounts()
        choice = self.account_choice
        if choice == 'extras':
            return [a['user'] for a in accounts if a.get('extra')]
        if choice == 'all':
            return [a['user'] for a in accounts]
        if choice == 'each':
            return [a['user'] for a in accounts if a['user'] in self.each]
        return []

    def removal_warnings(self):
        by_user = {a['user']: a for a in self.accounts()}
        return ['This permanently deletes the home folder of %s, with its Steam library and saves: %s'
                % (by_user[u]['label'], by_user[u]['home']) for u in self.removal_users()]

    def set_account_choice(self, choice):
        if choice != self.account_choice:
            self.account_choice = choice
            self.delete_ok = False

    def set_each(self, user, on):
        before = set(self.each)
        if on:
            self.each.add(user)
        else:
            self.each.discard(user)
        if before != self.each:
            self.delete_ok = False

    # ----- install facts
    def option_available(self, name):
        return bool((((self.describe or {}).get('options') or {}).get(name) or {}).get('available'))

    def checking_text(self):
        d = self.describe or {}
        installed = d.get('installed')
        source = d.get('source') or {}
        if self.mode != 'install' or not installed:
            return ''
        if d.get('action') == 'reinstall':
            return ('DosPlex %s is installed already. This installs it again. Your settings and accounts stay.'
                    % installed.get('version', ''))
        if d.get('action') == 'update':
            return ('DosPlex %s is installed. This installs %s over it. Your settings and accounts stay.'
                    % (installed.get('version', ''), source.get('version', '')))
        return ''

    def visible_checks(self):
        """The checks to show: the root check is the helper's own business."""
        return [c for c in ((self.describe or {}).get('checks') or []) if c.get('id') != 'root']

    def check_groups(self):
        """(shown in full, collapsed): warnings and problems in full, the ok checks together."""
        checks = self.visible_checks()
        return [c for c in checks if c.get('level') != 'ok'], [c for c in checks if c.get('level') == 'ok']

    def checks_summary(self):
        """The line over the collapsed ok checks, or ''."""
        shown, ok = self.check_groups()
        if not ok:
            return ''
        text = '%d check%s passed' % (len(ok), '' if len(ok) == 1 else 's')
        return text if shown else 'This device is ready. ' + text + '.'

    def done_notes(self):
        """The notes for the Done page: those that say how to start DosPlex repeat the page."""
        skip = ('You can start DosPlex:', "DosPlex is in Steam's library")
        return [n for n in self.notes if not n.startswith(skip)]

    def can_switch_to_uninstall(self):
        d = self.describe or {}
        return self.mode == 'install' and bool(d.get('installed')) and d.get('uninstall') is not None

    def summary_lines(self):
        d = self.describe or {}
        if self.mode == 'install':
            lines = []
            if self.option_available('library'):
                lines.append('Shared game library: ' + ('on' if self.library else 'off'))
            else:
                lines.append('Shared game library: ' + ('stays on' if self.library else 'stays off'))
            lines.append('Start with the device: ' + ('yes' if self.autostart else 'no'))
            if d.get('action') == 'install':
                lines.append('Player two gets their own account, Guest.')
            return lines
        lines = []
        installed = d.get('installed')
        if installed:
            lines.append('DosPlex %s is removed.' % installed.get('version', ''))
        total = self.games_total()
        if (self.uninstall_info() or {}).get('library') and total:
            lines.append('%d game%s back to %s.' % (total, ' goes' if total == 1 else 's go',
                                                    'its account' if total == 1 else 'their accounts'))
        accounts = self.accounts()
        removed = set(self.removal_users())
        kept = [a['label'] for a in accounts if a['user'] not in removed]
        gone = [a['label'] for a in accounts if a['user'] in removed]
        if accounts and kept:
            lines.append('Kept: ' + ', '.join(kept))
        if gone:
            lines.append('Removed, with their files: ' + ', '.join(gone))
        return lines

    def summary_intro(self):
        d = self.describe or {}
        if self.mode != 'install':
            return ''
        device = (d.get('device') or {}).get('name') or 'device'
        return 'DosPlex %s will be installed on this %s.' % ((d.get('source') or {}).get('version', ''), device)

    # ----- navigation
    def can_next(self, page=None):
        page = page or self.current
        if page == 'choose':
            return self.source is not None
        if page == 'expect':
            return self.accepted
        if page == 'password':
            return self.password_done
        if page == 'checking':
            if self.check_state != 'ready':
                return False
            if self.mode == 'install':
                d = self.describe
                return bool(d.get('can_install')) and (d.get('untested') is None or self.allow_untested)
            return not self.nothing_to_uninstall()
        if page == 'games':
            return not self.absent_disks()
        if page == 'accounts':
            return self.delete_ok or not self.removal_users()
        return page in ('welcome', 'start', 'options', 'summary')

    def footer(self, page=None):
        """{'back': (label, action) or None, 'next': (label, enabled, action) or None}."""
        page = page or self.current
        back = ('Back', 'back')
        nxt = ('Next', self.can_next(page), 'next')
        if page in ('choose', 'welcome'):
            return {'back': None, 'next': nxt}
        if page == 'start':
            return {'back': ('Close', 'close'), 'next': ('Uninstall DosPlex…', True, 'next')}
        if page == 'password':
            return {'back': back, 'next': ('Set password and continue', True, 'password')}
        if page == 'checking':
            if self.check_state == 'locked' and self.resume_state == 'offer':
                return {'back': ('Close', 'close'), 'next': ('Turn DosPlex off and continue', True, 'resume')}
            if self.check_state == 'locked':
                return {'back': None, 'next': ('Close', True, 'close')}
            if self.check_state in ('start_failed', 'describe_error', 'died'):
                return {'back': back, 'next': ('Try again', True, 'retry')}
            if self.check_state != 'ready':
                return {'back': back, 'next': None}
            if (self.mode == 'install' and not self.describe.get('can_install')) or \
                    (self.mode == 'uninstall' and self.nothing_to_uninstall()):
                return {'back': back if self.mode == 'install' else None, 'next': ('Close', True, 'close')}
            return {'back': back, 'next': nxt}
        if page == 'games' and self.absent_disks():
            return {'back': back, 'next': ('Close', True, 'close')}
        if page == 'summary':
            return {'back': back, 'next': ('Install' if self.mode == 'install' else 'Uninstall', True, 'next')}
        if page == 'progress':
            if self.op_state == 'failed':
                return {'back': None, 'next': ('Close', True, 'close')}
            return {'back': None, 'next': None}
        if page == 'done':
            back = None
            if self.start_offered():
                back = ('Start DosPlex', 'start')
            return {'back': back, 'next': ('Close', True, 'close')}
        return {'back': back, 'next': nxt}

    def start_offered(self):
        """Whether the last page of an install offers Start DosPlex: the start service's socket is there now, and
        this is a place that installs (inside DosPlex's own desktop DosPlex is already running)."""
        return bool(self.mode == 'install' and not self.locked and self.start_available and self.start_available())

    def go_next(self):
        """Move on. Leaving the summary returns the request to send; every other move returns None."""
        if not self.can_next():
            return None
        pages = self.pages()
        page = self.current
        if page == 'summary':
            request = self.request()
            self.pending = request['op']
            self.op_state = 'running'
            self.progress = None
            self.current = 'progress'
            return request
        self.current = pages[pages.index(page) + 1]
        return None

    def go_back(self):
        pages = self.pages()
        page = self.current
        if page in ('progress', 'done') or page not in pages:
            return
        if self.switched and page == pages[0]:
            self.mode = 'install'
            self.switched = False
            self.current = 'checking'
            return
        index = pages.index(page)
        if index == 0:
            return
        target = pages[index - 1]
        if target == 'password' and self.password_done:
            target = pages[index - 2]
        self.current = target

    def switch_to_uninstall(self):
        """'Uninstall DosPlex instead' on the install checking page. The describe answer stays."""
        if not self.can_switch_to_uninstall():
            return False
        self.mode = 'uninstall'
        self.switched = True
        self.account_choice = 'keep'
        self.each = set()
        self.delete_ok = False
        pages = self.pages()
        self.current = pages[0]
        return True

    # ----- source and requests
    def set_release(self, path, signature=None):
        self.source = {'release': path, 'signature': signature}

    def describe_request(self):
        source = self.source if self.mode == 'install' else None
        self.pending = 'describe'
        if source is None:
            return {'op': 'describe', 'source': None}
        if 'release' in source:
            return {'op': 'describe', 'source': {'release': source['release'], 'signature': source.get('signature')}}
        return {'op': 'describe', 'source': {'bundle': source['bundle'], 'manifest': source['manifest']}}

    def request(self):
        if self.mode == 'install':
            return {'op': 'install', 'options': {'library': bool(self.library), 'autostart': bool(self.autostart),
                                                 'allow_untested': bool(self.allow_untested)}}
        library = self.uninstall_info() and self.uninstall_info().get('library')
        return {'op': 'uninstall', 'options': {'give_games_back': library is not None and bool(library),
                                               'remove_accounts': self.removal_users()}}

    def begin_checking(self):
        self.check_state = 'waiting'
        self.error = ''
        self.detail = ''

    def apply_describe(self, d):
        self.describe = d
        options = d.get('options') or {}
        self.library = bool((options.get('library') or {}).get('value', True))
        self.autostart = bool((options.get('autostart') or {}).get('value', False))
        self.allow_untested = False

    # ----- what the helper says
    def handle_event(self, kind, data):
        if kind == 'hello':
            self.hello_seen = True
        elif kind == 'garbage':
            self.garbage.append(data)
        elif kind == 'progress':
            self.progress = {'done': data.get('done', 0), 'of': data.get('of', 0), 'text': data.get('text', '')}
        elif kind == 'final':
            self._final(data)
        elif kind == 'exit':
            self._exit(data)

    def _final(self, data):
        pending, self.pending = self.pending, None
        if pending == 'describe':
            if data.get('ok') and isinstance(data.get('describe'), dict):
                self.apply_describe(data['describe'])
                self.check_state = 'ready'
            else:
                self.check_state = 'describe_error'
                self.error = data.get('error') or 'The check did not work.'
        elif pending in ('install', 'uninstall'):
            self.notes = list(data.get('notes') or (data.get('result') or {}).get('notes') or [])
            if data.get('ok'):
                self.op_state = 'done'
                self.current = 'done'
            else:
                self.op_state = 'failed'
                self.error = data.get('error') or 'No reason was given.'
        # a final line nobody asked for is ignored

    def _exit(self, data):
        if data.get('closing'):
            return
        stderr = data.get('stderr') or ''
        if not data.get('got_hello'):
            self.check_state = 'start_failed'
            # pkexec ends with 126 or 127 when the dialog is closed or the password is wrong, and writes "This
            # incident has been reported". START_FAILED says what happened; anything else is worth showing.
            self.detail = '' if data.get('code') in (126, 127) else stderr
            self.pending = None
            return
        if self.pending == 'describe':
            self.check_state = 'died'
            self.error = HELPER_STOPPED
            self.detail = stderr
        elif self.pending in ('install', 'uninstall'):
            self.op_state = 'failed'
            self.error = HELPER_STOPPED
            self.detail = stderr
        self.pending = None

    def op_running(self):
        return self.op_state == 'running'

    def exit_status(self):
        return 1 if self.op_state == 'failed' else 0


def make_wizard(args_release=None, args_signature=None, args_bundle=None, args_manifest=None, uninstall=False,
                script_path=None, installed_path=INSTALLED_DOSPLEX, need_password=False, user='user', locked=None):
    """The wizard that the command line asks for."""
    present = os.path.exists(installed_path)
    if uninstall:
        return Wizard('uninstall', None, need_password, present, user, locked)
    if args_release:
        return Wizard('install', {'release': os.path.abspath(args_release),
                                  'signature': os.path.abspath(args_signature) if args_signature else None},
                      need_password, present, user, locked)
    if args_bundle:
        return Wizard('install', {'bundle': os.path.abspath(args_bundle), 'manifest': args_manifest},
                      need_password, present, user, locked)
    found = detect_source(script_path or __file__, installed_path)
    if found['kind'] == 'installed':
        return Wizard('uninstall', None, need_password, present, user, locked)
    return Wizard('install', None, need_password, present, user, locked)


# --- Command line and start --------------------------------------------------------------------------------

def parse_args(argv):
    import argparse
    parser = argparse.ArgumentParser(prog='dosplex-setup', description='The visual installer of DosPlex.')
    parser.add_argument('--release', metavar='ARCHIVE', help='a signed dosplex-VERSION.tar.gz to install')
    parser.add_argument('--signature', metavar='FILE', help='its .minisig file, when it is not beside the archive')
    parser.add_argument('--bundle', metavar='DIR', help='a bundle folder to install')
    parser.add_argument('--manifest', metavar='SHA256', help='the manifest digest that approves the bundle')
    parser.add_argument('--uninstall', action='store_true', help='uninstall DosPlex')
    parser.add_argument('--resumed', action='store_true', help='started by the one-time autostart entry')
    parser.add_argument('--return-to-gaming', action='store_true', help='launch SteamOS\'s Return to Gaming Mode and end')
    parser.add_argument('--backend', metavar='COMMAND', help='start this command instead of the root helper (tests)')
    args = parser.parse_args(argv)
    if args.signature and not args.release:
        parser.error('--signature needs --release')
    if bool(args.bundle) != bool(args.manifest):
        parser.error('--bundle and --manifest go together')
    if args.release and args.bundle:
        parser.error('name either --release or --bundle')
    return args


def tell_gtk_missing(text=GTK_MISSING):
    for command in (['kdialog', '--sorry', text], ['zenity', '--error', '--text', text]):
        try:
            if subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0:
                return
        except OSError:
            continue
    print(text)


START_FAILED_HERE = ('DosPlex could not be started from here. Start it from Steam\'s library or from the DosPlex '
                     'icon on the desktop.')
RETURN_FAILED = 'Could not return to Gaming Mode. Use the Steam menu: Power, Switch to Gaming Mode.'


def return_to_gaming(system):
    """`--return-to-gaming`: no window, no GTK, no helper. 0 when SteamOS's entry was launched, else 1 and a dialog."""
    path = system.return_entry()
    if path:
        ok, _message = system.launch_return(path)
        if ok:
            return 0
    tell_gtk_missing(RETURN_FAILED)
    return 1


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.return_to_gaming:
        fake = os.environ.get('DOSPLEX_SETUP_FAKE_SYSTEM')
        return return_to_gaming(FakeSystem(json.loads(fake) if fake else {}) if args.backend else System())
    script = os.path.realpath(__file__)
    installed_path = os.environ.get('DOSPLEX_SETUP_INSTALLED', INSTALLED_DOSPLEX) if args.backend else INSTALLED_DOSPLEX
    installed_path_real = installed_path
    if args.backend:
        # a test run: no probe may touch this machine
        fake = os.environ.get('DOSPLEX_SETUP_FAKE_SYSTEM')
        system = FakeSystem(json.loads(fake) if fake else {})
    else:
        system = System()
    user = current_user()
    if not resume_gate(system, args.resumed):
        return 0
    try:
        import gi
        gi.require_version('Gtk', '4.0')
        gi.require_version('Gdk', '4.0')
        from gi.repository import Gtk
        if not Gtk.init_check():
            raise ImportError('no display')
    except (ImportError, ValueError):
        if args.resumed:
            return 0            # an autostart never shows a dialog
        tell_gtk_missing()
        return 1
    # first of all: a place that can never become root gets no helper, no probe and no password page
    locked = system.locked_down()
    need_password = False if locked else password_needed(system, user)
    wizard = make_wizard(args.release, args.signature, args.bundle, args.manifest, args.uninstall, script,
                         installed_path, need_password, user, locked)
    wizard.resumed = args.resumed
    wizard.start_available = system.start_socket_exists
    wizard.offer_resume(user == system.main_player() if locked == 'dosplex-desktop' else False)
    if locked:
        passwordless = False
    else:
        passwordless = (not need_password) and system.sudo_passwordless() if not args.backend else True
    argv_backend = backend_argv(script, args.backend, passwordless, installed_path_real)
    view = SetupView(wizard, argv_backend, system)
    return view.run()


# --- The GTK 4 view ---------------------------------------------------------------------------------------

STRIPE = ('#e2362a', '#ef7d1c', '#f6c21b', '#3fae55', '#2b6cd4', '#7a3ddb')

CSS = '''
window.dpsetup, window.dpsetup .page { background-color: #1d1711; color: #f4e9d0; font-size: 16px; }
window.dpsetup label { color: #f4e9d0; }
window.dpsetup label.muted { color: #bfae8f; font-size: 14px; }
window.dpsetup label.title { font-size: 26px; font-weight: bold; }
window.dpsetup label.lead { font-size: 21px; font-weight: bold; }
window.dpsetup label.heading { font-weight: bold; }
window.dpsetup label.problem { color: #ff7a6e; }
window.dpsetup label.warning { color: #f6c21b; }
window.dpsetup label.good { color: #6fd184; }
window.dpsetup .header { background-color: #2a2118; padding: 12px 28px; }
window.dpsetup .footer { background-color: #2a2118; padding: 12px 28px; border-top: 1px solid #3a2e22; }
window.dpsetup .stripe-0 { background-color: #e2362a; } window.dpsetup .stripe-1 { background-color: #ef7d1c; }
window.dpsetup .stripe-2 { background-color: #f6c21b; } window.dpsetup .stripe-3 { background-color: #3fae55; }
window.dpsetup .stripe-4 { background-color: #2b6cd4; } window.dpsetup .stripe-5 { background-color: #7a3ddb; }
window.dpsetup .panel { background-color: #2a2118; border: 1px solid #3a2e22; border-radius: 8px; padding: 16px; }
window.dpsetup .warning-box { background-color: #2a2118; border: 2px solid #f6c21b; border-radius: 8px; padding: 16px; }
window.dpsetup .danger-box { background-color: #2a2118; border: 2px solid #e2362a; border-radius: 8px; padding: 16px; }
window.dpsetup scrolledwindow, window.dpsetup viewport { background-color: #1d1711; }
window.dpsetup button { min-height: 44px; min-width: 44px; padding: 0 20px; background-image: none;
  background-color: #3a2e22; color: #f4e9d0; border: 1px solid #54432f; border-radius: 8px; box-shadow: none;
  text-shadow: none; }
window.dpsetup button:hover { background-color: #4a3b2b; }
window.dpsetup button:focus-visible, window.dpsetup button:focus { outline: 2px solid #f6c21b; outline-offset: 2px; }
window.dpsetup button.primary { background-color: #f6c21b; color: #1d1711; border-color: #f6c21b; font-weight: bold; }
window.dpsetup button.primary label { color: #1d1711; }
window.dpsetup button.primary:hover { background-color: #ffd34a; }
window.dpsetup button.primary:focus-visible, window.dpsetup button.primary:focus { outline: 2px solid #f4e9d0; }
window.dpsetup button.destructive { background-color: #e2362a; color: #ffffff; border-color: #e2362a;
  font-weight: bold; }
window.dpsetup button.destructive label { color: #ffffff; }
window.dpsetup button.destructive:focus-visible, window.dpsetup button.destructive:focus { outline: 2px solid #f4e9d0; }
window.dpsetup button.linkish { background: none; border: none; color: #f6c21b; min-height: 44px; padding: 0 4px; }
window.dpsetup button.linkish label { color: #f6c21b; text-decoration: underline; }
window.dpsetup button:disabled, window.dpsetup button.primary:disabled, window.dpsetup button.destructive:disabled {
  background-color: #3a2f22; border-color: #3a2f22; color: #8a7a60; opacity: 1; }
window.dpsetup button:disabled label, window.dpsetup button.primary:disabled label,
window.dpsetup button.destructive:disabled label { color: #8a7a60; }
window.dpsetup checkbutton { min-height: 44px; border-spacing: 10px; border-radius: 8px; }
window.dpsetup checkbutton:focus-visible, window.dpsetup checkbutton:focus { outline: 2px solid #f6c21b;
  outline-offset: 2px; }
window.dpsetup checkbutton > check, window.dpsetup checkbutton > radio { background-image: none;
  background-color: #1d1711; border: 2px solid #bfae8f; min-width: 22px; min-height: 22px; color: #1d1711;
  box-shadow: none; -gtk-icon-shadow: none; }
window.dpsetup checkbutton > check { border-radius: 5px; }
window.dpsetup checkbutton > radio { border-radius: 12px; }
window.dpsetup checkbutton > check:checked, window.dpsetup checkbutton > radio:checked { background-image: none;
  background-color: #f6c21b; border-color: #f6c21b; color: #1d1711; }
window.dpsetup checkbutton:disabled { opacity: 0.6; }
window.dpsetup entry { min-height: 44px; background-image: none; background-color: #1d1711; color: #f4e9d0;
  border: 1px solid #54432f; border-radius: 8px; box-shadow: none; padding: 0 12px; }
window.dpsetup entry > text { background-image: none; background-color: transparent; color: #f4e9d0;
  box-shadow: none; }
window.dpsetup entry:focus-within { border-color: #f6c21b; outline: 2px solid #f6c21b; outline-offset: 2px; }
window.dpsetup switch { min-width: 52px; min-height: 28px; padding: 0; background-image: none;
  background-color: #3a2e22; border: 1px solid #54432f; border-radius: 14px; box-shadow: none; }
window.dpsetup switch:checked { background-image: none; background-color: #f6c21b; }
window.dpsetup switch:focus-visible, window.dpsetup switch:focus { outline: 2px solid #f6c21b; outline-offset: 2px; }
window.dpsetup switch > slider { min-width: 22px; min-height: 22px; margin: 2px; padding: 0; border: none;
  border-radius: 11px; background-image: none; background-color: #f4e9d0; box-shadow: none; }
window.dpsetup expander > title { min-height: 44px; color: #f6c21b; }
window.dpsetup expander > title:focus-visible { outline: 2px solid #f6c21b; outline-offset: 2px; }
window.dpsetup scrollbar slider { min-width: 8px; min-height: 8px; margin: 0; border: none; border-radius: 4px;
  background-color: #54432f; }
window.dpsetup progressbar.dpbar > trough { min-height: 16px; background-image: none; background-color: #3a2e22;
  border-radius: 8px; border: none; box-shadow: none; margin: 0; padding: 0; }
window.dpsetup progressbar.dpbar > trough > progress { min-height: 16px; min-width: 16px; background-image: none;
  background-color: #f6c21b; border-radius: 8px; border: none; box-shadow: none; margin: 0; padding: 0; }
'''


def find_asset(name):
    """An image: BIN/../share/dosplex/{setup,icons}/ (release, installed), else the repository paths."""
    here = os.path.dirname(os.path.realpath(__file__))
    for sub in ('../share/dosplex/setup', '../share/dosplex/icons', '../setup', 'icons'):
        path = os.path.normpath(os.path.join(here, sub, name))
        if os.path.isfile(path):
            return path
    return None


class SetupView:
    def __init__(self, wizard, backend_command, system):
        self.wiz = wizard
        self.backend_command = backend_command
        self.system = system
        self.backend = None
        self.exit_code = 0
        self.ctl = {}
        self.page_serial = 0
        self.page_time = 0.0
        self.pulse_id = None
        self.first_focus = None
        self.bar = None
        self.progress_label = None
        self.force_close = False
        self.script = None

    # ----- start
    def run(self):
        import gi
        gi.require_version('Gtk', '4.0')
        from gi.repository import Gio, Gtk
        self.Gtk = Gtk
        app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        app.connect('activate', self.on_activate)
        self.app = app
        status = app.run([])
        return self.exit_code if self.exit_code else (status if status else self.wiz.exit_status())

    def on_activate(self, app):
        from gi.repository import Gdk, Gtk, GLib
        self.Gdk, self.GLib = Gdk, GLib
        self.load_images()
        provider = Gtk.CssProvider()
        try:
            provider.load_from_data(CSS.encode('utf-8'))
        except TypeError:
            provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = Gtk.ApplicationWindow(application=app, title=TITLE)
        win.set_default_size(960, 640)
        win.add_css_class('dpsetup')
        win.set_focus_visible(True)
        win.connect('close-request', self.on_close_request)
        self.win = win
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.add_css_class('page')
        # header band
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        header.add_css_class('header')
        icon = self.picture('dosplex.png', 48)
        if icon is not None:
            header.append(icon)
        self.title_label = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self.title_label.add_css_class('title')
        header.append(self.title_label)
        outer.append(header)
        stripe = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, homogeneous=True)
        stripe.set_size_request(-1, 6)
        for i in range(6):
            block = Gtk.Box(hexpand=True)
            block.add_css_class('stripe-%d' % i)
            stripe.append(block)
        outer.append(stripe)
        self.scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        outer.append(self.scroller)
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        footer.add_css_class('footer')
        self.step_label = Gtk.Label(xalign=0, hexpand=True)
        self.step_label.add_css_class('muted')
        footer.append(self.step_label)
        self.buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        footer.append(self.buttons)
        outer.append(footer)
        win.set_child(outer)
        win.present()
        self.show_page()
        runner = os.environ.get('DOSPLEX_SETUP_SCRIPT')
        if runner:
            self.script = ScriptRunner(self, json.loads(runner), os.environ.get('DOSPLEX_SETUP_SHOTS'))
            self.script.start()

    # ----- small builders
    def load_images(self):
        """Every image is read into memory at start: an uninstall removes the files under /opt/dosplex."""
        from gi.repository import GLib
        self.textures = {}
        for name, size in (('dosplex.png', 48), ('discord-qr.png', 200)):
            path = find_asset(name)
            if path is None:
                continue
            try:
                with open(path, 'rb') as stream:
                    data = stream.read()
                self.textures[(name, size)] = self.Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
            except Exception:
                pass

    def picture(self, name, size):
        texture = self.textures.get((name, size))
        if texture is None:
            return None
        image = self.Gtk.Image.new_from_paintable(texture)
        image.set_pixel_size(size)
        return image

    def text(self, content, css=None, wide=True, full=False):
        label = self.Gtk.Label(label=content, xalign=0, wrap=True)
        if full:
            label.set_hexpand(True)
            if hasattr(label, 'set_natural_wrap_mode'):
                label.set_natural_wrap_mode(self.Gtk.NaturalWrapMode.WORD)
        else:
            label.set_max_width_chars(80 if wide else 40)
        if css:
            label.add_css_class(css)
        return label

    def tick(self, name, content, active, on_toggle, group=None, sensitive=True):
        Gtk = self.Gtk
        button = Gtk.CheckButton(label=content)
        if group is not None:
            button.set_group(group)
        button.set_active(active)
        button.set_sensitive(sensitive)
        child = button.get_child() if hasattr(button, 'get_child') else None
        if child is not None:
            child.set_wrap(True)
            child.set_xalign(0)
            child.set_max_width_chars(70)
        button.connect('toggled', lambda b: on_toggle(b.get_active()))
        self.ctl[name] = button
        return button

    def plain_button(self, content, action, css=None, name=None):
        button = self.Gtk.Button(label=content)
        if css:
            button.add_css_class(css)
        button.connect('clicked', lambda b: self.do_action(action))
        if name:
            self.ctl[name] = button
        return button

    def box(self, css=None, spacing=10):
        box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=spacing)
        if css:
            box.add_css_class(css)
        return box

    # ----- pages
    def show_page(self):
        import time
        Gtk = self.Gtk
        wiz = self.wiz
        self.stop_pulse()
        self.ctl = {}
        self.first_focus = None
        self.bar = None
        self.progress_label = None
        page = wiz.current
        self.title_label.set_label(wiz.title(page))
        content = self.box(spacing=14)
        content.set_margin_top(24)
        content.set_margin_bottom(24)
        content.set_margin_start(36)
        content.set_margin_end(36)
        getattr(self, 'page_' + page)(content)
        self.scroller.set_child(content)
        self.page_serial += 1
        self.page_time = time.monotonic()
        n, count = wiz.step()
        self.step_label.set_label('Step %d of %d' % (n, count))
        self.build_footer()
        self.place_focus()
        if wiz.current == 'checking':
            self.enter_checking()

    def build_footer(self):
        child = self.buttons.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.buttons.remove(child)
            child = nxt
        foot = self.wiz.footer()
        self.ctl.pop('back', None)
        self.ctl.pop('primary', None)
        if foot['back']:
            label, action = foot['back']
            self.buttons.append(self.plain_button(label, action, name='start' if action == 'start' else 'back'))
        if foot['next']:
            label, enabled, action = foot['next']
            css = 'primary'
            if action == 'next' and self.wiz.current == 'summary' and self.wiz.mode == 'uninstall':
                css = 'destructive'
            primary = self.plain_button(label, action, css, name='primary')
            primary.primary_action = action
            self.buttons.append(primary)
            self.apply_enabled(primary, enabled)
        else:
            self.win.set_default_widget(None)

    def apply_enabled(self, primary, enabled):
        primary.set_sensitive(enabled)
        self.win.set_default_widget(primary if enabled else None)

    def refresh_footer(self):
        """A choice changed: update the primary button in place, the focus stays where it is."""
        foot = self.wiz.footer()
        primary = self.ctl.get('primary')
        if primary is not None and foot['next'] and foot['next'][2] == primary.primary_action:
            self.apply_enabled(primary, foot['next'][1])
        else:
            self.build_footer()

    def want_focus(self, widget):
        """The first control of a page that wants an answer gets the focus when the page is shown."""
        if self.first_focus is None and widget.get_sensitive():
            self.first_focus = widget

    def place_focus(self):
        target = self.first_focus
        if target is None:
            primary, back = self.ctl.get('primary'), self.ctl.get('back')
            if primary is not None and primary.get_sensitive():
                target = primary
            elif back is not None:
                target = back
        if target is not None:
            target.grab_focus()

    def page_choose(self, box):
        wiz = self.wiz
        box.append(self.text('Pick the dosplex-VERSION.tar.gz file you downloaded. Keep its .minisig file beside it.'))
        picked = (wiz.source or {}).get('release')
        pick = self.plain_button('Choose file…', 'pick', name='pick')
        if not picked:
            self.want_focus(pick)
        box.append(pick)
        if picked:
            box.append(self.text(picked, 'muted'))

    def page_welcome(self, box):
        Gtk = self.Gtk
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=32)
        left = self.box(spacing=12)
        left.set_hexpand(True)
        self.continuing(left)
        left.append(self.text('Thank you for trying the alpha.', 'lead'))
        left.append(self.text('DosPlex puts two players on one screen. Each player signs in to their own Steam '
                              'account, with their own library, saves and controller, inside SteamOS Gaming mode.'))
        left.append(self.text('You are early, and that helps a lot. I build DosPlex on evenings and weekends, and '
                              'what testers tell me decides what I fix first.'))
        left.append(self.text('Want to hang out? Come to the Discord and tell me what you played, which machine you '
                              'used and how it went.'))
        left.append(self.text('Roy'))
        row.append(left)
        row.append(self.discord_box())
        box.append(row)

    def discord_box(self):
        Gtk = self.Gtk
        side = self.box(spacing=10)
        side.set_valign(Gtk.Align.START)
        qr = self.picture('discord-qr.png', 200)
        if qr is not None:
            qr.set_halign(Gtk.Align.CENTER)
            side.append(qr)
        address = self.Gtk.Label(label=DISCORD_SHORT)
        address.add_css_class('heading')
        address.set_halign(Gtk.Align.CENTER)
        address.set_selectable(True)
        side.append(address)
        side.append(self.plain_button('Open Discord', 'discord', name='discord'))
        return side

    def page_expect(self, box):
        wiz = self.wiz
        box.append(self.text('DosPlex is early software and can contain bugs. You test it at your own risk.'))
        for line in ('Expect rough edges. A game, a controller or a screen may not behave.',
                     'The install adds DosPlex and a second account, Guest, for player two.',
                     'DosPlex runs only when you start it. A restart brings back plain SteamOS.',
                     'You can uninstall at any time, from the DosPlex Setup entry in the Desktop mode menu.'):
            box.append(self.text('•  ' + line))
        warn = self.box('warning-box', 8)
        warn.append(self.text('Careful with anti-cheat games', 'heading'))
        warn.append(self.text("Games with anti-cheat have not been tested with DosPlex. Anti-cheat software may flag "
                              "the game or the account. If a game warns you or refuses to start, stop and play it "
                              "without DosPlex."))
        box.append(warn)

        def toggled(on):
            wiz.accepted = on
            self.refresh_footer()
        ack = self.tick('ack', 'I understand that this is alpha software and that I use it at my own risk.',
                        wiz.accepted, toggled)
        self.want_focus(ack)
        box.append(ack)

    def page_password(self, box):
        Gtk = self.Gtk
        box.append(self.text('SteamOS has no password for the "%s" account until you set one. Installing needs it '
                             'once. You type it in the next step, and again whenever something needs administrator '
                             'rights.' % self.wiz.user))
        box.append(self.text('Pick one you will remember. Nobody can read it back for you.'))
        grid = Gtk.Grid(row_spacing=10, column_spacing=16)
        for row, (name, caption) in enumerate((('password', 'Password'), ('repeat', 'Repeat the password'))):
            label = self.text(caption, wide=False)
            label.set_valign(Gtk.Align.CENTER)
            grid.attach(label, 0, row, 1, 1)
            entry = Gtk.Entry(visibility=False, hexpand=True)
            entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            entry.set_activates_default(True)
            entry.set_size_request(320, -1)
            grid.attach(entry, 1, row, 1, 1)
            self.ctl[name] = entry
            self.want_focus(entry)
        show = Gtk.Switch(valign=Gtk.Align.CENTER)

        def shown(switch, state):
            for key in ('password', 'repeat'):
                self.ctl[key].set_visibility(state)
            return False
        show.connect('state-set', shown)
        grid.attach(self.text('Show', wide=False), 0, 2, 1, 1)
        holder = Gtk.Box(halign=Gtk.Align.START)
        holder.append(show)
        grid.attach(holder, 1, 2, 1, 1)
        self.ctl['show'] = show
        box.append(grid)
        self.password_error = self.text('', 'problem')
        box.append(self.password_error)

    def page_checking(self, box):
        Gtk = self.Gtk
        wiz = self.wiz
        state = wiz.check_state
        if state in ('idle', 'waiting'):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            spinner = Gtk.Spinner()
            spinner.set_size_request(32, 32)
            spinner.start()
            row.append(spinner)
            row.append(self.text('Type your password in the dialog that opens.'))
            box.append(row)
            return
        if state == 'locked':
            for content, css in wiz.locked_text()[1]:
                box.append(self.text(content, css))
            return
        if state == 'start_failed':
            box.append(self.text(START_FAILED, 'problem'))
        elif state == 'describe_error':
            box.append(self.text(wiz.error, 'problem'))
        elif state == 'died':
            box.append(self.text(wiz.error, 'problem'))
        if state != 'ready':
            if wiz.detail:
                box.append(self.text(wiz.detail, 'muted'))
            return
        d = wiz.describe
        if wiz.mode == 'uninstall' and wiz.nothing_to_uninstall():
            box.append(self.text(NOT_INSTALLED))
            return
        self.checks_list(box)
        if wiz.mode == 'install':
            if not d.get('can_install'):
                box.append(self.text(CANNOT_INSTALL, 'heading'))
                return
            text = wiz.checking_text()
            if text:
                box.append(self.text(text))
            untested = d.get('untested')
            if untested is not None:
                warn = self.box('warning-box', 8)
                warn.append(self.text(untested.get('text', ''), 'warning'))

                def toggled(on):
                    wiz.allow_untested = on
                    self.refresh_footer()
                untested_tick = self.tick('untested', 'Install anyway', wiz.allow_untested, toggled)
                self.want_focus(untested_tick)
                warn.append(untested_tick)
                box.append(warn)
            if wiz.can_switch_to_uninstall():
                button = self.plain_button('Uninstall DosPlex instead', 'uninstead', 'linkish', 'uninstall-instead')
                button.set_halign(Gtk.Align.START)
                box.append(button)
        else:
            installed = d.get('installed')
            if installed and not wiz.visible_checks():
                box.append(self.text('DosPlex %s is installed on this device.' % installed.get('version', '')))

    def check_row(self, check):
        marks = {'ok': ('✓', 'good'), 'warning': ('!', 'warning'), 'problem': ('✕', 'problem')}
        mark, css = marks.get(check.get('level'), ('•', None))
        row = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=12)
        sign = self.Gtk.Label(label=mark, xalign=0.5, yalign=0)
        sign.set_size_request(24, -1)
        if css:
            sign.add_css_class(css)
        row.append(sign)
        row.append(self.text(check.get('text', ''), full=True))
        return row

    def checks_list(self, box):
        """Warnings and problems in full; the ok checks in one line with a closed expander."""
        shown, ok = self.wiz.check_groups()
        if shown:
            panel = self.box('panel', 6)
            for check in shown:
                panel.append(self.check_row(check))
            box.append(panel)
        if ok:
            box.append(self.text(self.wiz.checks_summary(), 'heading', full=True))
            expander = self.Gtk.Expander(label='Show details')
            expander.set_expanded(False)
            panel = self.box('panel', 6)
            for check in ok:
                panel.append(self.check_row(check))
            expander.set_child(panel)
            self.ctl['details'] = expander
            box.append(expander)

    def page_options(self, box):
        wiz = self.wiz
        library_ok = wiz.option_available('library')

        def lib(on):
            wiz.library = on
        library_tick = self.tick('library', 'Shared game library', wiz.library, lib, sensitive=library_ok)
        self.want_focus(library_tick)
        box.append(library_tick)
        under = ('Installed games move into one store. Both players see them in their own library and play one copy. '
                 'Each still needs to own the game. It is the one place where the two accounts share files: untick '
                 'it to keep their files apart.')
        if not library_ok:
            under = 'The install keeps this as it is. Change it later with the terminal command: sudo dosplex library on|off'
        note = self.text(under, 'muted')
        note.set_margin_start(40)
        box.append(note)
        auto_ok = wiz.option_available('autostart') if wiz.describe and 'autostart' in (wiz.describe.get('options') or {}) else True

        def auto(on):
            wiz.autostart = on
        auto_tick = self.tick('autostart', 'Start DosPlex when the device starts (experimental)', wiz.autostart, auto,
                              sensitive=auto_ok)
        self.want_focus(auto_tick)
        box.append(auto_tick)
        note = self.text('The device starts DosPlex by itself, with the main player on the full screen. If DosPlex '
                         'cannot start, you get plain SteamOS.', 'muted')
        note.set_margin_start(40)
        box.append(note)

    def page_summary(self, box):
        wiz = self.wiz
        if wiz.mode == 'install':
            box.append(self.text(wiz.summary_intro()))
        panel = self.box('panel', 8)
        for line in wiz.summary_lines():
            panel.append(self.text('•  ' + line))
        box.append(panel)

    def page_progress(self, box):
        Gtk = self.Gtk
        wiz = self.wiz
        if wiz.op_state == 'failed':
            box.append(self.text(wiz.error, 'problem'))
            if wiz.detail:
                box.append(self.text(wiz.detail, 'muted'))
            for note in wiz.notes:
                box.append(self.text(note))
            if wiz.mode == 'install':
                box.append(self.text('Nothing is lost. You can close this and try again. If it keeps failing, tell me '
                                     'on Discord or open an issue.'))
            else:
                box.append(self.text('DosPlex is still installed unless the text above says otherwise.'))
            return
        self.bar = Gtk.ProgressBar()
        self.bar.add_css_class('dpbar')
        self.bar.set_size_request(-1, 16)
        self.progress_label = self.text('', 'muted')
        box.append(self.bar)
        box.append(self.progress_label)
        self.update_progress()

    def update_progress(self):
        prog = self.wiz.progress
        if self.bar is None:
            return
        if prog and prog['of']:
            self.stop_pulse()
            self.bar.set_fraction(min(1.0, prog['done'] / prog['of']))
            self.progress_label.set_label(prog['text'])
        else:
            if self.pulse_id is None:
                self.pulse_id = self.GLib.timeout_add(120, self.pulse)
            if prog:
                self.progress_label.set_label(prog['text'])

    def pulse(self):
        if self.bar is None:
            self.pulse_id = None
            return False
        self.bar.pulse()
        return True

    def stop_pulse(self):
        if self.pulse_id is not None:
            self.GLib.source_remove(self.pulse_id)
            self.pulse_id = None

    def page_done(self, box):
        Gtk = self.Gtk
        wiz = self.wiz
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=32)
        left = self.box(spacing=12)
        left.set_hexpand(True)
        self.done_box = left
        if wiz.mode == 'install':
            left.append(self.text('To play: go back to Gaming mode, open your Library, choose Non-Steam and start '
                                  'DosPlex.'))
            if wiz.start_offered():
                left.append(self.text('Or choose Start DosPlex: the device switches to Gaming mode with DosPlex '
                                      'running. Save your desktop work first.', 'muted'))
            left.append(self.text('The second player signs in to their own Steam account the first time.'))
            left.append(self.text('If something breaks or feels wrong, I want to hear it. Thank you for testing.'))
        else:
            left.append(self.text('Thank you for testing. If you have a minute, tell me why you removed it. That '
                                  'helps more than anything.'))
        left.append(self.text('Roy'))
        notes = wiz.done_notes() if wiz.mode == 'install' else wiz.notes
        if notes:
            left.append(self.text('Notes', 'heading'))
            for note in notes:
                left.append(self.text('•  ' + note, 'muted'))
        row.append(left)
        row.append(self.discord_box())
        box.append(row)

    def continuing(self, box):
        """The one quiet line of a start that the one-time autostart entry made."""
        if self.wiz.resumed:
            box.append(self.text(CONTINUING, 'muted'))
            self.ctl['resumed'] = box

    def page_start(self, box):
        self.continuing(box)
        if self.wiz.installed_hint:
            box.append(self.text('DosPlex is installed on this device.'))
        else:
            box.append(self.text('DosPlex does not seem to be installed on this device. You can still look for '
                                 'what it left behind.'))

    def page_games(self, box):
        wiz = self.wiz
        box.append(self.text('The shared game library is on. Every shared game goes back to its account before '
                             'DosPlex is removed.'))
        panel = self.box('panel', 6)
        for line in wiz.game_lines():
            panel.append(self.text('•  ' + line))
        box.append(panel)
        box.append(self.text('DosPlex and Steam close for a moment while the games move. Close your games first.'))
        disks = wiz.absent_disks()
        if disks:
            warn = self.box('danger-box', 6)
            for name in disks:
                warn.append(self.text('A disk of the shared game library is not connected: %s. Connect it and start '
                                      'again.' % name, 'problem'))
            box.append(warn)

    def page_accounts(self, box):
        wiz = self.wiz
        box.append(self.text(wiz.accounts_text()))
        if (wiz.uninstall_info() or {}).get('foreign_guest'):
            box.append(self.text('Guest was on this device before DosPlex, so DosPlex leaves it.', 'muted'))
        holder = self.box(spacing=2)
        group = None
        each_box = self.box(spacing=2)
        each_box.set_margin_start(40)
        warn_box = self.box('danger-box', 8)
        tick_slot = self.box(spacing=0)

        def rebuild_warning(focus=False):
            child = warn_box.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                warn_box.remove(child)
                child = nxt
            lines = wiz.removal_warnings()
            was_hidden = not warn_box.get_visible()
            warn_box.set_visible(bool(lines))
            if not lines:
                self.ctl.pop('delete', None)
                return
            for line in lines:
                warn_box.append(self.text(line, 'problem'))

            def toggled(on):
                wiz.delete_ok = on
                self.refresh_footer()
            delete_tick = self.tick('delete', 'Yes, delete these folders', wiz.delete_ok, toggled)
            warn_box.append(delete_tick)
            if focus and was_hidden:
                delete_tick.grab_focus()

        def chosen(key):
            def handler(on):
                if not on:
                    return
                wiz.set_account_choice(key)
                each_box.set_visible(key == 'each')
                rebuild_warning(focus=key != 'each')
                self.refresh_footer()
            return handler

        for key, label in wiz.account_options():
            button = self.tick('radio:' + key, label, wiz.account_choice == key, chosen(key), group)
            self.ctl[key] = button
            self.want_focus(button)
            if group is None:
                group = button
            holder.append(button)
        box.append(holder)
        for account in wiz.accounts():
            def each_toggled(on, user=account['user']):
                wiz.set_each(user, on)
                rebuild_warning()
                self.refresh_footer()
            each_box.append(self.tick('remove:' + account['user'], 'Remove ' + account['label'],
                                      account['user'] in wiz.each, each_toggled))
        each_box.set_visible(wiz.account_choice == 'each')
        box.append(each_box)
        box.append(warn_box)
        rebuild_warning()

    # ----- actions
    def do_action(self, action):
        wiz = self.wiz
        if action == 'close':
            self.win.close()
        elif action == 'start':
            self.start_dosplex()
        elif action == 'back':
            wiz.go_back()
            self.show_page()
        elif action == 'next':
            page = wiz.current
            request = wiz.go_next()
            if page == 'summary' and request is not None:
                self.send(request)
            self.show_page()
        elif action == 'password':
            self.set_password()
        elif action == 'retry':
            self.retry()
        elif action == 'discord':
            self.open_discord()
        elif action == 'uninstead':
            if wiz.switch_to_uninstall():
                self.show_page()
        elif action == 'pick':
            self.pick_file()
        elif action == 'resume':
            self.arrange_resume()

    def start_dosplex(self):
        """Start DosPlex from the last page: the helper ends first (it must be gone before the session is switched
        away), then the start service is asked. After a yes the window closes by itself."""
        if self.backend is not None:
            self.backend.close()
        self.system.helper_closed = lambda: self.backend is None or self.backend.closing
        ok, message = self.system.start_dosplex()
        if ok:
            child = self.done_box.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.done_box.remove(child)
                child = nxt
            self.done_box.append(self.text('Starting DosPlex. The device switches to Gaming mode now.'))
            child = self.buttons.get_first_child()
            while child is not None:
                child.set_sensitive(False)
                child = child.get_next_sibling()
            self.GLib.timeout_add(2000, self.leave)
            return
        if 'startfail' in self.ctl:
            self.done_box.remove(self.ctl['startfail'])
        self.ctl['startfail'] = self.text(message or START_FAILED_HERE, 'problem')
        self.done_box.insert_child_after(self.ctl['startfail'], self.done_box.get_first_child())

    def leave(self):
        self.force_close = True
        self.win.close()
        return False

    def arrange_resume(self):
        wiz = self.wiz
        request = wiz.resume_request()
        try:
            if request is None:
                raise OSError('There is nothing to open again.')
            self.system.write_resume(request)
        except OSError as error:
            wiz.resume_state, wiz.resume_error = 'failed', str(error)
        else:
            # The files are in place; only now is the start service asked, so that what it does next finds them.
            ok, _message = self.system.ask_desktop()
            wiz.resume_manual = not ok
            wiz.resume_state = 'turning' if ok else 'ready'
        wiz.check_state = 'locked'
        self.show_page()

    def set_password(self):
        wiz = self.wiz
        first = self.ctl['password'].get_text()
        second = self.ctl['repeat'].get_text()
        problem = check_new_password(first, second)
        ok, detail = (False, '')
        if problem is None:
            ok, detail = self.system.set_password(wiz.user, first)
        # the password is not kept past this call
        first = second = None
        self.ctl['password'].set_text('')
        self.ctl['repeat'].set_text('')
        if problem is not None:
            self.password_error.set_label(problem)
            return
        if not ok:
            self.password_error.set_label('The password could not be set: ' + detail)
            return
        wiz.password_done = True
        self.do_action('next')

    def open_discord(self):
        try:
            from gi.repository import Gio
            Gio.AppInfo.launch_default_for_uri(DISCORD_URI, None)
        except Exception:
            pass        # the QR and the printed address are the fallback

    def pick_file(self):
        Gtk = self.Gtk
        from gi.repository import Gio, GLib
        dialog = Gtk.FileDialog()
        dialog.set_title('Choose the release file')
        flt = Gtk.FileFilter()
        flt.set_name('DosPlex releases (dosplex-*.tar.gz)')
        flt.add_pattern('dosplex-*.tar.gz')
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dialog.set_filters(filters)

        def done(dlg, result):
            try:
                gfile = dlg.open_finish(result)
            except GLib.Error:
                return
            if gfile is not None and gfile.get_path():
                self.release_chosen(gfile.get_path())
        dialog.open(self.win, None, done)

    def release_chosen(self, path):
        self.wiz.set_release(path)
        self.show_page()

    # ----- the helper
    def ensure_backend(self):
        if self.backend is None or not self.backend.alive():
            self.backend = Backend(self.backend_command, self.from_thread)
            self.backend.start()

    def from_thread(self, kind, data):
        self.GLib.idle_add(self.on_event, kind, data)

    def send(self, request):
        self.ensure_backend()
        self.backend.send(request)

    def enter_checking(self):
        wiz = self.wiz
        if wiz.check_state != 'idle':
            return
        wiz.begin_checking()
        self.send(wiz.describe_request())

    def retry(self):
        wiz = self.wiz
        wiz.begin_checking()
        if self.backend is not None and self.backend.alive() and self.backend.got_hello:
            self.backend.send(wiz.describe_request())
        else:
            if self.backend is not None:
                self.backend.stop()
            self.backend = None
            self.send(wiz.describe_request())
        self.show_page()

    def on_event(self, kind, data):
        wiz = self.wiz
        before = (wiz.check_state, wiz.op_state, wiz.current)
        wiz.handle_event(kind, data)
        if kind == 'progress':
            self.update_progress()
        elif kind in ('final', 'exit') and (before != (wiz.check_state, wiz.op_state, wiz.current)):
            self.show_page()
        return False

    # ----- closing
    def on_close_request(self, win):
        if self.wiz.op_running() and not self.force_close:
            self.ask_close()
            return True
        if self.backend is not None:
            self.backend.close()
        return False

    def ask_close(self):
        Gtk = self.Gtk
        from gi.repository import GLib
        dialog = Gtk.AlertDialog()
        dialog.set_message('DosPlex is still working. Closing now does not stop it.')
        dialog.set_buttons(['Stay', 'Close anyway'])
        dialog.set_cancel_button(0)
        dialog.set_default_button(0)

        def answered(dlg, result):
            try:
                index = dlg.choose_finish(result)
            except GLib.Error:
                index = 0
            if index == 1:
                self.force_close = True
                self.win.close()
        dialog.choose(self.win, None, answered)

    def finish(self, code):
        """Used by the script runner: end the program with a status."""
        if code:
            self.exit_code = code
        self.force_close = True
        self.win.close()

    # ----- screenshots (script runs)
    def save_shot(self, path):
        Gtk = self.Gtk
        width, height = self.win.get_width(), self.win.get_height()
        paintable = Gtk.WidgetPaintable.new(self.win)
        snapshot = Gtk.Snapshot()
        paintable.snapshot(snapshot, width, height)
        node = snapshot.to_node()
        renderer = self.win.get_native().get_renderer()
        texture = renderer.render_texture(node, None)
        texture.save_to_png(path)


class ScriptRunner:
    """Runs DOSPLEX_SETUP_SCRIPT: a JSON list of steps (see the top of the file)."""

    def __init__(self, view, steps, shots_dir):
        self.view = view
        self.steps = steps
        self.shots_dir = shots_dir
        self.index = 0
        self.waited = 0.0
        self.shot_serial = 0
        self.shot_count = 0
        self.sleep_left = 0.0

    def start(self):
        if self.shots_dir:
            os.makedirs(self.shots_dir, exist_ok=True)
        self.view.GLib.timeout_add(100, self.tick)

    def tick(self):
        import time
        view = self.view
        if self.sleep_left > 0:
            self.sleep_left -= 0.1
            return True
        if self.shots_dir and view.page_serial != self.shot_serial:
            if time.monotonic() - view.page_time < 0.35:
                return True
            self.shot_serial = view.page_serial
            self.shot_count += 1
            try:
                view.save_shot(os.path.join(self.shots_dir, '%02d-%s-%s.png' % (self.shot_count, view.wiz.mode,
                                                                                 view.wiz.current)))
            except Exception as error:
                print('screenshot failed: %s' % error, file=sys.stderr)
        if self.index >= len(self.steps):
            view.finish(0)
            return False
        step = self.steps[self.index]
        try:
            done = self.run_step(step)
        except Exception as error:
            print('setup script step %r failed: %s' % (step, error), file=sys.stderr)
            view.finish(3)
            return False
        if done:
            self.index += 1
            self.waited = 0.0
        else:
            self.waited += 0.1
            if self.waited > 15:
                print('setup script step %r timed out on page %s' % (step, view.wiz.current), file=sys.stderr)
                view.finish(3)
                return False
        return True

    def run_step(self, step):
        view = self.view
        verb, _, arg = step.partition(':')
        ctl = view.ctl
        if verb == 'page':
            return view.wiz.current == arg
        if verb in ('tick', 'untick'):
            widget = ctl.get(arg)
            if widget is None or not widget.get_sensitive():
                return False
            widget.set_active(verb == 'tick')
            return True
        if verb == 'radio':
            widget = ctl.get(arg)
            if widget is None:
                return False
            widget.set_active(True)
            return True
        if verb == 'click':
            widget = ctl.get(arg)
            if widget is None or not widget.get_sensitive():
                return False
            widget.emit('clicked')
            return True
        if verb == 'entry':
            name, _, text = arg.partition('=')
            widget = ctl.get(name)
            if widget is None:
                return False
            widget.set_text(text)
            return True
        if verb == 'pick':
            view.release_chosen(arg)
            return True
        if verb in ('next', 'close'):
            widget = ctl.get('primary')
            if widget is None or not widget.get_sensitive():
                return False
            if verb == 'close' and widget.primary_action != 'close':
                return False
            widget.emit('clicked')
            return True
        if verb == 'back':
            widget = ctl.get('back')
            if widget is None:
                return False
            widget.emit('clicked')
            return True
        if verb == 'blocked':
            widget = ctl.get('primary')
            return widget is not None and not widget.get_sensitive()
        if verb == 'expand':
            widget = ctl.get(arg)
            if widget is None:
                return False
            widget.set_expanded(True)
            return True
        if verb == 'focus':
            widget = ctl.get(arg)
            focus = view.win.get_focus()
            if widget is None or focus is None:
                return False
            return focus is widget or focus.is_ancestor(widget)
        if verb == 'absent':
            return arg not in ctl
        if verb == 'present':
            return arg in ctl
        if verb == 'title':
            return view.title_label.get_label() == arg
        if verb == 'shot':
            view.save_shot(os.path.join(self.shots_dir, 'extra-%s-%s.png' % (view.wiz.current, arg))) \
                if self.shots_dir else None
            return True
        if verb == 'wait':
            self.sleep_left = float(arg)
            return True
        raise ValueError('unknown step')


if __name__ == '__main__':
    sys.exit(main())
