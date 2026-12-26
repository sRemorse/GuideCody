"""Worlds on disk. Each world is one folder with everything needed to relaunch it."""

import json
import os
import re
import shutil
import tarfile
import tempfile
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime, timedelta
from pathlib import Path

from guidecody import GuideCodyError
from guidecody.settings import Settings, give_to_server

STAMP = "%Y%m%d-%H%M%S-%f"
AUTOMATIC = "-auto.tar.gz"
FLAVOURS = ("vanilla", "tmodloader")
SIZES = {"small": 1, "medium": 2, "large": 3}
DIFFICULTIES = {"classic": 0, "expert": 1, "master": 2, "journey": 3}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def slug_of(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def clean_line(value: str, what: str, limit: int) -> str:
    """Values end up in serverconfig.txt, where a line break would add another setting."""
    value = value.strip()
    if len(value) > limit:
        raise GuideCodyError(f"The {what} can be at most {limit} characters.")
    if not value.isprintable():
        raise GuideCodyError(f"The {what} can't contain line breaks or control characters.")
    return value


@dataclass
class World:
    slug: str
    name: str
    flavour: str
    size: str = "medium"
    difficulty: str = "classic"
    seed: str = ""
    password: str = ""
    max_players: int = 8
    mods: list[str] = field(default_factory=list)
    # Set when someone asks for newer mods, and done at the next start.
    update_mods: bool = False
    # What the last start updated: the mod's internal name, then its old and new version.
    mod_updates: dict[str, list[str]] = field(default_factory=dict)
    created_at: str = ""
    last_played: str = ""
    # True once the server has generated the world file. After that a missing file is an
    # error, never a reason to quietly generate a fresh world.
    generated: bool = False


class WorldStore:
    def __init__(self, settings: Settings):
        self.settings = settings

    def folder(self, slug: str) -> Path:
        return self.settings.worlds / slug

    def world_file(self, world: World) -> Path:
        return self.folder(world.slug) / "Worlds" / f"{world.slug}.wld"

    def create(self, name: str, flavour: str, size: str = "medium", difficulty: str = "classic",
               seed: str = "", password: str = "") -> World:
        name = clean_line(name, "world name", 27)
        slug = slug_of(name)
        if not slug:
            raise GuideCodyError("The world name needs at least one letter or number.")
        for value, allowed, what in ((flavour, FLAVOURS, "server type"), (size, SIZES, "size"),
                                     (difficulty, DIFFICULTIES, "difficulty")):
            if value not in allowed:
                raise GuideCodyError(f"The {what} must be one of: {', '.join(allowed)}.")
        world = World(slug=slug, name=name, flavour=flavour, size=size, difficulty=difficulty,
                      seed=clean_line(seed, "seed", 40), password=clean_line(password, "password", 64),
                      max_players=self.settings.max_players, created_at=now())
        self.settings.worlds.mkdir(parents=True, exist_ok=True)
        try:
            self.folder(slug).mkdir()
        except FileExistsError:
            raise GuideCodyError(f"There is already a world called {slug}.") from None
        (self.folder(slug) / "Worlds").mkdir()
        (self.folder(slug) / "Mods").mkdir()
        self.save(world)
        give_to_server(self.settings, self.folder(slug))
        return world

    def save(self, world: World) -> None:
        path = self.folder(world.slug) / "world.json"
        partial = path.with_suffix(".tmp")
        # 0600 because the file holds the world's password.
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
            json.dump(asdict(world), out, indent=2)
        partial.replace(path)
        give_to_server(self.settings, path)

    def get(self, name: str) -> World:
        slug = slug_of(name)
        path = self.folder(slug) / "world.json"
        if not slug or not path.is_file():
            raise GuideCodyError(f"There is no world called {name}.")
        saved, known = json.loads(path.read_text()), {f.name for f in fields(World)}
        return World(**{key: value for key, value in saved.items() if key in known})

    def all(self) -> list[World]:
        found = [self.get(p.parent.name) for p in self.settings.worlds.glob("*/world.json")]
        return sorted(found, key=lambda w: w.last_played or w.created_at, reverse=True)

    # Backups

    def backups(self, slug: str) -> list[Path]:
        """Newest first. They outlive the world, so a deleted one can be brought back."""
        return sorted((self.settings.backups / slug).glob("*.tar.gz"), reverse=True)

    def restorable(self) -> list[str]:
        return sorted({path.parent.name for path in self.settings.backups.glob("*/*.tar.gz")})

    def delete(self, world: World) -> Path:
        """Remove a world, leaving one last backup behind."""
        last = self.backup(world)
        shutil.rmtree(self.folder(world.slug))
        return last

    def last_backup_age(self, world: World) -> timedelta:
        newest = next(iter(self.backups(world.slug)), None)
        if newest is None:
            return timedelta.max
        stamp = newest.name.removesuffix(".tar.gz").removesuffix("-auto")
        return datetime.now(UTC) - datetime.strptime(stamp, STAMP).replace(tzinfo=UTC)

    def backup(self, world: World, keep: Path | None = None, automatic: bool = False) -> Path:
        folder = self.settings.backups / world.slug
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        target = folder / f"{datetime.now(UTC):{STAMP}}{AUTOMATIC if automatic else '.tar.gz'}"
        partial = target.with_suffix(".partial")
        with tarfile.open(partial, "w:gz") as tar:
            tar.add(self.folder(world.slug), arcname=world.slug)
        partial.replace(target)
        # Counted by kind, so a long day of automatic backups never pushes out the ones from each start.
        same_kind = [path for path in self.backups(world.slug) if path.name.endswith(AUTOMATIC) == automatic]
        for old in same_kind[self.settings.backups_kept:]:
            if old != keep:
                old.unlink()
        return target

    def restore(self, slug: str, backup_name: str = "") -> Path:
        """Put a backup back. The current state is backed up first, so this can be undone."""
        available = {p.name.removesuffix(".tar.gz"): p for p in self.backups(slug)} if slug else {}
        if not available:
            raise GuideCodyError(f"There are no backups of a world called {slug}.")
        name = backup_name.removesuffix(".tar.gz") or next(iter(available))
        if name not in available:
            raise GuideCodyError(f"No backup called {name}. Available: {', '.join(available)}.")
        chosen = available[name]
        with tempfile.TemporaryDirectory(dir=self.settings.worlds, prefix=".restore-") as scratch:
            with tarfile.open(chosen) as tar:
                tar.extractall(scratch, filter="data")
            current, replaced = self.folder(slug), Path(scratch) / "replaced"
            if current.exists():
                self.backup(self.get(slug), keep=chosen)
                current.rename(replaced)
            try:
                (Path(scratch) / slug).rename(current)
            except OSError:
                if replaced.exists():
                    replaced.rename(current)
                raise
        give_to_server(self.settings, current)
        return chosen
