# Guide Cody

[![CI](https://github.com/sRemorse/GuideCody/actions/workflows/ci.yml/badge.svg)](https://github.com/sRemorse/GuideCody/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Host a Terraria server at home and let your friends run it from Discord. Guide Cody keeps all your vanilla and
[tModLoader](https://github.com/tModLoader/tModLoader) worlds on one Linux machine and starts whichever one you want to
play, using Docker.

![The control panel in Discord, showing a running world, how to join and who is online](docs/panel.png)

> [!IMPORTANT]
> **Only one Terraria server runs at a time, on one address and one port.** You can save as many worlds as you like, but
> starting one stops the other. See [Limits](#limits).

**Contents:** [Features](#features) · [Limits](#limits) · [Install](#install) · [Discord bot](#discord-bot) ·
[Your first world](#your-first-world) · [Discord commands](#discord-commands) · [Command line](#command-line) ·
[Mods](#mods) · [Backups](#backups) · [Updates](#updates) · [Settings](#settings) ·
[Troubleshooting](#troubleshooting) · [How it works](#how-it-works) · [Uninstall](#uninstall)

## Features

- **Run it from Discord.** A control panel, commands and pop-ups to create, start, stop and back up worlds.
- **Vanilla and modded.** Each world is one or the other, and the two servers update separately.
- **Mods by Workshop ID or link.** Guide Cody downloads them, and updates them each time the world starts.
- **Bring your own worlds.** Upload one you made in singleplayer.
- **Automatic backups.** One at every start, and one every two hours while people are online.
- **Careful with players.** Nobody gets cut off by accident: stopping asks first if someone is playing.
- **Undoes failed updates.** If a new server version can't start your world, the old version and the backup come back.
- **Crash posts.** The bot can tell a channel when the server goes down, comes back, or has updated mods.

## Limits

- **One running server per machine.** Vanilla and tModLoader use the same port, and a second copy of Guide Cody on the
  same machine would clash with the first.
- **One Discord server per bot.** Only people with one role in that server can use it. To use Guide Cody elsewhere, host
  your own copy.
- **64-bit Intel or AMD only.** tModLoader doesn't run on ARM, so a Raspberry Pi won't work.

## Install

You need:

- A 64-bit Intel or AMD Linux machine where you have root. It has been used on Ubuntu, including in a Proxmox container.
- About 1 GB of free memory for a vanilla world. Big mod lists need several GB.
- `git` and `curl`. The script installs Docker if it is missing. On a system without `apt`, install Docker Compose v2
  and buildx yourself first.

### 1. Get it running

```sh
sudo git clone https://github.com/sRemorse/GuideCody.git /opt/guide-cody
cd /opt/guide-cody
sudo ./setup.sh
```

The script asks for the address and port your friends will use, saves them in `.env`, builds the containers and
downloads both servers. You can safely run it again.

### 2. Let friends connect

Forward **TCP port 7777** on your router to this machine. Friends then join with your public IP address, or a domain
that points to it.

- This puts the game on the internet, so give your worlds a password.
- The game isn't a website, so an ordinary web reverse proxy can't carry it. With Cloudflare, use a DNS-only record.

## Discord bot

The bot is optional. Without it, use the [command line](#command-line).

1. In the [Discord developer portal](https://discord.com/developers/applications), create an application. Under **Bot**,
   copy the token. It needs no privileged intents.
2. Under **OAuth2 > URL Generator**, tick `bot` and `applications.commands`, then the permissions **View Channels** and
   **Send Messages**. Open the link to add the bot to your server.
3. In Discord, turn on **Developer Mode** in the advanced settings. Then right-click your server, and the role that may
   use the bot, to copy their IDs.
4. Put all three in `/opt/guide-cody/.env`:

   ```sh
   DISCORD_TOKEN=your-token
   DISCORD_GUILD_ID=your-server-id
   DISCORD_ROLE_ID=your-role-id
   ```

5. Run `sudo ./setup.sh` again.

Anyone with the token can control your bot, so never share it or commit it.

## Your first world

1. Type `/panel` in the channel where you want the control panel. It updates every minute.
2. Press **New world**, then choose a name, server type, size and difficulty.
3. For a tModLoader world, [set its mods](#mods) before the first start, so their ores and structures are generated.
4. Set a password with `/password`.
5. Start it. The first start builds the world, so it takes longer.

`/status` shows the address, the port and who is online.

<img src="docs/new-world.png" alt="The New world pop-up, with name, type, size and difficulty" width="320">

## Discord commands

**Playing**

| Command | What it does |
| --- | --- |
| `/panel` | Post the control panel in this channel |
| `/status` | What is running, who is online, how to join, and when the world was last saved |
| `/start`, `/stop` | Start a world, or save and stop the running one |
| `/save` | Save the running world now |
| `/time` | See the time in the game, or change it to dawn, noon, dusk or midnight |
| `/settle` | Make water settle |
| `/say` | Send a message to everyone in the game, with your name |
| `/health` | CPU, memory, disk space, and the size of the worlds and backups |

**Worlds and mods**

| Command | What it does |
| --- | --- |
| `/world create`, `/world list` | Create a world, or browse the saved ones |
| `/world import` | Upload a world made in singleplayer |
| `/password` | Set or clear a world's password |
| `/backup` | Back up a world. If it is running, it is saved first |
| `/mods set`, `/mods list` | Choose a world's mods, or list them with links |
| `/mods copy` | Use the same mods as another world |

**Owner only**

| Command | What it does |
| --- | --- |
| `/kick` | Disconnect a player, who can join again |
| `/restore` | Put a backup back, also of a deleted world |
| `/world delete` | Delete a world, keeping a last backup |
| `/update` | Update the vanilla or tModLoader server |
| `/news` | Post crashes and mod updates in this channel |
| `/mods storage-key` | Show Magic Storage's admin key, after typing `/msreqop` in the game |

The owner is whoever owns the Discord server, unless you set `DISCORD_OWNER_ID`. The owner needs the role too.

## Command line

Run these on the machine itself, as root. `guidecody` alone lists every command.

| Command | What it does |
| --- | --- |
| `guidecody status` | What is running, who is online and how to join |
| `guidecody health` | CPU, memory and disk space |
| `guidecody worlds` | Every saved world |
| `guidecody create "My World" --size medium --difficulty expert` | Create a vanilla world |
| `guidecody create "Modded" --type tmodloader` | Create a tModLoader world |
| `guidecody import < world.zip` | Add a world made in singleplayer. Put a name before `<` to rename it |
| `guidecody start my-world` | Start a world, stopping any other |
| `guidecody stop` | Save and stop |
| `guidecody save` | Save the running world now |
| `guidecody time noon` | Change the time in the game. Leave out `noon` to only see it |
| `guidecody settle` | Make water settle |
| `guidecody say Hello` | Send a message to everyone in the game |
| `guidecody kick "Player Name"` | Disconnect a player |
| `guidecody password my-world` | Set or clear a world's password |
| `guidecody mods modded 2824688072 2824688266` | Replace a world's mods. Leave out the IDs to list them |
| `guidecody storage-key` | Show Magic Storage's admin key |
| `guidecody backup my-world` | Back up a world |
| `guidecody backups my-world` | List a world's backups |
| `guidecody restore my-world` | Put the newest backup back. Add a backup's name to choose another |
| `guidecody delete my-world` | Delete a world, keeping a last backup |
| `guidecody update vanilla` | Update a server, `vanilla` or `tmodloader`. Add a version to choose it |
| `guidecody upgrade` | Update Guide Cody itself |

Starting, stopping and updating refuse to interrupt players unless you add `--force`.

## Mods

A mod's Workshop ID is the number at the end of its Steam Workshop link. Give `/mods set` the IDs or the links.

- **Add required mods too.** If one is missing, the list isn't saved, and the bot names what to add.
- **Friends need tModLoader**, which is free on Steam for anyone who owns Terraria. When they join with missing or
  different mods, it offers them the server's.
- **Change mods with care.** Removing a mod turns its items and blocks into placeholders. A new mod usually won't add
  its ores or structures to land that already exists. The bot warns you before changing a world that has been played.

### Bring a world from singleplayer

This is also the way to use mods with options on the world creation screen, such as Fargo's Best of Both Worlds, because
a server can't show those.

1. Create the world in your own game, with the same mods.
2. Upload its files with `/world import`. A vanilla world has a `.wld` file. A modded one has a `.twld` file as well.
3. Set the same mods with `/mods set` before the first start.

tModLoader keeps its worlds here:

- **Windows:** `Documents/My Games/Terraria/tModLoader/Worlds`
- **Linux:** `~/.local/share/Terraria/tModLoader/Worlds`

If Discord says the files are too big, put them in a zip.

## Backups

Guide Cody backs a world up at every start, before it is deleted, and every two hours while people are online. It keeps
the newest five automatic ones and the newest five others for each world.

- They are in `DATA_DIR/backups`, on the same disk as the worlds. Copy them to another machine if you'd hate to lose
  them.
- Stop a world before restoring it.
- Deleting a world keeps its backups. To free their space, remove its folder from `DATA_DIR/backups`.

## Updates

| To update | Do this |
| --- | --- |
| Mods | Nothing. They update each time the world starts |
| The Terraria or tModLoader server | `/update` in Discord, or `guidecody update` |
| Guide Cody | `sudo guidecody upgrade` |

Upgrading Guide Cody leaves a running game alone and restarts the bot. If the new version doesn't set up, the old one
comes back.

## Settings

Settings are in `.env`. After changing any, run `sudo ./setup.sh` again.

| Setting | Default | What it is |
| --- | --- | --- |
| `DATA_DIR` | `./data` | Where worlds, backups, mods and servers are stored |
| `GAME_PORT` | `7777` | TCP port friends connect to |
| `PUBLIC_ADDRESS` | | Address shown in the status |
| `MAX_PLAYERS` | `8` | Player limit for new worlds |
| `BACKUPS_KEPT` | `5` | Backups kept per world, counted separately for automatic ones |
| `BACKUP_HOURS` | `2` | Hours between automatic backups. `0` turns them off |
| `START_TIMEOUT` | `900` | Seconds to wait for a server to start |
| `PUID`, `PGID` | `1000` | User and group the game servers run as |
| `DISCORD_TOKEN` | | The bot's token. Leave it empty to run without the bot |
| `DISCORD_GUILD_ID` | | The Discord server the bot works in |
| `DISCORD_ROLE_ID` | | The role that may use the bot |
| `DISCORD_OWNER_ID` | | Who may use the owner-only commands, if not the Discord server's owner |
| `MANAGER_TOKEN` | | Shared secret for the bot. `setup.sh` fills it in |

Stop the running world before changing `GAME_PORT`, `DATA_DIR`, `PUID` or `PGID`. To change `DATA_DIR`, also move the
old folder's contents to the new place yourself before running `setup.sh`.

## Troubleshooting

| Problem | Try this |
| --- | --- |
| Friends can't connect | Check that TCP port 7777 is forwarded, and that the address leads to your home and not to a web proxy |
| The game says the versions differ | Update the server. Vanilla and tModLoader follow different Terraria versions, so also check that they opened the right game |
| A modded world won't start | Read the bot's answer, which names the mods that didn't load. They may not support your tModLoader version yet |
| The bot's commands don't show up | Restart Discord, and check the IDs in `.env` |
| The bot says you don't have the role | Give yourself the role too. Owning the server isn't enough |
| Something else | Run `docker logs` with `guide-cody-bot`, `guide-cody-service`, `guide-cody-vanilla` or `guide-cody-tmodloader` |

## How it works

| Container | What it does |
| --- | --- |
| `guide-cody-vanilla`, `guide-cody-tmodloader` | The game servers. Only one runs at a time |
| `guide-cody-service` | The manager. It starts and stops the servers, and handles worlds, mods and backups |
| `guide-cody-bot` | The Discord bot. It asks the manager to do things |

The containers start again after a reboot, including the world that was running.

### Security

- `.env` and the data folder are ignored by git.
- World passwords are stored in plain text in the data folder, because the Terraria server needs them that way.
- Only the manager can control Docker, which is as powerful as root. The bot can only ask it for a fixed list of
  actions, over a private network and with a secret token. Neither publishes a port.
- The game servers run without root and on a network of their own, because mods are other people's code.

## Uninstall

This removes the containers and the command, and leaves your worlds and backups in the data folder:

```sh
cd /opt/guide-cody
sudo docker compose --profile servers --profile manager --profile bot down --volumes --rmi all
sudo rm /usr/local/bin/guidecody
```

To delete everything, worlds included, remove `/opt/guide-cody` as well, and `DATA_DIR` if you moved it.

## Develop

Python 3.12, with [discord.py](https://github.com/Rapptz/discord.py) for the bot. The manager is in `guidecody/`, the
bot in `bot/` and the game server images in `servers/`.

```sh
pip install -r requirements-dev.txt
ruff check . && pytest
```

Bug reports and pull requests are welcome.

## License

[MIT](LICENSE). The game servers aren't part of this repository. `setup.sh` downloads them from terraria.org and
tModLoader's GitHub releases. Terraria is a trademark of Re-Logic, and this project isn't affiliated with Re-Logic or
the tModLoader team.
