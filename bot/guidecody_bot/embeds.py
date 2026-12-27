"""The one look every reply shares: GuideEmbed("Title", "text", OK, {"Label": "value"})."""

import discord

MAX_BODY = 3500

# One colour for each kind of message. Every embed uses one of these.
OK = 0x3BA55D  # Green: it worked, or the server is up.
INFO = 0x3498DB  # Blue: something to read, nothing changed.
BUSY = 0xF1C40F  # Yellow: still working on it.
ASK = 0xE67E22  # Orange: a warning, or a choice to make before anything happens.
FAILED = 0xDA373C  # Red: it failed, crashed or isn't allowed.
IDLE = 0x80848E  # Grey: stopped, turned off or empty.


def esc(text: str) -> str:
    """Names come from people, so they must not format text or ping anyone."""
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def clip(text: str) -> str:
    """Cut long lists at a line break, so a link or a name is never split."""
    return text if len(text) <= MAX_BODY else text[:MAX_BODY].rsplit("\n", 1)[0] + "\n…"


class GuideEmbed(discord.Embed):
    """Escape anything a person typed before putting it in here."""

    def __init__(self, title: str, body: str = "", colour: int = INFO, fields: dict[str, str] | None = None,
                 footer: str = ""):
        super().__init__(title=title, description=clip(body) or None, colour=colour)
        for name, value in (fields or {}).items():
            self.add_field(name=name, value=value, inline=True)
        if footer:
            self.set_footer(text=footer)

    def asked_by(self, user: discord.Member) -> "GuideEmbed":
        """Embed footers can't mention anyone, so this shows the person's name and picture."""
        self.set_footer(text=f"Asked for by {user.display_name}", icon_url=user.display_avatar.url)
        return self
