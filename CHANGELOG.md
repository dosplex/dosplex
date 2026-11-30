# Changelog

What changed in each release of DosPlex, newest first. Versions follow `MAJOR.MINOR.PATCH`, with `-alpha.N`
while a release is an alpha.

## 0.1.0-alpha.8

### Fixed

- After the desktop inside DosPlex had been opened once, SteamOS's own Desktop mode showed no desktop icons any more,
  "Return to Gaming Mode" included. The desktop inside DosPlex wrote its state into the same place as SteamOS's
  desktop and replaced its current activity. It now keeps its own state, and an install or update puts the setting
  right.
- With more than one Steam account on the device, DosPlex counted as in Steam's library when any of them had the
  entry, and the account that is signed in could be left without it. Only the signed-in account counts now, and
  `status` says when only another account has the entry.
- Starting and turning off DosPlex a few times in a row (most easily from Desktop mode) could make SteamOS reinstall
  the main player's Steam client and ask Steam's first-run questions again. SteamOS counts a Steam session shorter
  than a minute as a failed start and repairs Steam after three, and DosPlex ends such sessions on purpose. It now
  clears those marks.
- A player who asked for their menu while another player's was open saw nothing, and took the controller or the chord
  for broken. They now see a short note on their own part of the screen, "Main's menu is open", for three seconds.
- The FPS counter a player left on was marked in the menu after a restart but not shown until a button was pressed. It
  now comes back with the setting.
- `preflight` and the install now refuse, with the folder named and the way out, when a player's home folder is open
  to other accounts, is not owned by its account, or is a link. Before, the start failed after the switch to Gaming
  mode with "side home must be private and owned by its user".
- The shared game library only uses a library folder that belongs to the account that lists it.
- A Steam Controller connected over Bluetooth stayed a keyboard and mouse. It now goes to its player's Steam like a
  gamepad and opens the menu with the chord.
- A Steam Controller receiver plugged in after the start was not used until DosPlex was started again. It is now
  taken in while DosPlex runs.
- A controller moved to the other player could take more than a minute to answer: its access was taken back right
  after it was given. A controller that Steam has not opened yet is announced to Steam again instead of waiting a
  minute.
- After a player's Steam restarted, only one of that player's gamepads reached it again. Every one does now.
- The power button of a Steam Deck did nothing while DosPlex ran. A short press now puts the machine to sleep; a
  press held one second opens Main's menu on Session.
- Turn off, Restart and Shut down waited twice for a Steam that does not quit (one still on its sign-in page).
- Opening DosPlex a second time while it starts showed an error. It now says that DosPlex is already starting.
- A controller that DosPlex gave to Main by its own first guess now goes to the second player when it wakes while
  they have none.
- Only the players' accounts can show windows in DosPlex; the old path for a separate menu program is gone.
- The shared game library is on after a new install, is no longer marked experimental, and `dosplex library on` no
  longer needs `--experimental`. An install over an install keeps it as it was. It has its own chapter in the manual,
  which says how to opt out: untick it in the installer window, `dosplex install --no-library`, or
  `dosplex library off` afterwards.
- On the **Audio** page of Guest's menu, the D-pad skipped **Use own output** and **Join shared speakers** on its way
  up from the device list. A player with only a controller can now leave and join the shared speakers.
- A long press of the power button on a Steam Deck opens Main's menu with the focus on **Session**. It stayed on
  **Display**.
- After a QuadPlex session, a normal start of two players routed none of the receiver's controllers. A controller
  saved for Player 3 or Player 4 is now unassigned in a start of two players, and either player can claim it. It keeps
  its player for the next QuadPlex.

### Added

- A "Return to Gaming Mode" entry in the application menu of Desktop mode, written by the install beside "DosPlex
  Setup" when SteamOS has its own Return to Gaming Mode shortcut, which sits on the desktop as an icon only.
- A visual installer and uninstaller for Desktop mode (`dosplex-setup`). It welcomes you, says what to expect from an
  alpha, asks the same questions as the terminal commands and shows the progress, and can start DosPlex when it is done. The terminal commands stay.
- Opened from the main player's desktop inside DosPlex, the visual installer offers to open again by itself in
  SteamOS's Desktop mode, for an hour. "Turn DosPlex off and continue" turns DosPlex off, switches SteamOS to Desktop
  mode and opens the installer again there. A DosPlex that cannot do that yet leaves you the two steps by hand.
