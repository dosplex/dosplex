# Experimental

Starting at boot, four players on one screen and the menu from other gamepads are experimental. They have run on few machines, and a mistake is hard to undo. Starting at boot is off after an install and needs `--experimental` to turn on. `dosplex status` shows whether it is on.

Every command starts with `sudo /opt/dosplex/bin/dosplex`.

## Starting at boot

The machine starts DosPlex by itself with Main alone on the full screen. No controller is needed. If DosPlex cannot start, you get plain SteamOS.

Turn it on with `autostart on --experimental` and off with `autostart off`.

## Four players on one screen (QuadPlex)

`dosplex start --quadplex` shows four Steam sessions, one in each quarter of the screen: Main and Guest on top, and two more accounts below. It is off unless you ask for it. `dosplex stop` and a normal `dosplex start` bring back the two-player screen.

Each of the four players has their own menu. Player 3 and Player 4 open it like Guest does, with the same rules and their own name in the title. Main can take the menu over from anyone, and Main's own controls always open Main's menu.

- **Controllers.** **Devices** offers **Main**, **Guest**, **Player 3**, **Player 4** and **Unassigned** on each controller's row. Each player can also **Claim** and **Release**, as in a two-player start. A controller reaches only its own player's Steam.
- Keyboard and mouse. They follow the pointer: keys go to the quarter the pointer is in. Main can give one to a single player on **Devices**.
- Sound. Every player has their own output and microphone, and **Full mix** and **Positioned stereo mix** share speakers between up to four players. **Use own output** and **Join shared speakers** work in each player's menu.
- **Layout.** **Session** has **Quad**, **Main**, **Guest**, **Player 3** and **Player 4** full screen. A full screen for one player pauses the other three, and **Quad** wakes them. **Side by side** and **Top / bottom** show Main and Guest as in a normal start, and Player 3 and Player 4 wait in Standby until Main chooses **Quad** again.
- **Reset.** **Reset all sides** restarts all four Steams.

The two extra accounts are created like Guest's the first time you start it.

Not done or not tried yet:

- Signing in with a real Steam account on the third and fourth side, and playing a game there.
- A docked Steam Deck, and a Steam Machine.
- Giving a keyboard or a mouse to one player on a real device.
- Removing the extra accounts with `uninstall --remove-guest`.
- The picture of a player with the full screen fits again only when a menu opens or Steam changes its size.

DosPlex remembers these accounts after an uninstall that kept them. A later install adopts them as its own, and `dosplex uninstall --remove-extra-accounts` removes them and keeps Guest. In a terminal, a plain uninstall asks which accounts to remove: keep them all, remove the extra ones, remove them all, or choose for each.

## The four accounts

Account names come from `/etc/dosplex/players.conf`. Without the file, or for a key it does not set, the defaults apply.

```
# seat order: top left, top right, bottom left, bottom right
main    = deck
guest   = guest
player3 = guest2
player4 = guest3
```

Main is never created: it must exist. The others are created when missing. Run `dosplex players` to see the four seats and which accounts exist. `dosplex players set player3=NAME` checks and changes the file while DosPlex is not running. DosPlex will not start with a different Main or Guest than the install was made for: uninstall and install again, or set the old name back.

## The menu from other gamepads

A DualShock 4, DualSense, Xbox or Switch Pro controller opens the menu with the Steam Controller chord. The D-pad or left stick moves, the bottom button selects and the right button goes back or closes. A pad drives only a menu it opened. The warning in [The menu](05-the-menu.md) applies.

To turn it off, run `sudo touch /var/lib/dosplex/gamepad-menu-off` and restart DosPlex. Delete the file and restart to turn it on again.
