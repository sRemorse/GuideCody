"""The one look every reply shares: GuideEmbed("Title", "text", OK, {"Label": "value"})."""

from dataclasses import dataclass

import discord

MAX_BODY = 3500


@dataclass(frozen=True)
class Style:
    icon: str
    colour: int


OK = Style("🟢", 0x3BA55D)
IDLE = Style("⚪", 0x80848E)
BUSY = Style("⏳", 0xF0B232)
ASK = Style("⚠️", 0xF0B232)
FAILED = Style("🔴", 0xDA373C)
INFO = Style("🌳", 0x5B8C3A)


def esc(text: str) -> str:
    """Names come from people, so they must not format text or ping anyone."""
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def clip(text: str) -> str:
    """Cut long lists at a line break, so a link or a name is never split."""
    return text if len(text) <= MAX_BODY else text[:MAX_BODY].rsplit("\n", 1)[0] + "\n…"


class GuideEmbed(discord.Embed):
    """Escape anything a person typed before putting it in here."""

    def __init__(self, title: str, body: str = "", style: Style = INFO, fields: dict[str, str] | None = None,
                 footer: str = ""):
        super().__init__(title=f"{style.icon} {title}", description=clip(body) or None, colour=style.colour)
        for name, value in (fields or {}).items():
            self.add_field(name=name, value=value, inline=True)
        if footer:
            self.set_footer(text=footer)

    def asked_by(self, user: discord.Member) -> "GuideEmbed":
        """Embed footers can't mention anyone, so this shows the person's name and picture."""
        self.set_footer(text=f"Asked for by {user.display_name}", icon_url=user.display_avatar.url)
        return self
