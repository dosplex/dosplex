# Update, roll back, uninstall

Every command needs `sudo`.

| You want to | Run |
|---|---|
| Update | `sudo /opt/dosplex/bin/dosplex update` |
| Roll back | `sudo /opt/dosplex/bin/dosplex rollback` |
| Uninstall | `sudo /opt/dosplex/bin/dosplex uninstall` |

In Desktop mode, DosPlex Setup in the application menu does the same uninstall in a window: it describes the shared games and the accounts, asks, and runs the same steps.

## Update

It finds a newer signed release, checks it and installs it. The release it replaces is kept. A running DosPlex restarts on the new release. Add `--no-restart` to stay on the current one until you stop and start DosPlex.

## Roll back

Nothing is downloaded. It switches back to the kept release and restarts DosPlex if it was running. A second rollback goes forward again. It refuses if the kept release was changed or your SteamOS version is not in its tested set.

## Uninstall

It stops DosPlex, removes the boot-start unit if you turned it on, undoes the install and removes `/opt/dosplex`.

> [!WARNING]
> The `guest` account and its files stay unless you say otherwise, because they hold the second player's library and saves. In a terminal, uninstall asks which accounts DosPlex made you want to remove. Press Enter to keep them all, pick one of the numbered choices, or choose account by account. `sudo /opt/dosplex/bin/dosplex uninstall --remove-guest` removes Guest and the extra QuadPlex accounts without the question. `--remove-extra-accounts` removes only the extra ones and keeps Guest. Each removal asks you to type the account's home path first.

- After a plain uninstall the program is gone. Take it out of the release archive as at install, then run `sudo ./dosplex-VERSION/dosplex uninstall --remove-guest` (or `--remove-extra-accounts`, or run it without a flag in a terminal to be asked). DosPlex remembers the accounts it made, also the extra QuadPlex ones.
- DosPlex never removes a guest account that was already there, and never touches Main's files.
- It stops with `Guest still has running processes`? If Guest's account keeps running after sign-out, run `sudo loginctl disable-linger guest`. Then `sudo /opt/dosplex/bin/dosplex repair` finishes the uninstall and keeps Guest.
- At the end it lists what is left. Remove the DosPlex shortcut in Steam's library yourself.
- A new install turns the shared library on (see [The shared game library](18-the-shared-game-library.md) for how to leave it off). Uninstall asks first: it gives every shared game back to its account, checks that all of them arrived, then removes DosPlex. DosPlex and Steam close for a moment while the games move, so close your games first. `sudo /opt/dosplex/bin/dosplex uninstall --give-games-back` answers the question in advance. Nothing is removed when a library disk is not connected, a game is open, or a game cannot be given back. Then DosPlex stays installed and `library status` shows why. Its folder `/home/dosplex-library` stays: delete it when you have what you want from `conflicts`.

More: [the installation guide](../steamos-installation.md#uninstall).
