"""Everything Guide Cody can do. The command line uses this, and the Discord bot will too."""

import fcntl
import json
import re
import shutil
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from guidecody import GuideCodyError, PlayersOnline, health
from guidecody.imports import read_files
from guidecody.mods import Mods, look_up, parse_ids
from guidecody.runtimes import Runtimes, display_version, normalise_version
from guidecody.servers import Server, connect
from guidecody.settings import Settings, give_to_server
from guidecody.worlds import DIFFICULTIES, FLAVOURS, SIZES, World, WorldStore, clean_line, now, slug_of

TIMES = ("dawn", "noon", "dusk", "midnight")  # Each is a console command of its own.


def server_config(settings: Settings, world: World, world_file: str) -> str:
    lines = [f"world={world_file}", f"worldname={world.name}", "port=7777",
             f"maxplayers={world.max_players}", f"difficulty={DIFFICULTIES[world.difficulty]}",
             "secure=1", "upnp=0", "language=en-US",
             f"banlist={settings.run / world.flavour / 'banlist.txt'}"]
    if world.password:
        lines.append(f"password={world.password}")
    if not world.generated:
        lines.append(f"autocreate={SIZES[world.size]}")
        if world.seed:
            lines.append(f"seed={world.seed}")
    return "\n".join(lines) + "\n"


