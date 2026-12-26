"""Cards, menus and pop-ups, built with Discord's Components V2."""

import logging

import discord
from discord import ui

from guidecody_bot.access import check, is_owner
from guidecody_bot.manager import ManagerError, PlayersOnline

log = logging.getLogger(__name__)

GREEN, GREY, AMBER, RED = 0x3BA55D, 0x80848E, 0xF0B232, 0xDA373C
TYPES = {"vanilla": "Vanilla", "tmodloader": "tModLoader"}
WORKSHOP = "https://steamcommunity.com/sharedfiles/filedetails/?id="


def esc(text: str) -> str:
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text))


def clip(text: str, limit: int = 3500) -> str:
    return text if len(text) <= limit else text[:limit - 2].rsplit("\n", 1)[0] + "\n…"


class Card(ui.LayoutView):
    """A coloured box of text with optional rows of buttons."""

    def __init__(self, text: str, colour: int = GREY, *rows: ui.ActionRow, timeout: float | None = 840):
        super().__init__(timeout=timeout)
        self.add_item(ui.Container(ui.TextDisplay(clip(text)), *rows, accent_colour=colour))

    async def interaction_check(self, interaction):
        return await check(interaction)

    async def on_error(self, interaction, error, item):
        await report(interaction, error)


class Popup(ui.Modal):
    async def interaction_check(self, interaction):
        return await check(interaction)

    async def on_error(self, interaction, error):
        await report(interaction, error)


class Do(ui.Button):
    """A button that runs a function with the interaction."""

    def __init__(self, label: str, action, style=discord.ButtonStyle.secondary, **options):
        super().__init__(label=label, style=style, **options)
        self.action = action

    async def callback(self, interaction):
        await self.action(interaction)


# Sending

async def say(interaction, view: ui.LayoutView, private: bool = True) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(view=view, ephemeral=private)
    else:
        await interaction.response.send_message(view=view, ephemeral=private)


async def report(interaction, error: Exception) -> None:
    error = getattr(error, "original", error)
    if not isinstance(error, ManagerError):
        log.error("Unexpected error", exc_info=error)
        error = "Something went wrong. The bot's log has the details."
    try:
        await say(interaction, Card(esc(str(error)), RED))
    except discord.HTTPException:
        log.warning("Couldn't deliver an error message", exc_info=True)


async def announce(interaction, text: str, colour: int) -> None:
    """Post a result. Discord only lets a bot answer a command for 15 minutes, and mods can take longer."""
    text = f"{text}\n-# Asked for by {interaction.user.mention}"
    try:
        await interaction.followup.send(view=Card(text, colour))
    except discord.HTTPException:
        await interaction.channel.send(view=Card(text, colour))


async def work(interaction, doing: str, method: str, **arguments):
    """Say publicly what is happening, do it, and return the result or None if it failed."""
    await say(interaction, Card(f"{doing}\n-# Asked for by {interaction.user.mention}", AMBER), private=False)
    try:
        return await interaction.client.manager.call(method, **arguments)
    except ManagerError as error:
        await announce(interaction, esc(str(error)), RED)
        return None
    finally:
        await interaction.client.refresh_panel()


# Text

def status_text(status: dict) -> tuple[str, int]:
    if not status["running"]:
        return "## Nothing is running\nPick a world to start it.", GREY
    if status["players"] is None:
        players = "The server isn't answering yet."
    else:
        who = f": {esc(', '.join(status['players']))}" if status["players"] else ""
        players = f"{len(status['players'])}/{status['max_players']} players online{who}"
    lines = [f"## {esc(status['world'])} is running", f"{TYPES[status['flavour']]} {status['version']}", players,
             f"Join: `{status['address'] or 'ask the host'}` port `{status['port']}`"
             + (", password needed" if status["password"] else "")]
    return "\n".join(lines), GREEN


def world_line(world: dict) -> str:
    played = f"<t:{timestamp(world['last_played'])}:R>" if world["last_played"] else "never played"
    return f"**{esc(world['name'])}** · {TYPES[world['flavour']]} · {played}"


def timestamp(iso: str) -> int:
    return int(discord.utils.parse_time(iso).timestamp())


