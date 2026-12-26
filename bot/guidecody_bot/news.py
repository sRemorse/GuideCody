"""Works out what is worth posting by comparing the server's status with the last one seen."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from guidecody_bot.embeds import FAILED, OK, GuideEmbed, esc


@dataclass
class Seen:
    channel: int = 0  # Where to post. 0 means nowhere.
    world: str = ""
    started_at: int = 0
    down: bool = False


class News:
    """Kept on disk, so restarting the bot neither repeats nor misses anything."""

    def __init__(self, file: Path):
        self.file = file
        self.seen = Seen(**json.loads(file.read_text())) if file.exists() else Seen()

    def save(self) -> None:
        self.file.write_text(json.dumps(asdict(self.seen)))

    def post_in(self, channel: int) -> None:
        self.seen.channel = channel
        self.save()

    def compare(self, status: dict) -> list[GuideEmbed]:
        before = asdict(self.seen)
        news = list(self._changes(status))
        if asdict(self.seen) != before:
            self.save()
        return news

    def _changes(self, status: dict):
        seen = self.seen
        if not status["running"]:
            seen.world, seen.started_at, seen.down = "", 0, False
            return
        world = esc(status["world"])
        if (seen.world, seen.started_at) != (status["world"], status["started_at"]):
            by_itself = status["unplanned"] and seen.world == status["world"]
            if by_itself and not seen.down:
                yield GuideEmbed(f"{world} went down", "The server crashed or the machine restarted. "
                                 "It's starting again by itself.", FAILED)
            seen.world, seen.started_at, seen.down = status["world"], status["started_at"], by_itself
        if seen.down and status["players"] is not None:
            seen.down = False
            yield GuideEmbed(f"{world} is back", "You can join again.", OK)


def mods_updated(world: dict) -> GuideEmbed | None:
    if not world["mod_updates"]:
        return None
    lines = [f"- {esc(mod)}: {old} to {new}" for mod, (old, new) in world["mod_updates"].items()]
    lines.append("\nWhen you join, tModLoader offers to download these. Accept to get in.")
    return GuideEmbed(f"Mods updated on {esc(world['name'])}", "\n".join(lines))
