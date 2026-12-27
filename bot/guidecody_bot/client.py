import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import tasks

from guidecody_bot import ui
from guidecody_bot.access import check, is_owner
from guidecody_bot.embeds import FAILED, OK, GuideEmbed, esc
from guidecody_bot.manager import Manager, ManagerError
from guidecody_bot.news import News

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Config:
    guild_id: int
    role_id: int
    owner_id: int = 0
    state: Path = Path("/state")


class Tree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        return await check(interaction)

    async def on_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            embed = GuideEmbed("Owner only", "Only the server's owner can do that.", FAILED)
            return await ui.say(interaction, ui.Card(embed))
        await ui.report(interaction, error)


class GuideCodyBot(discord.Client):
    def __init__(self, config: Config, manager: Manager):
        # Guilds is the only intent needed, and isn't a privileged one.
        super().__init__(intents=discord.Intents(guilds=True),
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))
        self.config, self.manager = config, manager
        self.tree = Tree(self)
        self._shown: GuideEmbed | None = None
        self._activity: str | None = None
        self.news = News(config.state / "news.json")
        self._refreshing = asyncio.Lock()
        add_commands(self.tree)

    async def setup_hook(self):
        self.add_view(ui.Panel())
        guild = discord.Object(self.config.guild_id)
        # Commands exist only in this one server, never globally.
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        self.keep_fresh.start()

    async def close(self):
        await self.manager.close()
        await super().close()

    async def on_ready(self):
        log.info("Signed in as %s", self.user)
        self._activity = None  # A new connection starts without one.
        for guild in self.guilds:
            await self.on_guild_join(guild)

    async def on_guild_join(self, guild):
        if guild.id != self.config.guild_id:
            log.warning("Leaving a server this bot isn't set up for: %s", guild.id)
            await guild.leave()

    # The panel

    @property
    def panel_file(self) -> Path:
        return self.config.state / "panel.json"

    def remember_panel(self, message: discord.Message) -> None:
        self.panel_file.write_text(json.dumps({"channel": message.channel.id, "message": message.id}))
        self._shown = None

    async def refresh(self) -> None:
        """Update the bot's activity and panel, and post any news. Never lets a problem reach the caller."""
        async with self._refreshing:  # In order, or an older status could look like news.
            await self._refresh()

    async def _refresh(self) -> None:
        news = []
        try:
            status = await self.manager.call("status")
            panel, activity = ui.panel(status), ui.activity_text(status)
            news = self.news.compare(status)
        except ManagerError as error:
            panel = ui.Panel(GuideEmbed("Guide Cody has a problem", esc(str(error)), FAILED))
            activity = "Not available"
        await self.show_activity(activity)
        await self.show_panel(panel)
        for embed in news:
            await self.post_news(embed)

    async def post_news(self, embed: GuideEmbed) -> bool:
        if not self.news.seen.channel:
            return False
        try:
            await self.get_partial_messageable(self.news.seen.channel).send(embed=embed)
            return True
        except discord.HTTPException:
            log.warning("Couldn't post news", exc_info=True)
            return False

    async def show_activity(self, text: str) -> None:
        if text == self._activity or not self.is_ready():
            return
        try:
            await self.change_presence(activity=discord.CustomActivity(text))
            self._activity = text
        except (discord.DiscordException, OSError):
            log.warning("Couldn't update the activity", exc_info=True)

    async def show_panel(self, panel: ui.Panel) -> None:
        if not self.panel_file.exists():
            return
        if panel.embed == self._shown:
            return
        place = json.loads(self.panel_file.read_text())
        message = self.get_partial_messageable(place["channel"]).get_partial_message(place["message"])
        try:
            await message.edit(**panel.message)
            self._shown = panel.embed
        except discord.NotFound:
            self.panel_file.unlink(missing_ok=True)
        except discord.HTTPException:
            log.warning("Couldn't update the panel", exc_info=True)

    @tasks.loop(minutes=1)
    async def keep_fresh(self):
        await self.refresh()

    @keep_fresh.before_loop
    async def wait_for_discord(self):
        await self.wait_until_ready()


async def world_names(interaction, current: str):
    if not await check(interaction):
        return []
    worlds = await interaction.client.manager.call("worlds")
    return [app_commands.Choice(name=f"{w['name']} ({ui.TYPES[w['flavour']]})", value=w["slug"])
            for w in worlds if current.lower() in w["name"].lower()][:25]


async def restorable_names(interaction, current: str):
    if not await check(interaction):
        return []
    names = await interaction.client.manager.call("restorable")
    return [app_commands.Choice(name=n, value=n) for n in names if current.lower() in n][:25]


async def backup_names(interaction, current: str):
    if not await check(interaction) or not interaction.namespace.world:
        return []
    names = await interaction.client.manager.call("backups", name=interaction.namespace.world)
    return [app_commands.Choice(name=n, value=n) for n in names if current in n][:25]


