#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright 2026 RoyÅke (Roy-Åke Martinsson)
"""Enroll the slots of a Steam Controller receiver that is plugged in while DosPlex runs.

start-external-native-trial.py enrolls the slots of the receivers that are plugged in when DosPlex starts. A receiver
plugged in later (a Puck next to the built-in receiver) would stay unused until DosPlex is stopped and started again. This
service, a unit of the session like native-output-watch.py, looks for such slots and enrolls each one through
enroll-native-controller.py, the tool the bootstrap uses.

It looks at its start, after every udev hidraw event once no further event has come for two seconds (a Puck's interfaces
appear one after another), and every 30 seconds. A slot counts as enrolled when its token is in native_extra_controllers
or its /dev/hidrawN path is in a device plan of the trial. Slots that do not fit the limit of the enrol tool are reported
once and not tried again until the set of receivers changes. A slot whose enrolment fails (the trial lock is held by
another operation, the tool raises) is reported and tried again after 5 s, 10 s, then every 30 s; the watcher goes on with
the other slots and never exits because of one.

Not covered: a receiver that is unplugged. Its slots stay enrolled, as they do today, until DosPlex is stopped.
"""
import argparse
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time

SETTLE_SECONDS = 2          # no hidraw event for this long before the slots are looked at
LOOK_SECONDS = 30           # a look of its own, whatever udev said
RETRY_SECONDS = (5, 10, 30)  # after a slot failed; the last value repeats
POLL_SECONDS = .5


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


