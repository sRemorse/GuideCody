"""Replies are embeds with buttons under them. Anything that needs typing opens a pop-up."""

import base64
import logging

import discord
from discord import ui

from guidecody_bot.access import check, is_owner
from guidecody_bot.embeds import ASK, BUSY, FAILED, IDLE, INFO, OK, GuideEmbed, esc
from guidecody_bot.manager import ManagerError, PlayersOnline
from guidecody_bot.news import mods_updated

log = logging.getLogger(__name__)

TYPES = {"vanilla": "Vanilla", "tmodloader": "tModLoader"}
MAX_UPLOAD = 40 * 1024 * 1024
WORKSHOP = "https://steamcommunity.com/sharedfiles/filedetails/?id="


class Card(ui.View):
    """An embed and the buttons under it, which check who presses them."""

    def __init__(self, embed: GuideEmbed, *items: ui.Item, timeout: float | None = 840):
        super().__init__(timeout=timeout)
        self.embed = embed
        for item in items:
            self.add_item(item)

    @property
    def message(self) -> dict:
        """What to pass to Discord when sending this."""
        return {"embed": self.embed, "view": self} if self.children else {"embed": self.embed}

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

async def say(interaction, card: Card, private: bool = True) -> discord.WebhookMessage | None:
    if interaction.response.is_done():
        return await interaction.followup.send(**card.message, ephemeral=private, wait=True)
    await interaction.response.send_message(**card.message, ephemeral=private)


async def report(interaction, error: Exception) -> None:
    error = getattr(error, "original", error)
    if not isinstance(error, ManagerError):
        log.error("Unexpected error", exc_info=error)
        error = "Something went wrong. The bot's log has the details."
    try:
        await say(interaction, Card(GuideEmbed("That didn't work", esc(str(error)), FAILED)))
    except discord.HTTPException:
        log.warning("Couldn't deliver an error message", exc_info=True)


async def announce(interaction, embed: GuideEmbed) -> None:
    """Post a result, in place of the message that said it was being worked on if there is one.

    Discord only lets a bot answer a command for 15 minutes, and mods can take longer."""
    embed.asked_by(interaction.user)
    progress = interaction.extras.pop("progress", None)
    try:
        if progress:
            await progress.edit(embed=embed)
        else:
            await interaction.followup.send(embed=embed)
    except discord.HTTPException:
        await interaction.channel.send(embed=embed)


async def work(interaction, doing: str, note: str, method: str, **arguments):
    """Say publicly what is happening, do it, and return the result or None if it failed."""
    if not interaction.response.is_done():
        await interaction.response.defer()
    card = Card(GuideEmbed(doing, note, BUSY).asked_by(interaction.user))
    interaction.extras["progress"] = await say(interaction, card, private=False)
    try:
        return await interaction.client.manager.call(method, **arguments)
    except ManagerError as error:
        await announce(interaction, GuideEmbed("That didn't work", esc(str(error)), FAILED))
        return None
    finally:
        await interaction.client.refresh()


# Embeds

def status_embed(status: dict) -> GuideEmbed:
    if not status["running"]:
        lines = ["Pick a world to start it.", *(world_line(world) for world in status["recent"])]
        return GuideEmbed("Nothing is running", "\n\n".join(lines), IDLE)
    if status["players"] is None:
        return GuideEmbed(f"{esc(status['world'])} is starting", "It can't be joined yet.", BUSY)
    online = status["players"]
    # Discord fits three short fields on a row, then gives the players a full row of their own.
    about = f"{TYPES[status['flavour']]} {status['version']} · started <t:{status['started_at']}:R>"
    if status["saved_at"]:
        # A clock time stays true on a message that is never updated.
        about += f"\nLast saved at <t:{status['saved_at']}:t>"
    embed = GuideEmbed(
        f"{esc(status['world'])} is running", about, OK,
        {"Address": f"`{status['address'] or 'ask the host'}`", "Port": f"`{status['port']}`",
         "Password": "🔒 Needed" if status["password"] else "🔓 None"})
    return embed.add_field(name=f"Players · {len(online)}/{status['max_players']}",
                           value=esc(", ".join(online)) or "Nobody online", inline=False)