- `dosplex stop --to-desktop` (and `dosplex control stop --to-desktop`) ends the stop by switching SteamOS to Desktop
  mode, whatever mode DosPlex started from.
- `dosplex uninstall` asks in a terminal which of the accounts DosPlex made to remove: keep them all (the default),
  remove the extra QuadPlex accounts and keep Guest, remove them all, or choose for each account. Each removal still
  asks you to type the home path. `--remove-extra-accounts` removes only the extra accounts and keeps Guest.
- The extra QuadPlex accounts stay known to DosPlex after an uninstall that kept them: a later install adopts them
  as its own and an uninstall can still remove them.
- `dosplex uninstall` works while the shared game library is on. It asks, gives every shared game back to its
  account, checks that all of them arrived and then removes DosPlex, in one command. `--give-games-back` answers the
  question in advance. It stops with nothing removed when a library disk is not connected, a game is open, or a game
  cannot be given back.
- QuadPlex (experimental): `dosplex start --quadplex` shows four players, one in each quarter of the screen. The
  account names of all players are set in `/etc/dosplex/players.conf` (`dosplex players`).
  Main's menu switches between Quad and the two-player Side by side and Top / bottom while it runs; the other
  two players wait in Standby meanwhile.
- Player 3 and Player 4 of QuadPlex have their own menu, their own controllers and their own sound. **Devices**
  offers Main, Guest, Player 3, Player 4 and Unassigned, with claim and release for each player. **Session** has a full
  screen for each player and **Reset all sides**. **Full mix** and **Positioned stereo mix** share speakers between up
  to four players. Main's controls always open Main's menu, also over another player's full screen. Signing in with a
  real account on the third and fourth side, and a game there, have not been tried.
- A gamepad's own sound card (a DualShock or DualSense on USB) follows the gamepad's owner: the owner hears through
  it, and the other player is kept off it. It also serves as the owner's microphone when they have none.
- The visual installer: after an install there is **DosPlex Setup** in the application menu, and a release comes with
  a launcher file, `install-dosplex.desktop`. Put it in the folder with the archive and its signature, switch to
  Desktop mode and double-click it to install DosPlex in a window.
- The manual warns that DosPlex is early software and that games with anti-cheat have not been tried.

## 0.1.0-alpha.7

### Fixed

- A gamepad that was plugged in while Main's controller was in use could be given to Main instead of the second
  player. The moment a controller arrives can hold up the others for an instant; a controller now counts as its
  player's for a short while after it was last seen awake.

### Added

- A hint for the menu. A player who has not opened the DosPlex menu yet sees a small card ten seconds after their
  side starts: a controller with the two buttons of the chord lit, and the keyboard's keys. It goes away by itself,
  and it is not shown again to a player who has opened the menu with the chord once.

- Restart and Shut Down in Steam's own power menu work for the main player: they restart and shut down the machine,
  and after a restart you are in plain SteamOS. Before, they did nothing inside DosPlex, and a person who could not
  open the DosPlex menu had no way out. Both sides show that Steam is closing. The second player's Steam still
  cannot restart or shut down the machine.

### Changed

- **Forget** on the **Devices** page also drops a Steam Controller that is asleep, not only a gamepad that is off.
  A forgotten controller comes back as a new one when you turn it on.
- **Help** in the menu is a cheat sheet of three pages with pictures: the menu, controllers and the screen, sound and
  power. It holds only what you need while DosPlex runs. The manual is in the repository and on the website.
- The install ends with "You can start DosPlex:" and the ways to do it, and says nothing else.
- **Devices** lists the controllers that are connected first, then the ones DosPlex knows that are asleep or off.
  The empty slots of a Steam Controller receiver are no longer listed: a slot gets its row when a controller wakes
  on it.

## 0.1.0-alpha.6

### Fixed

- After a new install on a machine with a Steam Controller receiver, a controller could not be given to Guest: its
  row said "Transfer failed; controls returned". The empty slots of the receiver counted as sleeping controllers
  that Main was waiting for, and nothing was allowed to leave Main. A controller now moves at once when Main keeps
  another controller that is awake.
