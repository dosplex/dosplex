# The setup interface

`dosplex setup-backend` is what the visual installer (`dosplex-setup`) talks to. It runs as root, does every check
and change itself, and takes no decision that the terminal commands `install` and `uninstall` do not take. A user
interface only asks the questions and shows the answers.

You do not need it to install DosPlex. The terminal commands in [steamos-installation.md](steamos-installation.md)
do the same work.

## Transport

- The interface starts `dosplex setup-backend` once, as root, and keeps it for the whole session.
- Each request is one JSON object on one line of standard input. Each answer is one JSON object on one line of
  standard output. Nothing else is written to standard output.
- The first line the backend writes is `{"hello": {"protocol": 1, "program": "VERSION"}}`.
- End of input ends the backend. An operation that is running finishes first.
- A line that is not a JSON object, or an `op` the backend does not know, gets `{"ok": false, "error": "TEXT"}`.
  The backend then waits for the next request.
- Every `text`, `error` and note is a sentence for a person, ready to show.

## describe

```json
{"op": "describe", "source": null}
```

`source` names what to install: `{"release": "/path/dosplex-VERSION.tar.gz", "signature": null}` for a signed
release (`signature` is a path, or `null` for the file beside the archive), `{"bundle": "/path/bundle",
"manifest": "SHA256"}` for a bundle approved by its manifest digest, or `null` when nothing is to be installed.
The backend verifies the source and remembers it for a later `install`. `describe` changes nothing on the device.

```json
{"ok": true, "describe": {
  "device": {"name": "Steam Deck", "os": "SteamOS 3.10.1"},
  "installed": {"version": "0.1.0-alpha.7", "running": false, "library": true, "autostart": false},
  "source": {"version": "0.1.0-alpha.8", "approved_by": "signature"},
  "action": "update",
  "checks": [{"id": "steam-client", "level": "ok", "text": "Steam client: tested version"}],
  "can_install": true,
  "untested": null,
  "options": {"library": {"available": false, "value": true},
              "autostart": {"available": true, "value": false}},
  "uninstall": {
    "library": {"games": {"deck": 3, "guest": 1}, "absent_disks": []},
    "accounts": [{"user": "guest", "label": "Guest", "home": "/home/guest", "extra": false}],
    "foreign_guest": false,
    "kept_accounts_only": false}}}
```

| Field | Meaning |
|---|---|
| `device` | For display. Either value may be an empty string. |
| `installed` | `null` when DosPlex is not installed. |
| `source` | `null` when the request named none. `approved_by` is `signature` or `manifest`. |
| `action` | `install`, `update` (another version is installed) or `reinstall` (the same version is installed); `null` without a source. |
| `checks` | What `preflight` reports. `level` is `ok`, `warning` or `problem`. |
| `can_install` | `false` when a problem stops the install and no option lifts it. |
| `untested` | `null`, or `{"text": "..."}` when the install goes on only with the person's word (`allow_untested`). |
| `options.library` | The shared game library. `available` is `false` when the install keeps what is there; `value` is then the present state. |
| `options.autostart` | Starting at boot (experimental). `value` is the present state, `false` on a new install. |
| `uninstall` | `null` when there is nothing to uninstall. |
| `uninstall.library` | `null` when the shared game library is off. `games` counts the stored games for each account. A disk in `absent_disks` stops the uninstall until it is connected. |
| `uninstall.accounts` | The accounts DosPlex made and may remove, Guest first. An extra QuadPlex account has `extra` set to `true`. An account that was on the device before DosPlex is never listed. |
| `uninstall.foreign_guest` | Guest exists but was on the device before DosPlex, so it stays. |
| `uninstall.kept_accounts_only` | DosPlex is no longer installed; only accounts from an earlier install remain. |

A source that cannot be verified gives `{"ok": false, "error": "TEXT"}`.

## install

```json
{"op": "install", "options": {"library": true, "autostart": false, "allow_untested": false}}
```

It installs the source of the last `describe`. Without one it answers with an error. An option that is not
available is ignored.

## uninstall

```json
{"op": "uninstall", "options": {"give_games_back": true, "remove_accounts": ["guest"]}}
```

- `give_games_back` has to be `true` when `uninstall.library` is not `null`. The backend refuses otherwise and
  changes nothing.
- `remove_accounts` lists users from `uninstall.accounts`. Each one is removed with its home folder. Every other
  account stays. Any other name is refused.

## While an operation runs

Zero or more progress lines:

```json
{"progress": {"done": 3, "of": 14, "text": "Creating the Guest account"}}
```

Then one final line:

```json
{"ok": true, "result": {"notes": ["Every shared game is back with its account."],
                        "installed": null}}
```

or

```json
{"ok": false, "error": "A game or another program is open in Steam. Close it and run this again. Nothing was changed.",
 "notes": []}
```

`result.installed` has the form of `describe.installed`. After the final line the backend takes the next request.
