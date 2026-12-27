import argparse
import getpass
import sys
from datetime import UTC, datetime

from guidecody import GuideCodyError, PlayersOnline
from guidecody.core import TIMES, GuideCody
from guidecody.service import serve
from guidecody.worlds import DIFFICULTIES, FLAVOURS, SIZES, slug_of


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="guidecody", description="Run one Terraria server at a time.",
                                     epilog="For one command's options: guidecody COMMAND --help")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", title="commands")

    def add(name, text, world=False, force=False):
        command = commands.add_parser(name, help=text)
        if world:
            command.add_argument("world")
        if force:
            command.add_argument("--force", action="store_true", help="go ahead even if people are playing")
        return command

    add("status", "show what is running")
    add("health", "show CPU, memory and disk use")
    add("worlds", "list saved worlds")
    create = add("create", "create a world; it is generated at its first start", world=True)
    create.add_argument("--type", choices=FLAVOURS, default="vanilla", dest="flavour")
    create.add_argument("--size", choices=SIZES, default="medium")
    create.add_argument("--difficulty", choices=DIFFICULTIES, default="classic")
    create.add_argument("--seed", default="")
    imported = add("import", "add a world made in singleplayer: guidecody import < world.zip")
    imported.add_argument("name", nargs="?", default="", help="its own name if you leave this out")
    add("start", "start a world, stopping any other", world=True, force=True)
    add("stop", "save and stop", force=True)
    add("save", "save the running world")
    add("time", "show the time in the game, or change it").add_argument("to", nargs="?", choices=TIMES)
    add("settle", "make water in the running world settle")
    add("say", "send a message to everyone in the game").add_argument("text", nargs="+")
    add("kick", "disconnect a player").add_argument("player")
    add("password", "set or clear a world's password; asks for it", world=True)
    mods = add("mods", "show a world's mods, or replace the list", world=True)
    mods.add_argument("ids", nargs="*", help="Steam Workshop IDs or links")
    mods.add_argument("--clear", action="store_true", help="remove every mod")
    add("storage-key", "show Magic Storage's admin key, after typing /msreqop in the game")
    add("backup", "back up a world now", world=True)
    add("backups", "list a world's backups", world=True)
    restore = add("restore", "put a backup back, the newest by default", world=True)
    restore.add_argument("backup", nargs="?", default="")
    add("delete", "delete a world, keeping a last backup that restore can bring back", world=True)
    update = add("update", "update one server type, to the latest by default", force=True)
    update.add_argument("flavour", choices=FLAVOURS)
    update.add_argument("version", nargs="?", default="")
    update.add_argument("--if-missing", action="store_true", help="do nothing if one is installed")
    add("upgrade", "update Guide Cody itself from GitHub")  # Handled by the wrapper that setup.sh installs.
    add("help", "show this list")
    commands.add_parser("serve")  # Run by compose for the Discord bot, so it isn't listed.
    return parser


def readable(size: float) -> str:
    return f"{size / 1024 ** 3:.1f} GB" if size >= 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"


def read_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New password (leave empty for none): ")
    if getpass.getpass("Again: ") != first:
        raise GuideCodyError("Those didn't match, so nothing changed.")
    return first