- A stop or an uninstall typed in a terminal looked hung: both halves said "Waiting for Steam..." while Steam was
  being closed. The screen now says "Closing Steam on both sides, then returning to SteamOS…".
- The line that asks to keep a controller move showed an empty box instead of its arrow on a Steam Deck. It is
  written in words now.

### Changed

- The name is written DosPlex: in the menu, the messages, the manual and the documents. Commands, paths and file
  names stay lowercase (`dosplex`). An update from 0.1.0-alpha.5 keeps the entry in Steam's library, which Steam
  goes on listing under the name it was added with.
- Controllers find their player by themselves. The first controller you wake is Main's. While the second player is
  on the screen and has no controller that is awake, the next one is theirs; on a Steam Deck the built-in controls
  are Main's, so the first other controller is the second player's. What you choose under **Devices** is remembered
  and always wins. An empty slot of a Steam Controller receiver belongs to nobody until a controller wakes on it.
- A Steam Deck with a Steam Controller receiver plugged in uses it without any option at the start.
- While a side starts, it shows "Starting Steam…" with a progress bar. A new account's first start takes a few
  minutes and the screen says so.
- `install` no longer starts DosPlex by itself. Add `--start` to start it right after the install; `--no-start` is
  still accepted and does nothing. The last lines of the install say how to start it: from Steam's library, from
  the DosPlex icon on the desktop, or in a terminal.
- The entry in Steam's library has the DosPlex icon, and the same launcher is put on the main user's desktop
  (`~/Desktop/DosPlex.desktop`) when that folder exists. `entry off` and `uninstall` remove it.
- The precheck inside `install` prints one line for the checks that passed and the whole line only for a check that
  did not. `preflight` still prints every check.

## 0.1.0-alpha.5

The first public release. An alpha for SteamOS on a Steam Deck and a Steam Machine. (0.1.0-alpha.1 to 0.1.0-alpha.4
were built and signed, and not published.)

### What is in it

- Two players on one screen, each with their own Steam account, library, saves, controllers and sound.
- Layouts: side by side, one above the other, Main alone, Guest alone. Picture sizes per player: Native (the
  default), 1:1, 4:3 and 16:9.
- A menu for each player, driven with a controller: layout, picture size, devices, sound, session.
- Desktop mode for each side.
- Install, update, roll back and uninstall from a signed release, with the `dosplex` program.
- Start from Steam's library with a controller; the installer adds DosPlex to the library by itself while Steam is running. Nothing runs at boot; a restart brings stock SteamOS back.
- **Turn off DosPlex**, Sleep, Restart and Shut down from Main's menu.
- **Help** in the menu opens the manual.
- Nothing is sent from your machine: no account, no telemetry, no analytics, and no feedback form in this release.

### Experimental, off unless you turn it on

- The shared game library (`dosplex library on --experimental`).
- Starting at boot (`dosplex autostart on --experimental`).

### Experimental, on unless you turn it off

- The menu from other gamepads: a DualShock 4, a DualSense, an Xbox or a Switch Pro controller opens and drives its
  player's menu with the same chord. That player's side is paused while the menu is open because of it.
  `sudo touch /var/lib/dosplex/gamepad-menu-off` and a restart of DosPlex switch it off.

### Known limits

- Steam's own pages for Wi-Fi, power, updates and storage do not work inside a side.
- No HDR, no VRR, no refresh rate per side.
- With two players on the screen the machine does not go to sleep by itself: choose Sleep in Main's menu or press
  the power button. Sleep in Guest's own Steam menu does not work. A session that was in Standby for more than
  an hour asks for sleep when it comes back: Guest's part of the screen then stays black until Reset my side,
  and Main's puts the machine to sleep.
- A Steam Controller, the Steam Deck's own controls and a keyboard open the menu without side effects. Other
  gamepads open it experimentally (see above). The 2015 Steam Controller with its dongle is not supported.
- DosPlex switches on Steam's setting "Enable Native Resolution on External Displays" for each account's Steam, once.
  Newer Steam clients need it for a picture size above 1920x1200 pixels; a side that was just created gets it at its
  second start.
- The two players are kept apart in ordinary use, not against a player who sets out to cross the line.
  [The limitations page](docs/limitations.md) says exactly what is open.
- [Limits of the alpha](docs/manual/15-limits-of-the-alpha.md) has the full list for users.
