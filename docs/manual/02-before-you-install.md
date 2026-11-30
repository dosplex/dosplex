# Before you install

You need:

- A Steam Machine, or a Steam Deck docked to a TV or monitor.
- Two controllers and two Steam accounts. Each person plays their own games.
- An administrator password. The `deck` user has none by default: in Desktop mode, run `passwd`.

The install writes only under `/opt/dosplex` and `/var/lib/dosplex`. It does not touch `/usr`, the read-only system or the display manager. It creates a `guest` account for the second player.

> [!NOTE]
> Nothing runs at boot unless you turn on starting at boot, which is experimental. A restart brings back plain SteamOS.

> [!WARNING]
> DosPlex is early software and can contain bugs. You test it at your own risk. Be careful with games that use anti-cheat: see [Limits of the alpha](15-limits-of-the-alpha.md#games-with-anti-cheat).

The shared game library is on after a new install. To leave it off, see [The shared game library](18-the-shared-game-library.md#opt-out).

More: [the installation guide](../steamos-installation.md#what-you-need).