class GuideCody:
    def __init__(self, settings: Settings | None = None, client=None):
        self.settings = settings or Settings()
        self.store = WorldStore(self.settings)
        self.runtimes = Runtimes(self.settings)
        self.mods = Mods(self.settings, self.store)
        self._client = client

    def server(self, flavour: str) -> Server:
        self._client = self._client or connect()
        return Server(self._client, flavour)

    @contextmanager
    def lock(self):
        """One change at a time, across every process that shares the data folder."""
        self.settings.data.mkdir(parents=True, exist_ok=True)
        with open(self.settings.data / ".lock", "w") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise GuideCodyError("Guide Cody is busy with another change. Try again soon.") from None
            yield

    def active(self) -> tuple[Server, World] | None:
        for flavour in FLAVOURS:
            server = self.server(flavour)
            if server.running():
                return server, self.store.get((self.settings.run / flavour / "world").read_text())
        return None

    # Reading

    def status(self) -> dict:
        active = self.active()
        if not active:
            recent = [{"name": w.name, "flavour": w.flavour, "last_played": w.last_played}
                      for w in self.store.all()[:3]]
            return {"running": False, "recent": recent}
        server, world = active
        try:
            players = server.players()
        except GuideCodyError:
            players = None  # Still starting, or too busy to answer.
        version = self.runtimes.state(world.flavour).current
        started = server.started_at()
        # Missing for a moment while Guide Cody itself starts the server.
        marker = self.settings.run / world.flavour / "started"
        file = self.store.world_file(world)
        saved = file.stat().st_mtime if file.exists() else 0
        return {"running": True, "unplanned": marker.exists() and marker.read_text() != started.isoformat(),
                "world": world.name, "flavour": world.flavour,
                "version": display_version(world.flavour, version), "players": players,
                "started_at": int(started.timestamp()),
                # An older file is from the last time it ran, or from an import.
                "saved_at": int(saved) if saved > started.timestamp() else None,
                "max_players": world.max_players,
                "address": self.settings.address,
                "port": self.settings.port, "password": bool(world.password)}

    def health(self) -> dict:
        active = self.active()
        return {"cpu": health.cpu(), "memory": health.memory(), "disk": health.disk(self.settings.data),
                "worlds": health.size(self.settings.worlds), "backups": health.size(self.settings.backups),
                "server": active[0].usage() if active else None}

    def storage_key(self) -> str:
        """Magic Storage prints this once per server run, when someone first types /msreqop in the game."""
        for line in self._running()[0].log_of_this_run():
            if found := re.search(r"Server Operator/Administrator Key: (\w+)", line):
                return found[1]
        raise GuideCodyError("There is no key yet. Join the world, type /msreqop in the game's chat, then try again.")

    # The running game

    def _running(self) -> tuple[Server, World]:
        active = self.active()
        if not active:
            raise GuideCodyError("Nothing is running.")
        return active

    def save(self) -> str:
        with self.lock():
            server, world = self._running()
            self._save_now(server)
            return world.name

    def game_time(self, to: str = "") -> str:
        """The time in the game, after changing it to one of TIMES if asked."""
        if to and to not in TIMES:
            raise GuideCodyError(f"Choose one of: {', '.join(TIMES)}.")
        with self.lock():
            server, _ = self._running()
            if to:
                server.type(to)
            return server.ask("time", r"Time: (\d+:\d+ [AP]M)")

    def settle(self) -> None:
        with self.lock():
            self._running()[0].ask("settle", "(water to settle)")

    def say(self, text: str) -> None:
        text = "".join(c for c in " ".join(text.split()) if c.isprintable())  # Some emoji hold unprintable parts.
        with self.lock():
            self._running()[0].ask(f"say {text}", "(<Server>)")

    def kick(self, player: str) -> None:
        with self.lock():
            server, _ = self._running()
            if player not in server.players():
                raise GuideCodyError(f"{player} isn't online.")
            server.type(f"kick {player}")
            for _ in range(5):  # The server says nothing about a kick, so look who is left.
                time.sleep(1)
                if player not in server.players():
                    return
            raise GuideCodyError(f"{player} is still online.")

    # Changing

    def create(self, *args, **options) -> World:
        with self.lock():
            return self.store.create(*args, **options)

    def import_world(self, uploads: dict[str, bytes], name: str = "") -> World:
        """Add a world made elsewhere. A .twld file next to the .wld is what marks it as a modded one."""
        files = read_files(uploads)
        with self.lock():
            world = self.store.create(name or files.name, "vanilla" if files.modded is None else "tmodloader",
                                      files.size, files.difficulty)
            path = self.store.world_file(world)
            path.write_bytes(files.world)
            if files.modded is not None:
                path.with_suffix(".twld").write_bytes(files.modded)
            world.generated = True
            self.store.save(world)
            give_to_server(self.settings, self.store.folder(world.slug))
            return world

    def set_password(self, name: str, password: str) -> bool:
        """Returns whether the world has to be restarted for this to take effect."""
        with self.lock():
            world = self.store.get(name)
            world.password = clean_line(password, "password", 64)
            self.store.save(world)
            return self.is_active(world)

    def set_mods(self, name: str, text: str) -> tuple[dict[str, str], bool]:
        with self.lock():
            world = self.store.get(name)
            names = self.mods.set(world, text)
            return names, self.is_active(world)

    def compare_mods(self, name: str, text: str) -> dict:
        """What a new list would change, with names, without changing anything."""
        world = self.store.get(name)
        new = parse_ids(text)
        names = look_up(new)
        removed = [mod for mod in world.mods if mod not in names]
        try:
            names |= look_up(removed)
        except GuideCodyError:
            pass  # A mod that has left the Workshop has no name to show.
        # An imported world comes with its mods' content, so its first list isn't a change.
        return {"played": bool(world.last_played),
                "added": {mod: names[mod] for mod in new if mod not in world.mods},
                "removed": {mod: names.get(mod, "") for mod in removed}}

    def is_active(self, world: World) -> bool:
        active = self.active()
        return bool(active and active[1].slug == world.slug)

    def start(self, name: str, force: bool = False) -> World:
        with self.lock():
            world = self.store.get(name)
            active = self.active()
            if active and active[1].slug == world.slug:
                raise GuideCodyError(f"{world.name} is already running.")
            if not self.runtimes.state(world.flavour).current:
                raise GuideCodyError(f"No {world.flavour} server is installed. Run: guidecody update {world.flavour}")
            if active:
                self._refuse_if_busy(active[0], force)
                active[0].stop()
            return self._start(world)

    def stop(self, force: bool = False) -> World:
        with self.lock():
            server, world = self._running()
            self._refuse_if_busy(server, force)
            server.stop()
            return world

    def backup(self, name: str, automatic: bool = False) -> str:
        with self.lock():
            world = self.store.get(name)
            active = self.active()
            if active and active[1].slug == world.slug:
                self._save_now(active[0])
            return self.store.backup(world, automatic=automatic).name

    def backup_if_due(self) -> str:
        """Back up the running world if people are online and its last backup is old enough."""
        active = self.active()
        if not self.settings.backup_hours or not active:
            return ""
        server, world = active
        if self.store.last_backup_age(world) < timedelta(hours=self.settings.backup_hours) or not server.players():
            return ""
        return self.backup(world.slug, automatic=True)

    def restore(self, name: str, backup_name: str = "") -> str:
        """This also brings back a deleted world."""
        with self.lock():
            active = self.active()
            if active and active[1].slug == slug_of(name):
                raise GuideCodyError(f"Stop {active[1].name} before restoring it.")
            return self.store.restore(slug_of(name), backup_name).name

    def delete(self, name: str) -> str:
        with self.lock():
            world = self.store.get(name)
            if self.is_active(world):
                raise GuideCodyError(f"Stop {world.name} before deleting it.")
            return self.store.delete(world).name

    def update(self, flavour: str, version: str = "", force: bool = False) -> str:
        """Install a version and use it. If its first start fails, the old one comes back."""
        if flavour not in FLAVOURS:
            raise GuideCodyError(f"Choose one of: {', '.join(FLAVOURS)}.")
        with self.lock():
            version = normalise_version(flavour, version) if version else self.runtimes.latest(flavour)
            shown = display_version(flavour, version)
            if self.runtimes.state(flavour).current == version:
                return f"{flavour} {shown} is already in use."
            active = self.active()
            affected = active and active[1].flavour == flavour
            if affected:
                self._refuse_if_busy(active[0], force)
            self.runtimes.install(flavour, version)
            if not affected:
                self.runtimes.switch(flavour, version)
                return f"{flavour} {shown} is installed and will be used at the next start."
            server, world = active
            server.stop()
            self.runtimes.switch(flavour, version)
            self._start(world)
            used = self.runtimes.state(flavour).current
            if used != version:
                return (f"{flavour} {shown} didn't start, so {world.name} is back on "
                        f"{display_version(flavour, used)}.")
            return f"{flavour} is now {shown} and {world.name} is running again."

    # Steps

    def _refuse_if_busy(self, server: Server, force: bool) -> None:
        if force:
            return
        players = server.players()
        if players:
            raise PlayersOnline(players)

    def _save_now(self, server: Server) -> None:
        # The last thing each server says while saving.
        done = "Saving modded world data" if server.flavour == "tmodloader" else "Backing up world file"
        asked = datetime.now(UTC)
        server.type("save")
        for _ in range(120):
            time.sleep(0.5)
            if any(done in line for line in server.log(asked)):
                time.sleep(1)
                return
        raise GuideCodyError("The server didn't confirm the save.")

    def _start(self, world: World) -> World:
        if world.mods:
            # Always the newest. tModLoader offers people who join the versions the server has.
            before = self.mods.versions(world.mods)
            self.mods.download(world.mods)
            self.mods.enable(world, world.mods)
            world.mod_updates = {mod: [before[mod], version] for mod, version in self.mods.versions(world.mods).items()
                                 if before.get(mod, version) != version}
        backup = self.store.backup(world) if world.generated else None
        try:
            self._launch(world)
        except GuideCodyError:
            if not self.runtimes.roll_back(world.flavour):
                raise
            if backup:
                # A newer server may have upgraded the world file, which older ones can't read.
                self.store.restore(world.slug, backup.name)
            self._launch(world)
        self.runtimes.mark_proven(world.flavour)
        world.generated = True
        world.last_played = now()
        self.store.save(world)
        # Docker relaunches from this file after a reboot, which must never generate a new world.
        self._write_config(world)
        return world

    def _write_config(self, world: World) -> None:
        config = self.settings.run / world.flavour / "serverconfig.txt"
        config.touch(mode=0o600)
        config.write_text(server_config(self.settings, world, str(self.store.world_file(world))))

    def _check_mods_loaded(self, world: World) -> None:
        """tModLoader carries on without mods it can't load, which would strip a world of their items."""
        log = self.runtimes.folder(world.flavour, self.runtimes.state(world.flavour).current)
        text = (log / "tModLoader-Logs" / "server.log").read_text(errors="replace")
        loaded = set(re.findall(r"Adding Content: (\w+)", text))
        enabled = json.loads((self.store.folder(world.slug) / "Mods" / "enabled.json").read_text())
        absent = sorted(set(self.mods.names(world.mods)) - (loaded & set(enabled)))
        if absent:
            raise GuideCodyError(f"tModLoader couldn't load: {', '.join(absent)}. "
                                 "They may not support this tModLoader version.")

    def _launch(self, world: World) -> None:
        world_file = self.store.world_file(world)
        if world.generated and not world_file.is_file():
            raise GuideCodyError(f"The world file for {world.name} is missing. Try: guidecody restore {world.slug}")
        if not world.generated:
            # Clear anything a failed first start left half-written.
            shutil.rmtree(world_file.parent, ignore_errors=True)
            world_file.parent.mkdir()
            give_to_server(self.settings, world_file.parent)
        run = self.settings.run / world.flavour
        run.mkdir(parents=True, exist_ok=True)
        self._write_config(world)
        (run / "banlist.txt").touch()
        (run / "version").write_text(self.runtimes.state(world.flavour).current)
        (run / "savedir").write_text(str(self.store.folder(world.slug)))
        (run / "world").write_text(world.slug)
        give_to_server(self.settings, run)

        server = self.server(world.flavour)
        since = datetime.now(UTC)
        # Docker restarts a crashed server by itself, which this file then gives away.
        (run / "started").unlink(missing_ok=True)
        server.start()
        (run / "started").write_text(server.started_at().isoformat())
        try:
            server.wait_until_ready(since, self.settings.start_timeout)
            if not world_file.is_file():
                raise GuideCodyError("The server started without creating the world file.")
            if world.mods:
                self._check_mods_loaded(world)
        except GuideCodyError:
            server.stop()
            raise
