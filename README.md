# Guide Cody

Runs Terraria servers at home with Docker, one at a time, and lets you switch between saved worlds.
Vanilla and [tModLoader](https://github.com/tModLoader/tModLoader) are separate containers that update independently.

The Discord bot is the next step and isn't here yet. For now everything goes through the `guidecody` command.

## Set up

You need a 64-bit Intel or AMD Linux machine. tModLoader does not run on ARM, and big mod lists need several GB of memory.

```sh
git clone https://github.com/sRemorse/GuideCody.git /opt/guide-cody
cd /opt/guide-cody
sudo ./setup.sh
```

The script installs Docker if it is missing, asks for the settings in `.env`, builds the containers and downloads both
servers. Run it again after a `git pull`.

Friends connect straight to the game over TCP, which an ordinary web reverse proxy doesn't carry. Forward TCP port 7777
on your router to this machine. If your domain is behind Cloudflare's proxy, give the game a DNS-only record.

## Use

| Command | What it does |
| --- | --- |
| `guidecody status` | What is running, who is online and how to join |
| `guidecody worlds` | Every saved world |
| `guidecody create "My World" --size medium --difficulty expert` | New vanilla world |
| `guidecody create "Modded" --type tmodloader` | New tModLoader world |
| `guidecody start my-world` | Start a world and stop any other |
| `guidecody stop` | Save and stop |
| `guidecody password my-world` | Set or clear the password |
| `guidecody mods modded 2824688072 2824688266` | Replace a world's mods, by Workshop ID or link |
| `guidecody backup my-world` / `backups` / `restore` | Back up, list backups, put one back |
| `guidecody update vanilla` / `update tmodloader` | Update one server type; add a version to choose it |

Starting, stopping and updating refuse to interrupt people who are playing unless you add `--force`.

## Good to know

- **Worlds belong to one server type.** tModLoader follows an older Terraria version than vanilla, so friends need the
  matching game to join.
- **A vanilla server must match the game version.** After a Terraria patch, run `guidecody update vanilla`.
- **Failed updates undo themselves.** If a new version can't start a world, the last working version and the world's
  backup both come back.
- **Mods that don't load stop the start.** tModLoader would otherwise carry on without them.
- **Backups happen at every start.** The newest five per world are kept in `DATA_DIR/backups`.
- **Deleting a world is manual.** Stop it, then remove its folder from `DATA_DIR/worlds`.

## Security

`.env` and the data folder are ignored by git. World passwords are stored in plain text in the data folder, because the
Terraria server needs them that way. The manager container controls Docker, which is as powerful as root, so it runs only
while a command is running and listens on no port.

## Develop

```sh
pip install -r requirements-dev.txt
ruff check . && pytest
```

Terraria is a trademark of Re-Logic. This project isn't affiliated with Re-Logic or the tModLoader team.