# Actions shared by commands and buttons

async def show_status(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    await say(interaction, Card(*status_text(await interaction.client.manager.call("status"))))


async def start_world(interaction, name: str, force: bool = False) -> None:
    manager = interaction.client.manager
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    world = await manager.call("world", name=name)
    if not force:
        status = await manager.call("status")
        if status["running"] and status["players"] and status["world"] != world["name"]:
            text = f"People are playing on {esc(status['world'])}: {esc(', '.join(status['players']))}."
            if not is_owner(interaction):
                raise ManagerError(f"{text} Wait until they've finished.")
            again = Do("Switch anyway", lambda i: start_world(i, name, force=True), discord.ButtonStyle.danger)
            return await say(interaction, Card(text, AMBER, ui.ActionRow(again)))
    note = "\nThe first start builds the world, so it takes longer." if not world["generated"] else ""
    started = await work(interaction, f"### Starting {esc(world['name'])}…{note}", "start", name=name, force=force)
    if started:
        status = await manager.call("status")
        text, colour = status_text(status)
        await announce(interaction, text, colour)


async def stop_world(interaction, force: bool = False) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    try:
        world = await interaction.client.manager.call("stop", force=force)
    except PlayersOnline as error:
        anyway = Do("Stop anyway", lambda i: stop_world(i, force=True), discord.ButtonStyle.danger)
        return await say(interaction, Card(f"{esc(str(error))}\nStopping will disconnect them.", AMBER,
                                           ui.ActionRow(anyway)))
    await interaction.client.refresh_panel()
    await announce(interaction, f"### Saved and stopped {esc(world['name'])}", GREY)


async def pick_world(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    worlds = await interaction.client.manager.call("worlds")
    if not worlds:
        return await say(interaction, Card("There are no worlds yet.", GREY, ui.ActionRow(new_world_button())))
    text = "## Worlds\n" + "\n".join(world_line(w) for w in worlds[:25])
    if len(worlds) > 25:
        text += f"\n-# {len(worlds) - 25} older worlds aren't shown. Use /start and type the name."
    await say(interaction, Card(text, GREY, ui.ActionRow(WorldMenu(worlds[:25]))))


async def show_world(interaction, name: str) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    world = await interaction.client.manager.call("world", name=name)
    await say(interaction, world_card(world))


def world_card(world: dict, heading: str = "") -> Card:
    slug = world["slug"]
    lines = [heading or f"## {esc(world['name'])}",
             f"{TYPES[world['flavour']]}, {world['size']}, {world['difficulty']}",
             "Password set" if world["password"] else "No password"]
    buttons = [Do("Start", lambda i: start_world(i, slug), discord.ButtonStyle.success),
               Do("Password", lambda i: open_password(i, slug))]
    if world["flavour"] == "tmodloader":
        lines.append(f"{len(world['mods'])} mods")
        buttons.append(Do("Mods", lambda i: open_mods(i, slug)))
    buttons.append(Do("Back up", lambda i: back_up(i, slug)))
    return Card("\n".join(lines), GREY, ui.ActionRow(*buttons))


async def back_up(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    made = await interaction.client.manager.call("backup", name=name)
    await say(interaction, Card(f"Backed up as `{made}`.", GREEN))


async def list_mods(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    world = await interaction.client.manager.call("world", name=name)
    lines = [f"- <{WORKSHOP}{mod}>" for mod in world["mods"]] or ["No mods."]
    await say(interaction, Card(f"## Mods in {esc(world['name'])}\n" + "\n".join(lines)))


# Pop-ups have to open within three seconds, so these read the world first and quickly.

async def open_password(interaction, name: str) -> None:
    world = await interaction.client.manager.call("world", name=name)
    await interaction.response.send_modal(PasswordPopup(world))


async def open_mods(interaction, name: str) -> None:
    world = await interaction.client.manager.call("world", name=name)
    if world["flavour"] != "tmodloader":
        raise ManagerError(f"{world['name']} is a vanilla world, so it can't have mods.")
    await interaction.response.send_modal(ModsPopup(world))


async def open_new_world(interaction) -> None:
    await interaction.response.send_modal(NewWorldPopup())


def new_world_button(**options) -> Do:
    return Do("New world", open_new_world, discord.ButtonStyle.primary, **options)


class WorldMenu(ui.Select):
    def __init__(self, worlds: list[dict]):
        super().__init__(placeholder="Choose a world", options=[
            discord.SelectOption(label=w["name"], value=w["slug"],
                                 description=f"{TYPES[w['flavour']]}, {w['size']}, {w['difficulty']}")
            for w in worlds])

    async def callback(self, interaction):
        await show_world(interaction, self.values[0])


def choices(options: dict[str, str], default: str) -> ui.RadioGroup:
    return ui.RadioGroup(options=[discord.RadioGroupOption(label=label, value=value, default=value == default)
                                  for value, label in options.items()])


class NewWorldPopup(Popup, title="New world"):
    def __init__(self):
        super().__init__()
        self.name = ui.TextInput(max_length=27)
        self.flavour = choices(TYPES, "vanilla")
        self.size = choices({"small": "Small", "medium": "Medium", "large": "Large"}, "medium")
        self.difficulty = choices({"classic": "Classic", "expert": "Expert", "master": "Master",
                                   "journey": "Journey"}, "classic")
        self.seed = ui.TextInput(required=False, max_length=40)
        self.add_item(ui.Label(text="Name", component=self.name))
        self.add_item(ui.Label(text="Type", component=self.flavour,
                               description="This can't be changed later. Friends need the matching game."))
        self.add_item(ui.Label(text="Size", component=self.size))
        self.add_item(ui.Label(text="Difficulty", component=self.difficulty,
                               description="Journey worlds only accept Journey characters."))
        self.add_item(ui.Label(text="Seed", component=self.seed, description="Leave empty for a random world."))

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        world = await interaction.client.manager.call(
            "create", name=self.name.value, flavour=self.flavour.value, size=self.size.value,
            difficulty=self.difficulty.value, seed=self.seed.value)
        await say(interaction, world_card(world, f"## Created {esc(world['name'])}"))


class PasswordPopup(Popup, title="World password"):
    def __init__(self, world: dict):
        super().__init__()
        self.slug = world["slug"]
        self.password = ui.TextInput(default=world["password"] or None, required=False, max_length=64)
        self.add_item(ui.Label(text="Password", component=self.password,
                               description="Only you see this. Leave empty for no password."))

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        result = await interaction.client.manager.call("password", name=self.slug, password=self.password.value)
        done = "Password saved." if self.password.value.strip() else "Password removed."
        await say(interaction, Card(done + restart_note(result), GREEN))


class ModsPopup(Popup, title="Mods"):
    def __init__(self, world: dict):
        super().__init__()
        self.slug = world["slug"]
        self.ids = ui.TextInput(style=discord.TextStyle.paragraph, default="\n".join(world["mods"]) or None,
                                required=False, max_length=4000)
        self.add_item(ui.Label(text="Steam Workshop IDs or links", component=self.ids,
                               description="One per line. This replaces the whole list."))

    async def on_submit(self, interaction):
        result = await work(interaction, "### Checking and downloading mods…", "mods",
                            name=self.slug, ids=self.ids.value)
        if result is not None:
            lines = [f"- [{esc(name) or mod}](<{WORKSHOP}{mod}>)" for mod, name in result["mods"].items()]
            text = f"### {len(lines)} mods set{restart_note(result)}\n" + "\n".join(lines)
            await announce(interaction, text, GREEN)


def restart_note(result: dict) -> str:
    return " This applies the next time the world starts." if result["restart_needed"] else ""


class Panel(Card):
    """The lasting control panel. Fixed custom IDs keep its buttons working after the bot restarts."""

    def __init__(self, text: str = "Loading…", colour: int = GREY):
        row = ui.ActionRow(
            Do("Worlds", pick_world, discord.ButtonStyle.success, custom_id="guidecody:worlds"),
            new_world_button(custom_id="guidecody:new"),
            Do("Stop", stop_world, discord.ButtonStyle.danger, custom_id="guidecody:stop"),
            Do("Status", show_status, custom_id="guidecody:status"))
        super().__init__(text, colour, row, timeout=None)