def add_commands(tree: Tree) -> None:
    owner_only = app_commands.check(is_owner)
    pick = app_commands.autocomplete(world=world_names)

    @tree.command(description="Post the control panel in this channel")
    async def panel(interaction: discord.Interaction):
        await interaction.response.defer()
        card = ui.panel(await interaction.client.manager.call("status"))
        message = await interaction.followup.send(**card.message, wait=True)
        interaction.client.remember_panel(message)

    @tree.command(description="See what is running and how to join")
    async def status(interaction: discord.Interaction):
        await ui.show_status(interaction)

    @tree.command(description="See CPU, memory and disk space on the machine")
    async def health(interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await ui.say(interaction, ui.Card(ui.health_embed(await interaction.client.manager.call("health"))))

    @tree.command(description="Start a world")
    @pick
    async def start(interaction: discord.Interaction, world: str):
        await ui.start_world(interaction, world)

    @tree.command(description="Save and stop the running world")
    async def stop(interaction: discord.Interaction):
        await ui.stop_world(interaction)

    @tree.command(description="Save the running world now")
    async def save(interaction: discord.Interaction):
        await ui.save_world(interaction)

    @tree.command(description="See or change the time in the game")
    @app_commands.choices(to=[app_commands.Choice(name=t.capitalize(), value=t)
                              for t in ("dawn", "noon", "dusk", "midnight")])
    @app_commands.describe(to="Leave this out to only see the time")
    async def time(interaction: discord.Interaction, to: str = ""):
        await ui.game_time(interaction, to)

    @tree.command(description="Make water in the running world settle, which can reduce lag")
    async def settle(interaction: discord.Interaction):
        await ui.settle_water(interaction)

    @tree.command(description="Send a message to everyone in the game")
    async def say(interaction: discord.Interaction, message: app_commands.Range[str, 1, 200]):
        await ui.say_in_game(interaction, message)

    @tree.command(description="Disconnect a player from the game (owner only)")
    @owner_only
    async def kick(interaction: discord.Interaction):
        await ui.pick_player_to_kick(interaction)

    @tree.command(description="Set or clear a world's password")
    @pick
    async def password(interaction: discord.Interaction, world: str):
        await ui.open_password(interaction, world)

    @tree.command(description="Back up a world now")
    @pick
    async def backup(interaction: discord.Interaction, world: str):
        await ui.back_up(interaction, world)

    @tree.command(description="Post crashes and mod updates in this channel (owner only)")
    @app_commands.describe(on="False stops the posts")
    @owner_only
    async def news(interaction: discord.Interaction, on: bool = True):
        await ui.set_news(interaction, on)

    @tree.command(description="Put a backup back, also of a deleted world (owner only)")
    @app_commands.autocomplete(world=restorable_names, backup=backup_names)
    @app_commands.describe(backup="The newest one if you leave this out")
    @owner_only
    async def restore(interaction: discord.Interaction, world: str, backup: str = ""):
        used = await ui.work(interaction, f"Restoring {esc(world)}", "", "restore", name=world, backup=backup)
        if used:
            await ui.announce(interaction, GuideEmbed(f"Restored {esc(world)}", f"From the backup `{used}`.", OK))

    @tree.command(description="Update one server type (owner only)")
    @app_commands.choices(server=[app_commands.Choice(name=n, value=v) for v, n in ui.TYPES.items()])
    @app_commands.describe(version="The latest one if you leave this out, otherwise e.g. 1.4.6.2 or v2026.10.3.1")
    @owner_only
    async def update(interaction: discord.Interaction, server: str, version: str = ""):
        result = await ui.work(interaction, f"Updating {ui.TYPES[server]}", "", "update",
                               flavour=server, version=version)
        if result:
            await ui.announce(interaction, GuideEmbed("Update finished", esc(result), OK))

    world_group = app_commands.Group(name="world", description="Create and browse worlds")
    mods_group = app_commands.Group(name="mods", description="Mods for tModLoader worlds")

    @world_group.command(name="create", description="Create a new world")
    async def world_create(interaction: discord.Interaction):
        await ui.open_new_world(interaction)

    @world_group.command(name="import", description="Upload a world you made in singleplayer")
    async def world_import(interaction: discord.Interaction):
        await interaction.response.send_modal(ui.ImportPopup())

    @world_group.command(name="list", description="Browse saved worlds")
    async def world_list(interaction: discord.Interaction):
        await ui.pick_world(interaction)

    @world_group.command(name="delete", description="Delete a world, keeping a last backup (owner only)")
    @pick
    @owner_only
    async def world_delete(interaction: discord.Interaction, world: str):
        await ui.ask_to_delete(interaction, world)

    @mods_group.command(name="set", description="Choose a world's mods by Steam Workshop ID")
    @pick
    async def mods_set(interaction: discord.Interaction, world: str):
        await ui.open_mods(interaction, world)

    @mods_group.command(name="copy", description="Use the same mods as another world")
    @app_commands.describe(world="The world to change. You pick the one to copy from next")
    @pick
    async def mods_copy(interaction: discord.Interaction, world: str):
        await ui.copy_mods(interaction, world)

    @mods_group.command(name="list", description="See a world's mods, with links to install them")
    @pick
    async def mods_list(interaction: discord.Interaction, world: str):
        await ui.list_mods(interaction, world)

    @mods_group.command(name="storage-key", description="Get Magic Storage's admin key (owner only)")
    @owner_only
    async def mods_storage_key(interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        key = await interaction.client.manager.call("storage_key")
        text = f"`{key}`\nType /msreqop in the game's chat, then enter this. It changes when the server restarts."
        await ui.say(interaction, ui.Card(GuideEmbed("Magic Storage admin key", text)))

    tree.add_command(world_group)
    tree.add_command(mods_group)