def size(number: float) -> str:
    return f"{number / 1024 ** 3:.1f} GB" if number >= 1024 ** 3 else f"{number / 1024 ** 2:.0f} MB"


def health_embed(health: dict) -> GuideEmbed:
    cpu, memory, disk, server = (health[key] for key in ("cpu", "memory", "disk", "server"))
    problems = []
    if memory and memory["used"] > 0.9 * memory["total"]:
        problems.append("Memory is nearly full, so the game may slow down or crash.")
    if disk["free"] < max(2 * 1024 ** 3, 0.05 * disk["total"]):
        problems.append("Disk space is running low. Worlds and backups can't be saved once it is full.")
    return GuideEmbed("Machine health", "\n".join(problems) or "Everything looks fine.", ASK if problems else OK, {
        "CPU": "Unknown" if cpu is None else f"{cpu:.0f}%",
        "Memory": f"{size(memory['used'])} of {size(memory['total'])}" if memory else "Unknown",
        "Disk": f"{size(disk['free'])} free of {size(disk['total'])}",
        "Game server": f"{server['cpu']:.0f}% CPU\n{size(server['memory'])} memory" if server else "Not running",
        "Worlds": size(health["worlds"]),
        "Backups": size(health["backups"])})


def activity_text(status: dict) -> str:
    """The line under the bot's name. Everyone in the server sees it, so it leaves out who is playing."""
    if not status["running"]:
        return "No server running"
    if status["players"] is None:
        return f"{status['world']}: starting"
    return f"{status['world']}: {len(status['players'])}/{status['max_players']} players"


def last_played(world: dict) -> str:
    return f"<t:{timestamp(world['last_played'])}:R>" if world["last_played"] else ""


def world_line(world: dict) -> str:
    played = f"last played {last_played(world)}" if world["last_played"] else "never played"
    return f"**{esc(world['name'])}**\n{TYPES[world['flavour']]} · {played}"


def timestamp(iso: str) -> int:
    return int(discord.utils.parse_time(iso).timestamp())


# Actions shared by commands and buttons