class HidrawMonitor:
    """`udevadm monitor` for hidraw (as UdevMonitor in native-pads.py); changed() says whether an event came in since asked."""

    def __init__(self, spawn=None):
        self.spawn = spawn or (lambda: subprocess.Popen(
            ['udevadm', 'monitor', '--udev', '--subsystem-match=hidraw'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
        self.process = None

    def changed(self):
        if self.process is None or self.process.poll() is not None:
            self.process = self.spawn()
            return True                                  # (a restarted monitor may have missed events)
        fd = self.process.stdout.fileno()
        seen = False
        while select.select([fd], [], [], 0)[0]:
            data = os.read(fd, 65536)
            if not data:
                return True
            seen = seen or re.search(rb'^UDEV\s+\[', data, re.M) is not None
        return seen

    def close(self):
        if self.process is not None:
            with contextlib.suppress(OSError):
                self.process.terminate()
                self.process.wait(2)
            self.process = None


class Watcher:
    """The look-and-enroll logic. Everything it touches comes in through the constructor, so that a test can fake it.

    root: the trial; sysroot: the kernel's device tree; inspect(hid, sysroot) -> (interface, key) as the bootstrap's
    inspect_slot; enroll(root, hid) -> dict as enroll-native-controller.py run; ready() waits for routing; ownership: the
    native-ownership module; max_slots: MAX_EXTRA_SLOTS of the enrol tool; monitor: has changed().
    """

    def __init__(self, root, sysroot, inspect, enroll, ready, ownership, max_slots, monitor, clock=time.monotonic,
                 sleep=time.sleep, out=None):
        self.root, self.sysroot, self.inspect, self.enroll, self.ready = root, sysroot, inspect, enroll, ready
        self.ownership, self.max_slots, self.monitor, self.clock, self.sleep = ownership, max_slots, monitor, clock, sleep
        self.out = out or (lambda line: print(json.dumps(line), flush=True))
        self.next_look = self.clock()      # the look at the start
        self.event_at = None               # when the last hidraw event came, until it has been settled
        self.failures = {}                 # hid -> (failures so far, earliest next try)
        self.reasons = {}                  # hid -> the reason last logged for it
        self.left_out = set()              # hid paths left out for capacity, until the receivers change
        self.twins = set()                 # hid paths reported as the same slot identity as another
        self.receivers = None              # the set of receivers when left_out was made

    def slots(self):
        """Every slot the bootstrap would accept, as (hid, key), in its order: receiver, interface number, node."""
        found = []
        for entry in (self.sysroot / 'class/hidraw').glob('hidraw*'):
            hid = Path('/dev') / entry.name
            try:
                interface, key = self.inspect(hid, self.sysroot)
                node = int(entry.name[len('hidraw'):])
            except (OSError, ValueError):
                continue  # Not a 28de:1304/1305 interface, or one that vanished while looking.
            try:
                number = int((interface / 'bInterfaceNumber').read_text().strip(), 16)  # sysfs prints hex
            except (OSError, ValueError):
                number = 0
            found.append((str(interface.parent.resolve()), number, node, hid, key))
        found.sort(key=lambda item: item[:3])
        return [(receiver, str(hid), key) for receiver, _, _, hid, key in found]

    def journal(self):
        """(tokens, device paths, how many more slots fit), or None when the trial is not a started retained one."""
        tx = json.loads((self.root / 'transaction.json').read_text())
        if tx.get('phase') != 'started' or not tx.get('keep_session'):
            return None
        extras = tx.get('native_extra_controllers', {})
        specs = self.ownership.device_specs(tx)
        lib = self.root / 'bundle/libexec'
        paths = set()
        for kind, _, _ in specs:
            plan = json.loads((lib / ('native-' + kind + '-plan.json')).read_text())
            paths.update(record['path'] for record in plan['devices'])
        return set(extras), paths, max(0, min(self.max_slots - len(extras), self.max_slots + 2 - len(specs)))

    def say(self, hid, reason, tries=None):
        """One native_receiver_watch_wait line per slot and reason: the same reason is not logged twice in a row."""
        if self.reasons.get(hid) != reason:
            self.reasons[hid] = reason
            line = {'native_receiver_watch_wait': hid, 'reason': reason}
            if tries is not None:
                line['retry_in'] = tries
            self.out(line)

    def look(self):
        """Enroll what is not enrolled yet and fits. Never raises: a failure is logged and the next look tries again."""
        now = self.clock()
        try:
            state = self.journal()
            if state is None:
                return
            tokens, paths, room = state
            slots = self.slots()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.say(None, '%s: %s' % (type(error).__name__, error))
            return
        self.reasons.pop(None, None)
        receivers = frozenset(receiver for receiver, _, _ in slots)
        if receivers != self.receivers:
            self.receivers, self.left_out = receivers, set()
        taken = {}
        pending = []
        for receiver, hid, key in slots:
            if key[:8] in tokens or hid in paths or hid in self.left_out:
                continue
            if key[:8] in taken:
                if hid not in self.twins:
                    self.twins.add(hid)
                    self.out({'native_receiver_slot_skipped': hid, 'reason': 'the same slot identity as ' + taken[key[:8]]})
                continue
            taken[key[:8]] = hid
            pending.append((hid, key))
        for hid in [h for h in self.failures if h not in [p[0] for p in pending[:room]]]:
            self.failures.pop(hid), self.reasons.pop(hid, None)       # enrolled by someone else, or unplugged, meanwhile
        for hid, key in pending[room:]:
            self.left_out.add(hid)
            self.out({'native_receiver_slot_skipped': hid, 'reason': 'more than %d slots' % self.max_slots})
        for hid, key in pending[:room]:
            tries, earliest = self.failures.get(hid, (0, 0))
            if now < earliest:
                continue
            try:
                result = self.enroll(self.root, Path(hid)) or {}
            except BlockingIOError:
                self.failed(hid, now, tries, 'the trial lock is held by another operation')
                continue
            except Exception as error:   # one slot must never end the watcher
                self.failed(hid, now, tries, '%s: %s' % (type(error).__name__, error))
                continue
            self.failures.pop(hid, None)
            self.reasons.pop(hid, None)
            self.out({'native_receiver_enrolled': hid, 'id': result.get('id'), 'name': result.get('name')})
            try:
                self.ready()   # the tool stopped and started the capture router
            except Exception as error:
                self.say(hid, 'routing: %s' % error)

    def failed(self, hid, now, tries, reason):
        delay = RETRY_SECONDS[min(tries, len(RETRY_SECONDS) - 1)]
        self.failures[hid] = (tries + 1, now + delay)
        self.say(hid, reason, delay)

    def tick(self):
        """One poll: take in udev events, look when it is time. Returns whether it looked."""
        now = self.clock()
        if self.monitor.changed():
            self.event_at = now
        due = now >= self.next_look or (self.event_at is not None and now - self.event_at >= SETTLE_SECONDS)
        due = due or any(now >= earliest for _, earliest in self.failures.values())
        if due:
            self.event_at = None
            self.look()
            self.next_look = self.clock() + LOOK_SECONDS
        return due

    def run(self, alive=lambda: True):
        try:
            while alive():
                self.tick()
                self.sleep(POLL_SECONDS)
        finally:
            close = getattr(self.monitor, 'close', None)
            if close:
                close()


def main(root):
    if os.geteuid() != 0:
        raise RuntimeError('requires root')
    if root.parent != Path('/run') or not re.fullmatch('dosplex-trial-[a-f0-9]{32}', root.name):
        raise ValueError('requires exact root retained trial')
    lib, tools = root / 'bundle/libexec', root / 'bundle/tools'
    shared = load('shared', lib / 'native-deck-relay.py')
    for path in (root / 'transaction.json', lib, tools, lib / 'native-ownership.py',
                 tools / 'start-external-native-trial.py', tools / 'enroll-native-controller.py'):
        shared.trusted(path)
    bootstrap = load('bootstrap', tools / 'start-external-native-trial.py')
    enroll = load('enroll', tools / 'enroll-native-controller.py')
    ownership = load('ownership', lib / 'native-ownership.py')
    Watcher(root, Path('/sys'), bootstrap.inspect_slot, enroll.run, lambda: bootstrap.routing_ready(root), ownership,
            enroll.MAX_EXTRA_SLOTS, HidrawMonitor()).run(root.exists)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    main(p.parse_args().root)
