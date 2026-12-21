# RookieLedger v0.11.0

- Whenever you fish, alone or in a group, the addon notes each cast in its log: where you stood, your Fishing skill,
  your pole and its lure, the hour, your buffs, and what you caught or whether the fish got away. The sync app sends
  it with the rest. Nothing changes in game yet: these notes are how fishing spots and catch rates will come to the
  site, once there are enough of them.
- A catch made while a mining, herb or skinning cast was still waiting for its window could be counted as a vein. It
  no longer is.
- The map draws every zone from its own map, Gilneas included, without blurred land between zones, and names the
  zone under the pointer more reliably. Zéphras has a map of its own, opened from its airship docks. Veins found at
  one spot show as one pin.
- For who runs a site of their own: the upload service finds the log's lines older than 90 days by an index,
  where it read the whole log at every upload. The index is made when the service starts.
- Until version 1.0, RookieLedger is a beta: things can still change between versions.

# RookieLedger v0.10.1

- Some monsters showed `0x · you 1x` in their tooltip and hid your own loot: the site held only quest items for
  them. They now show your own figures, headed `you 1x`, with all players' quest items.
- `/ledger` says `1 corpse looted`, not `1 corpses looted`.
- The sync app for Windows writes to its log why it stopped, when it fails, and why a saved file waits to be sent.
  In *Advanced settings*, the *Log* row has an *Open the folder…* button that shows the log in Explorer, also for
  the Microsoft Store version: send it along when you report a problem.
- `--uninstall` also removes the app's emptied folder.
- Until version 1.0, RookieLedger is a beta: things can still change between versions.

# RookieLedger v0.10.0

- With the sync app, a monster's tooltip shows what all players' corpses of that kind held, not only yours: the
  heading gives how many corpses the figures are made of, then your own part (`1240x · you 12x`). A monster nobody
  else has uploaded yet shows your own figures, headed `you 12x`. In the AddOns options you can keep to your own
  figures.
- The sync app asks the site for those figures every 6 hours and after each upload, and writes them into the game,
  in an addon folder of their own beside RookieLedger: `RookieLedger_Data`. The game reads them at login or
  `/reload`. Its window has a *Players' figures* row with a switch, and `--figures off` does the same; off, or with
  `--uninstall`, the folder is removed.
- A rate under 1 % has a decimal, so that a rare drop no longer reads 0 %.
- For who runs a site of their own: the read API gives every monster's loot in one document, `/v1/loot`, which the
  sync app asks for. A site older than v0.10.0 answers 404, and its members see their own figures. The upload
  service keeps SQLite's temporary data in memory, so that it works with a read-only filesystem without a writable
  `/tmp`, and answers 500 when the database fails, where the connection dropped.
- Until version 1.0, RookieLedger is a beta: things can still change between versions.

# RookieLedger v0.9.0

- Corpses you loot in a group now count, in a party under group loot, in the open world and in dungeons. A corpse
  counts for the member who takes its coin, so nothing is counted twice when several of you use the addon. The items
  the group rolls for count too, as they show in the corpse while the roll lasts.
- In a group, a corpse without coin does not count: most beasts carry none. Alone, they count as before.
- Under the other loot methods and in raids nothing counts yet. The notes on group loot go on, for those.
- The monster tooltip and `/ledger` add up the corpses looted alone and in a group.
- The sync app for Windows has all its settings in its window. *Start with Windows* is a switch below *Check for new
  data*, and the new *Advanced settings* button opens *Show details (debug)*, the place of the log, and the address of
  the site to upload to, for who uses a site of their own: left empty, it is the RookieLedger site. The right-click
  menu of the icon keeps *Show* or *Hide*, and *Quit*.
- When the sync app is pointed to another site, in its window or with `--url`, it sends your data there at once,
  not only after your next game session. An address that answers but is not a RookieLedger server is shown as such,
  where it showed as reachable.
- `--url` reads an address as the window does: a name such as `example.org` is enough, and only `https://` is
  taken, but for a site on the same computer. The sync app no longer follows a site that redirects it to plain
  `http://` elsewhere.
- For who runs a site of their own: the record keeps the corpses looted in a group apart (`w`), and the read API
  adds them to the others and tells how many there are (`group_corpses`). A site older than v0.9.0 leaves them out,
  and takes them at the next upload once it is updated.
- Until version 1.0, RookieLedger is a beta: things can still change between versions.
