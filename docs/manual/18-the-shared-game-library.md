# The shared game library

The shared game library keeps one copy of an installed game on the disk. Both players see it in their own library and play that copy. Each still needs to own the game. Games move into the store at the next start of DosPlex.

Every command starts with `sudo /opt/dosplex/bin/dosplex`.

> [!WARNING]
> It moves your installed games. A fault can make Steam ask to download a game again.

It is on after a new install. An install over an existing install keeps what was there: on stays on, off stays off.

## Opt out

You can leave it off, or turn it off later, in three ways.

- In the installer window, untick the shared game library before you choose Install.
- In a terminal, add `--no-library` to the install command.
- After the install, run `library off`. Every game goes back to the player who shared it, at the next restart or start of DosPlex. `library status` shows on, leaving or off.

## Why you might turn it off

It is the one place where the two accounts share files. That makes it the place where the separation between the players is weakest. These defects are open:

- A program in a player's account can redirect a library that is being put in place.
- A game on an SD card or USB drive that arrives while Steam runs can be played before Steam checks its files.
- A file list that one account forges can remove the other player's copy of a game.

There may be effects nobody has seen yet.

## Commands

| You want to | Run |
|---|---|
| Turn it on | `library on` |
| See what it holds | `library status` |
| Turn it off | `library off` |
| Share one game | `library share APPID` |
| Eject a card with shared games | `library eject MOUNT` |
| Forget a disk that is gone | `library forget DISK` |

- `library on` needs no `--experimental`; the flag is still accepted and does nothing.
- `library on` moves nothing yet. Games move at the next start of DosPlex.
- `dosplex uninstall` works while the library is on. It asks, gives every shared game back, checks that all of them arrived, then removes DosPlex. `uninstall --give-games-back` answers the question in advance. It stops without removing anything when a library disk is not connected, a game is open, or a game cannot be given back. Use `library off` to turn the library off without uninstalling.
- Close games on an SD card or USB drive before you remove it.
- `library auto on` shares new games by themselves; `auto off` leaves it to you.

More: [the installation guide](../steamos-installation.md#shared-game-library).