async def show_status(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    await say(interaction, Card(status_embed(await interaction.client.manager.call("status"))))


# The first reply after a command's defer is as private as the defer was, whatever it asks for itself.
# Starting and stopping concern everyone, so those defer publicly.

async def start_world(interaction, name: str, force: bool = False) -> None:
    manager = interaction.client.manager
    if not interaction.response.is_done():
        await interaction.response.defer()
    world = await manager.call("world", name=name)
    if force and not is_owner(interaction):
        raise ManagerError("Only the owner can switch while people are playing.")
    if not force:
        status = await manager.call("status")
        if status["running"] and status["players"] and status["world"] != world["name"]:
            text = f"People are playing on {esc(status['world'])}: {esc(', '.join(status['players']))}."
            if not is_owner(interaction):
                raise ManagerError(f"{text} Wait until they've finished.")
            again = Do("Switch anyway", lambda i: start_world(i, name, force=True), discord.ButtonStyle.danger)
            return await say(interaction, Card(GuideEmbed("People are playing", text, ASK), again))
    note = "" if world["generated"] else "The first start builds the world, so it takes longer."
    started = await work(interaction, f"Starting {esc(world['name'])}", note, "start", name=name, force=force)
    if started:
        await announce(interaction, status_embed(await manager.call("status")))
        updates = mods_updated(started)
        if updates and not await interaction.client.post_news(updates):
            await announce(interaction, updates)


async def stop_world(interaction, force: bool = False) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer()
    try:
        world = await interaction.client.manager.call("stop", force=force)
    except PlayersOnline as error:
        anyway = Do("Stop anyway", lambda i: stop_world(i, force=True), discord.ButtonStyle.danger)
        text = f"{esc(str(error))}\nStopping will disconnect them."
        return await say(interaction, Card(GuideEmbed("People are playing", text, ASK), anyway))
    await interaction.client.refresh()
    await announce(interaction, GuideEmbed(f"Stopped {esc(world['name'])}", "The world was saved first.", IDLE))


async def pick_world(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    worlds = await interaction.client.manager.call("worlds")
    if not worlds:
        empty = GuideEmbed("No worlds yet", "Create the first one.", IDLE)
        return await say(interaction, Card(empty, new_world_button()))
    text = "\n\n".join(world_line(w) for w in worlds[:25])
    older = f"{len(worlds) - 25} older worlds aren't shown. Use /start and type the name." if len(worlds) > 25 else ""
    await say(interaction, Card(GuideEmbed("Worlds", text, footer=older), world_menu(worlds[:25])))


async def show_world(interaction, name: str) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True)
    world = await interaction.client.manager.call("world", name=name)
    await say(interaction, world_card(world))


def world_card(world: dict, title: str = "", colour: int = INFO, note: str = "") -> Card:
    slug = world["slug"]
    kind = f"{TYPES[world['flavour']]} · {world['size'].title()} · {world['difficulty'].title()}"
    fields = {"Last played": last_played(world) or "Never", "Password": "🔒 Set" if world["password"] else "🔓 None"}
    buttons = [Do("Start", lambda i: start_world(i, slug), discord.ButtonStyle.success),
               Do("Password", lambda i: open_password(i, slug))]
    if world["flavour"] == "tmodloader":
        fields["Mods"] = str(len(world["mods"]))
        buttons.append(Do("Mods", lambda i: open_mods(i, slug)))
        if not world["mods"]:
            buttons.append(Do("Copy mods", lambda i: copy_mods(i, slug)))
    buttons.append(Do("Back up", lambda i: back_up(i, slug)))
    body = f"{kind}\n\n{note}" if note else kind
    return Card(GuideEmbed(title or esc(world["name"]), body, colour, fields), *buttons)


async def back_up(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    made = await interaction.client.manager.call("backup", name=name)
    await say(interaction, Card(GuideEmbed("Backed up", f"Saved as `{made}`.", OK)))


async def save_world(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    name = await interaction.client.manager.call("save")
    await say(interaction, Card(GuideEmbed(f"Saved {esc(name)}", colour=OK)))
    await interaction.client.refresh()


async def game_time(interaction, to: str) -> None:
    await interaction.response.defer(ephemeral=not to)
    clock = await interaction.client.manager.call("game_time", to=to)
    if to:
        return await announce(interaction, GuideEmbed(f"It's now {to} in the game", colour=OK))
    await say(interaction, Card(GuideEmbed(f"It's {clock} in the game")))


async def settle_water(interaction) -> None:
    await interaction.response.defer()
    await interaction.client.manager.call("settle")
    await announce(interaction, GuideEmbed("The water is settling", colour=OK))


async def say_in_game(interaction, text: str) -> None:
    await interaction.response.defer(ephemeral=True)
    await interaction.client.manager.call("say", text=f"{interaction.user.display_name}: {text}")
    await say(interaction, Card(GuideEmbed("Sent to the game", esc(text), OK)))


async def pick_player_to_kick(interaction) -> None:
    await interaction.response.defer(ephemeral=True)
    status = await interaction.client.manager.call("status")
    if not status["running"] or not status["players"]:
        return await say(interaction, Card(GuideEmbed("Nobody is online", colour=IDLE)))

    async def kick(press, player):
        if not is_owner(press):
            raise ManagerError("Only the owner can kick players.")
        await press.response.defer(ephemeral=True)
        await press.client.manager.call("kick", player=player)
        await say(press, Card(GuideEmbed(f"Kicked {esc(player)}", "They can join again whenever they like.", OK)))
        await press.client.refresh()

    names = [discord.SelectOption(label=name) for name in dict.fromkeys(status["players"][:25])]
    await say(interaction, Card(GuideEmbed("Kick a player", "This disconnects them right away.", ASK),
                                Menu("Choose a player", names, kick)))


async def set_news(interaction, on: bool) -> None:
    await interaction.response.defer(ephemeral=True)
    if on:
        # Posting right away shows whether the bot is allowed to write here.
        welcome = GuideEmbed("Server news", "Crashes and mod updates will show up here.")
        try:
            await interaction.channel.send(embed=welcome)
        except discord.Forbidden:
            raise ManagerError("I'm not allowed to post in this channel. Give me Send Messages here.") from None
    interaction.client.news.post_in(interaction.channel_id if on else 0)
    await say(interaction, Card(GuideEmbed("News is on" if on else "News is off", colour=OK if on else IDLE)))


async def ask_to_delete(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    world = await interaction.client.manager.call("world", name=name)

    async def delete(press):
        if not is_owner(press):
            raise ManagerError("Only the owner can delete worlds.")
        await press.response.defer(ephemeral=True)
        last = await press.client.manager.call("delete", name=world["slug"])
        done = f"`/restore` can bring it back from the backup `{last}`."
        await say(press, Card(GuideEmbed(f"Deleted {esc(world['name'])}", done, OK)))
        await press.client.refresh()

    text = "It's backed up one last time first, and its backups are kept."
    await say(interaction, Card(GuideEmbed(f"Delete {esc(world['name'])}?", text, ASK),
                                Do("Delete", delete, discord.ButtonStyle.danger)))


async def copy_mods(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    target = await interaction.client.manager.call("world", name=name)
    if target["flavour"] != "tmodloader":
        raise ManagerError(f"{target['name']} is a vanilla world, so it can't have mods.")
    sources = [w for w in await interaction.client.manager.call("worlds") if w["mods"] and w["slug"] != target["slug"]]
    if not sources:
        raise ManagerError("No other world has mods yet.")
    mods = {w["slug"]: " ".join(w["mods"]) for w in sources}
    options = [discord.SelectOption(label=w["name"], value=w["slug"], description=f"{len(w['mods'])} mods")
               for w in sources[:25]]
    menu = Menu("Copy from", options, lambda i, chosen: change_mods(i, target["slug"], mods[chosen]))
    ask = GuideEmbed(f"Copy mods to {esc(target['name'])}", "This replaces its whole list.", ASK)
    await say(interaction, Card(ask, menu))


async def list_mods(interaction, name: str) -> None:
    await interaction.response.defer(ephemeral=True)
    world = await interaction.client.manager.call("world", name=name)
    lines = [f"- <{WORKSHOP}{mod}>" for mod in world["mods"]] or ["No mods."]
    await say(interaction, Card(GuideEmbed(f"Mods in {esc(world['name'])}", "\n".join(lines))))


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
    return Do("New world", open_new_world, **options)


class Menu(ui.Select):
    """A menu that runs a function with the interaction and what was picked."""

    def __init__(self, placeholder: str, options: list[discord.SelectOption], action):
        super().__init__(placeholder=placeholder, options=options)
        self.action = action

    async def callback(self, interaction):
        await self.action(interaction, self.values[0])


def world_menu(worlds: list[dict]) -> Menu:
    return Menu("Choose a world", [
        discord.SelectOption(label=w["name"], value=w["slug"],
                             description=f"{TYPES[w['flavour']]}, {w['size']}, {w['difficulty']}")
        for w in worlds], show_world)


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
        await say(interaction, world_card(world, f"Created {esc(world['name'])}", OK))


class ImportPopup(Popup, title="Import a world"):
    def __init__(self):
        super().__init__()
        self.files = ui.FileUpload(min_values=1, max_values=2)
        self.name = ui.TextInput(required=False, max_length=27)
        self.add_item(ui.Label(text="World files", component=self.files,
                               description="A modded world needs its .wld and .twld files. A zip of both works too."))
        self.add_item(ui.Label(text="Name", component=self.name, description="Leave empty to keep its own name."))

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        if sum(file.size for file in self.files.values) > MAX_UPLOAD:
            raise ManagerError("Those files are too big. Put them in a zip and try again.")
        files = {file.filename: base64.b64encode(await file.read()).decode() for file in self.files.values}
        world = await interaction.client.manager.call("import_world", files=files, name=self.name.value)
        note = ("Set the mods it was made with before you start it." if world["flavour"] == "tmodloader" else
                "There was no .twld file, so this is a vanilla world.")
        await say(interaction, world_card(world, f"Imported {esc(world['name'])}", OK, note))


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
        done = "Password saved" if self.password.value.strip() else "Password removed"
        await say(interaction, Card(GuideEmbed(done, restart_note(result), OK)))


class ModsPopup(Popup, title="Mods"):
    def __init__(self, world: dict):
        super().__init__()
        self.slug = world["slug"]
        self.ids = ui.TextInput(style=discord.TextStyle.paragraph, default="\n".join(world["mods"]) or None,
                                required=False, max_length=4000)
        self.add_item(ui.Label(text="Steam Workshop IDs or links", component=self.ids,
                               description="One per line. This replaces the whole list."))

    async def on_submit(self, interaction):
        await change_mods(interaction, self.slug, self.ids.value)


async def change_mods(interaction, name: str, ids: str) -> None:
    """Set the mods, asking first if that could upset a world people have played on."""
    await interaction.response.defer(ephemeral=True)
    change = await interaction.client.manager.call("compare_mods", name=name, ids=ids)
    if not change["played"] or not (change["added"] or change["removed"]):
        return await set_mods(interaction, name, ids)
    go = Do("Change the mods", lambda i: set_mods(i, name, ids), discord.ButtonStyle.danger)
    await say(interaction, Card(mod_warning(change), go))


def mod_lines(mods: dict[str, str]) -> list[str]:
    return [f"- [{esc(name) or mod}](<{WORKSHOP}{mod}>)" for mod, name in mods.items()]


def mod_warning(change: dict) -> GuideEmbed:
    parts = []
    if change["removed"]:
        parts += ["**Removing**", *mod_lines(change["removed"]),
                  "Their items and blocks become placeholders until the mod is back. This can break builds.", ""]
    if change["added"]:
        parts += ["**Adding**", *mod_lines(change["added"]),
                  "Their ores, structures and biomes usually won't appear in land that already exists.", ""]
    parts.append("The world is backed up the next time it starts, before the change applies.")
    return GuideEmbed("This world already exists", "\n".join(parts), ASK)


async def set_mods(interaction, name: str, ids: str) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer()
    result = await work(interaction, "Checking and downloading mods", "", "mods", name=name, ids=ids)
    if result is not None:
        lines = mod_lines(result["mods"])
        text = "\n".join([restart_note(result), *lines]).strip()
        await announce(interaction, GuideEmbed(f"{len(lines)} mods set", text, OK))


def restart_note(result: dict) -> str:
    return "This applies the next time the world starts." if result["restart_needed"] else ""


class Panel(Card):
    """The lasting control panel. Fixed custom IDs keep its buttons working after the bot restarts."""

    def __init__(self, embed: GuideEmbed | None = None, running: bool = True):
        embed = embed or GuideEmbed("Guide Cody")
        super().__init__(
            embed.set_footer(text="Updates every minute"),
            Do("Worlds", pick_world, discord.ButtonStyle.primary, custom_id="guidecody:worlds"),
            new_world_button(custom_id="guidecody:new"),
            Do("Stop", stop_world, discord.ButtonStyle.danger, custom_id="guidecody:stop", disabled=not running),
            timeout=None)


def panel(status: dict) -> Panel:
    return Panel(status_embed(status), status["running"])
