# Guide Cody

Runs Terraria servers at home with Docker, one at a time, and lets you switch between saved worlds.
Vanilla and [tModLoader](https://github.com/tModLoader/tModLoader) are separate containers that update independently.

Friends control it from Discord, through a panel with buttons and pop-ups. You can also use the `guidecody` command on
the machine itself.

## Set up

You need a 64-bit Intel or AMD Linux machine. tModLoader does not run on ARM, and big mod lists need several GB of memory.

```sh
git clone https://github.com/sRemorse/GuideCody.git /opt/guide-cody
cd /opt/guide-cody
sudo ./setup.sh
```

The script installs Docker if it is missing, asks for the settings in `.env`, builds the containers and downloads both
servers.

To update Guide Cody itself later, run `sudo guidecody upgrade`. It pulls the main branch, rebuilds, and restarts the bot.
A game in progress keeps running. If the new version doesn't set up, the old one comes back.

Friends connect straight to the game over TCP, which an ordinary web reverse proxy doesn't carry. Forward TCP port 7777
on your router to this machine. If your domain is behind Cloudflare's proxy, give the game a DNS-only record.

## Discord bot

The bot serves one Discord server, and only people with one role in it. To use it elsewhere, host your own copy.

1. In the [Discord developer portal](https://discord.com/developers/applications), create an application. Under **Bot**,
   copy the token. It needs no privileged intents.
2. Under **OAuth2 > URL Generator**, tick `bot` and `applications.commands`, then the permissions View Channels and
   Send Messages. Open the link to add the bot to your server.
3. Turn on Developer Mode in Discord's advanced settings, then right-click your server and the role to copy their IDs.
4. Put the token and both IDs in `.env` as `DISCORD_TOKEN`, `DISCORD_GUILD_ID` and `DISCORD_ROLE_ID`, and run
   `sudo ./setup.sh`.

The bot's activity shows the running world and how many people are playing. Type `/panel` in a channel to post the control
panel. These commands do the same things:

| Command | What it does |
| --- | --- |
| `/status` | What is running, who is online, how to join and when the world was last saved |
| `/health` | CPU, memory, disk space, and the size of the worlds and backups |
| `/start`, `/stop` | Start a saved world, or save and stop. Stopping asks first if people are playing |
| `/save` | Save the running world now |
| `/time` | See the time in the game, or change it to dawn, noon, dusk or midnight |
| `/settle` | Make water settle |
| `/say` | Send a message to everyone in the game, with your name |
| `/kick` | Disconnect a player, who can join again. Owner only |
| `/world create`, `/world list` | Create a world in a pop-up, or browse saved ones |
| `/world delete` | Delete a world after asking, keeping a last backup. Owner only |
| `/world import` | Upload a world made in singleplayer |
| `/password` | Set or clear a world's password in a private pop-up |
| `/mods set`, `/mods list` | Choose a tModLoader world's mods by Workshop ID or link, or list them |
| `/mods copy` | Use the same mods as another world |
| `/mods storage-key` | Magic Storage's admin key, after typing `/msreqop` in the game. Owner only |
| `/backup` | Back up a world. If it is running, it is saved first |
| `/news` | Post crashes and mod updates in this channel. Owner only |
| `/restore`, `/update` | Put a backup back, also of a deleted world, or update one server type. Owner only |

The owner is whoever owns the Discord server, unless `DISCORD_OWNER_ID` says otherwise. The owner needs the role too.

## Command line

| Command | What it does |
| --- | --- |
| `guidecody status` | What is running, who is online and how to join |
| `guidecody health` | CPU, memory and disk space |
| `guidecody worlds` | Every saved world |
| `guidecody create "My World" --size medium --difficulty expert` | New vanilla world |
| `guidecody create "Modded" --type tmodloader` | New tModLoader world |
| `guidecody import < world.zip` | Add a world made in singleplayer; put a name before `<` to rename it |
| `guidecody start my-world` | Start a world and stop any other |
| `guidecody stop` | Save and stop |
| `guidecody save`, `time noon`, `settle`, `say Hello`, `kick Bea` | Act on the running game |
| `guidecody password my-world` | Set or clear the password |
| `guidecody mods modded 2824688072 2824688266` | Replace a world's mods, by Workshop ID or link |
| `guidecody storage-key` | Magic Storage's admin key, after typing `/msreqop` in the game |
| `guidecody backup my-world` / `backups` / `restore` | Back up, list backups, put one back |
| `guidecody delete my-world` | Delete a world. `restore` can bring it back from its last backup |
| `guidecody update vanilla` / `update tmodloader` | Update one server type; add a version to choose it |
| `guidecody upgrade` | Update Guide Cody itself from GitHub |

Starting, stopping and updating refuse to interrupt people who are playing unless you add `--force`.

## Good to know

- **Some mods have world options that a server can't show.** Fargo's Best of Both Worlds, for example, adds them to the
  singleplayer world creation screen. Create the world in your own game with the same mods, then upload its `.wld` and
  `.twld` files with `/world import`. They are in `Documents/My Games/Terraria/tModLoader/Worlds` on Windows and
  `~/.local/share/Terraria/tModLoader/Worlds` on Linux. Put them in a zip if Discord says they are too big. Then set the
  same mods in Guide Cody before the first start.
- **Worlds belong to one server type.** tModLoader follows an older Terraria version than vanilla, so friends need the
  matching game to join.
- **A vanilla server must match the game version.** After a Terraria patch, run `guidecody update vanilla`.
- **Failed updates undo themselves.** If a new version can't start a world, the last working version and the world's
  backup both come back.
- **Mods that don't load stop the start.** tModLoader would otherwise carry on without them.
- **Mods update at every start.** People who join with other versions are offered the server's by tModLoader.
- **Mods can change later, with care.** A removed mod's items and blocks turn into placeholders, and a newly added mod
  usually won't put its ores or structures into land that already exists. The bot warns before changing an existing world.
- **Everything comes back after a reboot.** That includes the bot and whichever world was running.
- **Backups happen at every start, and every two hours while people are online.** The newest five of each kind are kept
  per world in `DATA_DIR/backups`. `BACKUP_HOURS` and `BACKUPS_KEPT` in `.env` change that.
- **Deleting a world keeps its backups.** To free their space too, remove its folder from `DATA_DIR/backups`.

## Security

`.env` and the data folder are ignored by git. World passwords are stored in plain text in the data folder, because the
Terraria server needs them that way.

Only the manager can control Docker, which is as powerful as root. The bot has no Docker access. It asks the manager for
a fixed list of actions over a private network, using a token that `setup.sh` generates. Neither one publishes a port.
The game servers sit on a network of their own, because mods are other people's code.

## Develop

```sh
pip install -r requirements-dev.txt
ruff check . && pytest
```

Terraria is a trademark of Re-Logic. This project isn't affiliated with Re-Logic or the tModLoader team.
