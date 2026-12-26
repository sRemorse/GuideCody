import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data: Path = field(default_factory=lambda: Path(os.environ.get("DATA_DIR", "/data")))
    uid: int = field(default_factory=lambda: int(os.environ.get("PUID", "1000")))
    gid: int = field(default_factory=lambda: int(os.environ.get("PGID", "1000")))
    address: str = field(default_factory=lambda: os.environ.get("PUBLIC_ADDRESS", ""))
    port: int = field(default_factory=lambda: int(os.environ.get("GAME_PORT", "7777")))
    max_players: int = field(default_factory=lambda: int(os.environ.get("MAX_PLAYERS", "8")))
    backups_kept: int = field(default_factory=lambda: int(os.environ.get("BACKUPS_KEPT", "5")))
    backup_hours: float = field(default_factory=lambda: float(os.environ.get("BACKUP_HOURS", "2")))
    start_timeout: int = field(default_factory=lambda: int(os.environ.get("START_TIMEOUT", "900")))

    @property
    def worlds(self) -> Path:
        return self.data / "worlds"

    @property
    def backups(self) -> Path:
        return self.data / "backups"

    @property
    def runtimes(self) -> Path:
        return self.data / "runtimes"

    @property
    def run(self) -> Path:
        return self.data / "run"

    @property
    def workshop(self) -> Path:
        return self.data / "workshop"


def give_to_server(settings: Settings, path: Path) -> None:
    """Hand a file or folder tree to the user the game servers run as."""
    if os.geteuid() != 0:
        return
    os.chown(path, settings.uid, settings.gid, follow_symlinks=False)
    if path.is_dir() and not path.is_symlink():
        for root, dirs, files in os.walk(path):
            for name in dirs + files:
                os.chown(os.path.join(root, name), settings.uid, settings.gid, follow_symlinks=False)