def run(args: argparse.Namespace, cody: GuideCody) -> None:
    match args.command:
        case "status":
            s = cody.status()
            if not s["running"]:
                print("Nothing is running.")
                return
            print(f"{s['world']} is running on {s['flavour']} {s['version']}.")
            if s["players"] is None:
                print("The server isn't answering yet.")
            else:
                who = f": {', '.join(s['players'])}" if s["players"] else ""
                print(f"{len(s['players'])}/{s['max_players']} players online{who}")
            if s["saved_at"]:
                print(f"Last saved: {datetime.fromtimestamp(s['saved_at'], UTC):%H:%M} UTC")
            print(f"Join: {s['address'] or 'this machine'} port {s['port']}"
                  + (", password needed" if s["password"] else ", no password"))
        case "health":
            h = cody.health()
            if h["cpu"] is not None:
                print(f"CPU: {h['cpu']:.0f}%")
            if h["memory"]:
                print(f"Memory: {readable(h['memory']['used'])} of {readable(h['memory']['total'])} used")
            print(f"Disk: {readable(h['disk']['free'])} free of {readable(h['disk']['total'])}")
            print(f"Worlds: {readable(h['worlds'])}, backups: {readable(h['backups'])}")
            if h["server"]:
                print(f"Game server: {h['server']['cpu']:.0f}% CPU, {readable(h['server']['memory'])} memory")
        case "worlds":
            for w in cody.store.all():
                print(f"{w.slug:28} {w.flavour:11} {w.size:7} {w.difficulty:8} last played {w.last_played or 'never'}")
        case "create":
            w = cody.create(args.world, args.flavour, args.size, args.difficulty, args.seed)
            print(f"Created {w.slug}. Start it with: guidecody start {w.slug}")
        case "import":
            if sys.stdin.isatty():
                raise GuideCodyError("Pass in a zip with the .wld and .twld files: guidecody import < world.zip")
            w = cody.import_world({"world.zip": sys.stdin.buffer.read()}, args.name)
            print(f"Imported {w.slug} as a {w.flavour} world.")
            if w.flavour == "tmodloader":
                print(f"Set the mods it was made with before starting it: guidecody mods {w.slug} ID ID ...")
        case "start":
            print("Starting. A new or modded world can take several minutes.", flush=True)
            w = cody.start(args.world, args.force)
            print(f"{w.name} is ready to join.")
            for mod, (old, new) in w.mod_updates.items():
                print(f"Updated {mod} from {old} to {new}")
        case "stop":
            print(f"Saved and stopped {cody.stop(args.force).name}.")
        case "password":
            restart = cody.set_password(args.world, read_password())
            print("Password saved." + (" It applies after a restart." if restart else ""))
        case "mods":
            if args.ids or args.clear:
                if cody.store.get(args.world).last_played:
                    print("This world already exists. A removed mod's items and blocks become placeholders until it "
                          "is back, and adding one won't create its ores or structures in land that is already there.")
                names, restart = cody.set_mods(args.world, "" if args.clear else " ".join(args.ids))
                print(f"{len(names)} mods set." + (" They apply after a restart." if restart else ""))
            else:
                names = dict.fromkeys(cody.store.get(args.world).mods, "")
            for mod_id, name in names.items():
                print(f"{name or 'Mod'}: https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}")
        case "save":
            print(f"Saved {cody.save()}.")
        case "time":
            print(cody.game_time(args.to or ""))
        case "settle":
            cody.settle()
            print("The water is settling.")
        case "say":
            cody.say(" ".join(args.text))
            print("Sent.")
        case "kick":
            cody.kick(args.player)
            print(f"Kicked {args.player}.")
        case "storage-key":
            print(cody.storage_key())
        case "backup":
            print(f"Saved {cody.backup(args.world)}")
        case "backups":
            for path in cody.store.backups(slug_of(args.world)):
                print(path.name.removesuffix(".tar.gz"))
        case "restore":
            print(f"Restored {cody.restore(args.world, args.backup)}")
        case "delete":
            print(f"Deleted. Its last backup is {cody.delete(args.world)}")
        case "upgrade":
            raise GuideCodyError("Run this on the machine itself, not in the container: guidecody upgrade")
        case "serve":
            serve(cody)
        case "update":
            if args.if_missing and cody.runtimes.state(args.flavour).current:
                print(f"{args.flavour} is already installed.")
                return
            print(cody.update(args.flavour, args.version, args.force))


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command in (None, "help"):
        parser.print_help()
        return 0
    try:
        run(args, GuideCody())
    except PlayersOnline as error:
        print(f"{error} Use --force to go ahead anyway.", file=sys.stderr)
        return 1
    except GuideCodyError as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
