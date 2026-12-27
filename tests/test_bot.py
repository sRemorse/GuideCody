"""Drives the real commands, buttons and pop-ups against a real manager service."""

import threading
from datetime import timedelta
from types import SimpleNamespace

import discord
import pytest
from guidecody_bot import embeds, ui
from guidecody_bot.client import Config, GuideCodyBot
from guidecody_bot.embeds import GuideEmbed, clip
from guidecody_bot.manager import Manager, ManagerError
from guidecody_bot.news import News

from guidecody.service import make_server
from tests.test_guidecody import TWLD, install_mod, make_wld

TOKEN = "t" * 32
GUILD, ROLE, OWNER = 10, 20, 30


class Recorder:
    """Records what a person would see. `seen` holds (kind, private, view or pop-up), `embeds` the embeds."""

    def __init__(self, bot, user_id=1, roles=(ROLE,), guild_id=GUILD, expired=False, pressed=False):
        self.client, self.guild_id, self.seen, self.embeds, self._done = bot, guild_id, [], [], False
        self.extras, self.edits = {}, 0
        self.type = discord.InteractionType.component if pressed else discord.InteractionType.application_command
        self.inherited = None
        self.guild = SimpleNamespace(owner_id=OWNER)
        self.namespace = SimpleNamespace(world="")
        self.user = object.__new__(discord.Member)
        self.user._user = SimpleNamespace(
            id=user_id, global_name="Bea", name="bea", avatar=SimpleNamespace(url="https://x.test/a.png"))
        self.user.nick = self.user._avatar = None
        self.user._roles = discord.utils.SnowflakeList(roles)
        self.user.guild = SimpleNamespace(get_role=lambda i: SimpleNamespace(id=i))
        self.response = SimpleNamespace(is_done=lambda: self._done, defer=self._defer,
                                        send_message=self._send, send_modal=self._modal)
        self.expired = expired
        self.followup = SimpleNamespace(send=self._followup)
        self.channel_id = 7
        self.channel = SimpleNamespace(send=self._channel)

    async def _defer(self, ephemeral=False):
        self._done = True
        # Discord makes the first reply after a command's defer as private as the defer was.
        if self.type is discord.InteractionType.application_command:
            self.inherited = ephemeral

    async def _send(self, embed, view=None, ephemeral=False, wait=False):
        self._done = True
        if self.inherited is not None:
            ephemeral, self.inherited = self.inherited, None
        embed.to_dict()
        assert len(embed) <= 6000 and len(embed.title) <= 256
        assert all(f.value and len(f.value) <= 1024 for f in embed.fields)
        if view:
            view.to_components()
        self.embeds.append(embed)
        self.seen.append(("message", ephemeral, view))

    async def _followup(self, **options):
        if not self.expired or not self.seen:
            await self._send(**options)
            return SimpleNamespace(edit=self._edit)
        raise discord.HTTPException(SimpleNamespace(status=401, reason="expired"), "Invalid Webhook Token")

    async def _edit(self, embed):
        if self.expired:
            raise discord.HTTPException(SimpleNamespace(status=401, reason="expired"), "Invalid Webhook Token")
        self.embeds[-1] = embed
        self.edits += 1

    async def _channel(self, embed):
        self.embeds.append(embed)
        self.seen.append(("channel", False, None))

    async def _modal(self, modal):
        modal.to_dict()
        self._done = True
        self.seen.append(("modal", True, modal))

    @property
    def text(self):
        return "\n".join(str(part) for e in self.embeds for part in
                         (e.title, e.description, *(f"{f.name}: {f.value}" for f in e.fields), e.footer.text))

    def button(self, label):
        view = self.seen[-1][2]
        return next(i for i in view.children if isinstance(i, ui.Do) and i.label == label)


@pytest.fixture
async def bot(cody, tmp_path):
    server = make_server(cody, TOKEN, ("127.0.0.1", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    manager = Manager(f"http://127.0.0.1:{server.server_port}", TOKEN)
    bot = GuideCodyBot(Config(GUILD, ROLE, state=tmp_path), manager)
    yield bot
    await manager.close()
    server.shutdown()
    server.server_close()


async def run(bot, name, who=None, **arguments):
    """Go through the same access check and callback that Discord would trigger."""
    who = who or Recorder(bot)
    command = bot.tree.get_command(name.split()[0])
    if " " in name:
        command = command.get_command(name.split()[1])
    if await bot.tree.interaction_check(who):
        try:
            for check in command.checks:
                if not check(who):
                    raise discord.app_commands.CheckFailure
            await command.callback(who, **arguments)
        except Exception as error:
            await bot.tree.on_error(who, error)
    return who


def fill(popup, **values):
    for name, value in values.items():
        getattr(popup, name)._value = value


async def new_world(bot, name, flavour="vanilla"):
    who = await run(bot, "world create")
    popup = who.seen[0][2]
    fill(popup, name=name, flavour=flavour, size="small", difficulty="expert", seed="")
    submit = Recorder(bot, pressed=True)
    await popup.on_submit(submit)
    return submit


@pytest.mark.parametrize("options", [
    {"roles": ()}, {"roles": (99,)}, {"guild_id": 11}, {"user_id": OWNER, "roles": ()}])
async def test_everything_is_refused_without_the_role_in_the_right_server(bot, options):
    who = await run(bot, "stop", Recorder(bot, **options))
    assert "You don't have the role" in who.text and who.seen[0][1]
    for view in (ui.Panel(), ui.Card(GuideEmbed("x")), ui.NewWorldPopup()):
        assert not await view.interaction_check(Recorder(bot, **options))
    for view in (ui.Panel(), ui.Card(GuideEmbed("x")), ui.NewWorldPopup()):
        assert await view.interaction_check(Recorder(bot))


async def test_create_start_and_stop_through_the_ui(bot, cody):
    created = await new_world(bot, "My *World*")
    assert "Created My \\*World\\*" in created.text and created.seen[-1][1]
    who = Recorder(bot, pressed=True)
    await created.button("Start").callback(who)
    assert "Nobody online" in who.text and who.seen[-1][1] is False
    assert cody.server("vanilla").up
    who = await run(bot, "stop")
    assert "Stopped My" in who.text and who.seen[-1][1] is False
    assert not cody.server("vanilla").up


async def test_stop_asks_first_when_people_are_playing(bot, cody):
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    cody.server("vanilla").online = ["Ada"]
    who = await run(bot, "stop")
    assert "Ada" in who.text and cody.server("vanilla").up
    await who.button("Stop anyway").callback(Recorder(bot))
    assert not cody.server("vanilla").up


async def test_only_the_owner_can_switch_away_from_players(bot, cody):
    await new_world(bot, "One")
    await new_world(bot, "Two", "tmodloader")
    await run(bot, "start", world="one")
    cody.server("vanilla").online = ["Ada"]
    friend = await run(bot, "start", world="two")
    assert "Wait until" in friend.text and cody.server("vanilla").up
    owner = await run(bot, "start", Recorder(bot, user_id=OWNER), world="two")
    await owner.button("Switch anyway").callback(Recorder(bot, user_id=OWNER))
    assert cody.server("tmodloader").up


async def test_starting_is_one_public_message_that_turns_into_the_result(bot):
    await new_world(bot, "Home")
    who = await run(bot, "start", world="home")
    assert [private for _, private, _ in who.seen] == [False]
    assert who.edits == 1 and "Home is running" in who.text and "Starting" not in who.text


async def test_changing_mods_of_an_existing_world_warns_first(bot, cody, monkeypatch):
    for place in ("mods", "core"):
        monkeypatch.setattr(f"guidecody.{place}.look_up", lambda ids: {i: f"Mod {i}" for i in ids})
    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    monkeypatch.setattr(cody, "_check_mods_loaded", lambda world: None)
    install_mod(cody, "1000001", "One", [])
    install_mod(cody, "1000002", "Two", [])
    await new_world(bot, "Modded", "tmodloader")

    async def submit(ids):
        popup = (await run(bot, "mods set", world="modded")).seen[0][2]
        fill(popup, ids=ids)
        who = Recorder(bot, pressed=True)
        await popup.on_submit(who)
        return who

    assert "1 mods set" in (await submit("1000001")).text  # Not generated yet, so nothing to warn about.
    await run(bot, "start", world="modded")
    who = await submit("1000002")
    assert "already exists" in who.text and "Mod 1000001" in who.text and "Mod 1000002" in who.text
    assert cody.store.get("modded").mods == ["1000001"]
    done = Recorder(bot, pressed=True)
    await who.button("Change the mods").callback(done)
    assert cody.store.get("modded").mods == ["1000002"] and "next time the world starts" in done.text


async def test_importing_a_modded_world(bot, cody, monkeypatch):
    popup = (await run(bot, "world import")).seen[0][2]

    def upload(name, data):
        async def read():
            return data
        return SimpleNamespace(filename=name, size=len(data), read=read)
    popup.files._values = [upload("a.wld", make_wld()), upload("a.twld", TWLD)]
    fill(popup, name="")
    who = Recorder(bot, pressed=True)
    await popup.on_submit(who)
    assert "Imported Our World" in who.text and "Set the mods" in who.text and "Expert" in who.text
    # Its mods were there when it was made, so setting them the first time isn't a change to warn about.
    monkeypatch.setattr("guidecody.core.look_up", lambda ids: {i: f"Mod {i}" for i in ids})
    assert not cody.compare_mods("our-world", "1000001")["played"]


async def test_updates_and_restores_are_owner_only(bot):
    for name, arguments in (("update", {"server": "vanilla", "version": "1.4.6.2"}), ("restore", {"world": "x"})):
        assert "Only the server's owner" in (await run(bot, name, **arguments)).text
    who = await run(bot, "update", Recorder(bot, user_id=OWNER), server="vanilla", version="1.4.6.2")
    assert "next start" in who.text


async def test_health_shows_the_machine_and_warns_when_it_is_full(bot, cody, monkeypatch, tmp_path):
    (tmp_path / "stat").write_text("cpu  10 0 10 80 0 0 0 0 0 0\ncpu0 1 2 3\n")
    (tmp_path / "meminfo").write_text("MemTotal: 6291456 kB\nMemFree: 1 kB\nMemAvailable: 4194304 kB\n")
    monkeypatch.setattr("guidecody.health.HOST", tmp_path)
    monkeypatch.setattr("guidecody.health.cpu", lambda: 25.0)
    monkeypatch.setattr("guidecody.health.disk", lambda folder: {"free": 45 * 1024 ** 3, "total": 60 * 1024 ** 3})
    assert "Game server: Not running" in (await run(bot, "health")).text
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    who = await run(bot, "health")
    for part in ("CPU: 25%", "Memory: 2.0 GB of 6.0 GB", "Disk: 45.0 GB free of 60.0 GB", "12% CPU\n1.5 GB memory",
                 "looks fine"):
        assert part in who.text
    monkeypatch.setattr("guidecody.health.disk", lambda folder: {"free": 1024 ** 3, "total": 60 * 1024 ** 3})
    assert "Disk space is running low" in (await run(bot, "health")).text


async def test_news_tells_a_crash_once_and_when_it_is_over(tmp_path):
    news = News(tmp_path / "news.json")

    def look(started_at, unplanned=False, players=(), world="Home"):
        status = {"running": True, "world": world, "players": players, "started_at": started_at, "unplanned": unplanned}
        return [embed.title for embed in news.compare(status)]

    assert look(1, True) == []  # The first look has nothing to compare with.
    news = News(tmp_path / "news.json")  # The bot restarted, perhaps along with the machine.
    assert look(2, True, None) == ["Home went down"]
    assert look(3, True, None) == []  # Once is enough while it keeps crashing.
    assert look(3, True) == ["Home is back"]
    assert look(3, True) == []
    assert look(4) == look(5, world="Other") == []  # Someone restarted it, then switched worlds.
    assert news.compare({"running": False}) == []


async def test_news_is_posted_where_the_owner_asked(bot, cody, monkeypatch):
    posts = []

    async def send(embed):
        posts.append(embed.title)
    monkeypatch.setattr(bot, "get_partial_messageable", lambda channel: SimpleNamespace(send=send))
    assert "Only the server's owner" in (await run(bot, "news")).text
    await new_world(bot, "Home")
    await run(bot, "start", world="home")

    async def crash():
        cody.server("vanilla").started += timedelta(minutes=5)
        await bot.refresh()
    await crash()
    assert posts == []
    who = await run(bot, "news", Recorder(bot, user_id=OWNER))
    assert "News is on" in who.text and "Server news" in who.text
    await crash()
    assert posts == ["Home went down", "Home is back"]
    await run(bot, "news", Recorder(bot, user_id=OWNER), on=False)
    await crash()
    assert len(posts) == 2


async def test_a_start_posts_mod_updates_only_when_there_are_some(bot, cody, monkeypatch):
    posts = []

    async def send(embed):
        posts.append(embed)
    monkeypatch.setattr(bot, "get_partial_messageable", lambda channel: SimpleNamespace(send=send))
    monkeypatch.setattr("guidecody.mods.look_up", lambda ids: dict.fromkeys(ids, ""))
    monkeypatch.setattr(cody, "_check_mods_loaded", lambda world: None)
    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    install_mod(cody, "1000001", "One", [])
    await new_world(bot, "Modded", "tmodloader")
    cody.set_mods("modded", "1000001")
    await run(bot, "news", Recorder(bot, user_id=OWNER))
    await run(bot, "start", world="modded")
    cody.stop()
    assert posts == []
    monkeypatch.setattr(cody.mods, "download", lambda ids: install_mod(cody, "1000001", "One", [], version="2.0"))
    await run(bot, "start", world="modded")
    assert [p.title for p in posts] == ["Mods updated on Modded"] and "One: 1.0 to 2.0" in posts[0].description


async def test_copying_mods_from_another_world(bot, cody, monkeypatch):
    for place in ("mods", "core"):
        monkeypatch.setattr(f"guidecody.{place}.look_up", lambda ids: {i: f"Mod {i}" for i in ids})
    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    install_mod(cody, "1000001", "One", [])
    new = await new_world(bot, "Second", "tmodloader")
    pressed = Recorder(bot, pressed=True)
    with pytest.raises(ManagerError, match="No other world"):
        await new.button("Copy mods").callback(pressed)
    await new_world(bot, "First", "tmodloader")
    cody.set_mods("first", "1000001")
    who = await run(bot, "mods copy", world="second")
    menu = who.seen[-1][2].children[0]
    menu._values = ["first"]
    picked = Recorder(bot, pressed=True)
    await menu.callback(picked)
    assert "1 mods set" in picked.text and cody.store.get("second").mods == ["1000001"]


async def test_deleting_asks_first_and_is_owner_only(bot, cody):
    await new_world(bot, "Home")
    assert "Only the server's owner" in (await run(bot, "world delete", world="home")).text
    who = await run(bot, "world delete", Recorder(bot, user_id=OWNER), world="home")
    assert "Delete Home?" in who.text and cody.store.get("home")
    done = Recorder(bot, user_id=OWNER, pressed=True)
    await who.button("Delete").callback(done)
    assert "Deleted Home" in done.text and cody.store.all() == []


async def test_console_commands_reach_the_running_game(bot, cody, monkeypatch):
    monkeypatch.setattr("guidecody.core.time.sleep", lambda seconds: None)
    monkeypatch.setattr(cody, "_save_now", lambda server: server.type("save"))
    assert "Nothing is running" in (await run(bot, "time", to="noon")).text
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    server = cody.server("vanilla")
    seen = await run(bot, "time")
    assert "It's 12:00 PM" in seen.text and seen.seen[-1][1]
    changed = await run(bot, "time", to="noon")
    assert "now noon" in changed.text and "Asked for by Bea" in changed.text and not changed.seen[-1][1]
    assert "settling" in (await run(bot, "settle")).text
    assert "Saved Home" in (await run(bot, "save")).text
    assert "Sent" in (await run(bot, "say", message="Boss\nexit *time*")).text
    assert server.typed == ["time", "noon", "time", "settle", "save", "say Bea: Boss exit *time*"]


async def test_kicking_is_owner_only_and_picks_from_who_is_online(bot, cody, monkeypatch):
    monkeypatch.setattr("guidecody.core.time.sleep", lambda seconds: None)
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    assert "Nobody is online" in (await run(bot, "kick", Recorder(bot, user_id=OWNER))).text
    cody.server("vanilla").online = ["Alex", "Red Potion"]
    assert "Only the server's owner" in (await run(bot, "kick")).text
    who = await run(bot, "kick", Recorder(bot, user_id=OWNER))
    menu = next(item for item in who.seen[-1][2].children if isinstance(item, ui.Menu))
    assert [option.label for option in menu.options] == ["Alex", "Red Potion"]
    done = Recorder(bot, user_id=OWNER, pressed=True)
    await menu.action(done, "Red Potion")
    assert "Kicked Red Potion" in done.text and cody.server("vanilla").online == ["Alex"]


async def test_storage_key_is_private_and_owner_only(bot, cody):
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    assert "Only the server's owner" in (await run(bot, "mods storage-key")).text
    assert "no key yet" in (await run(bot, "mods storage-key", Recorder(bot, user_id=OWNER))).text
    cody.server("vanilla").lines = ["=====", "Server Operator/Administrator Key: EXAMPLEKEY", "====="]
    who = await run(bot, "mods storage-key", Recorder(bot, user_id=OWNER))
    assert "EXAMPLEKEY" in who.text and who.seen[-1][1]


async def test_password_never_appears_in_a_message(bot, cody):
    await new_world(bot, "Home")
    popup = (await run(bot, "password", world="home")).seen[0][2]
    fill(popup, password="hunter2")
    who = Recorder(bot)
    await popup.on_submit(who)
    assert cody.store.get("home").password == "hunter2"
    assert "hunter2" not in who.text and who.seen[-1][1]
    assert "hunter2" not in (await run(bot, "status")).text


async def test_result_still_arrives_after_discords_time_limit(bot):
    await new_world(bot, "Home")
    who = await run(bot, "start", Recorder(bot, expired=True), world="home")
    assert [kind for kind, _, _ in who.seen][-1] == "channel"


async def test_mod_errors_reach_the_person(bot):
    await new_world(bot, "Modded", "tmodloader")
    popup = (await run(bot, "mods set", world="modded")).seen[0][2]
    fill(popup, ids="calamity")
    who = Recorder(bot, pressed=True)
    try:
        await popup.on_submit(who)
    except ManagerError as error:
        await popup.on_error(who, error)
    assert "isn't a Workshop ID" in who.text
    await new_world(bot, "Plain")
    assert "vanilla world" in (await run(bot, "mods set", world="plain")).text


async def test_service_needs_the_token_and_hides_private_methods(bot):
    wrong = Manager(bot.manager.url, "nope")
    with pytest.raises(ManagerError, match="token"):
        await wrong.call("status")
    await wrong.close()
    for name in ("_cody", "__init__", "nothing"):
        with pytest.raises(ManagerError, match="Unknown"):
            await bot.manager.call(name)


async def test_commands_and_panel_are_valid_for_discord(bot):
    names = {c.name for c in bot.tree.get_commands()}
    assert names == {"panel", "status", "health", "start", "stop", "password", "backup", "restore", "update",
                     "world", "mods", "news", "save", "time", "settle", "say", "kick"}
    for command in bot.tree.get_commands():
        command.to_dict(bot.tree)
    assert ui.Panel().is_persistent()


async def test_long_lists_fit_and_never_split_a_line(bot):
    lines = [f"- [Mod {n}](<{ui.WORKSHOP}{n}>)" for n in range(200)]
    shown = clip("\n".join(lines)).splitlines()
    assert shown[-1] == "…" and all(line in lines for line in shown[:-1])


def test_each_colour_means_one_thing():
    colours = [embeds.OK, embeds.INFO, embeds.BUSY, embeds.ASK, embeds.FAILED, embeds.IDLE]
    assert len(set(colours)) == len(colours)
    assert GuideEmbed("Done", colour=embeds.OK).title == "Done"


async def test_status_embed_shows_how_to_join(bot, cody):
    await new_world(bot, "Home")
    who = await run(bot, "start", world="home")
    for part in ("Home is running", "Port: `7777`", "Password: 🔓 None", "Players · 0/8: Nobody online",
                 "Vanilla 1.4.6.1 · started <t:", "Last saved at <t:", "Asked for by Bea"):
        assert part in who.text


async def test_activity_shows_the_world_and_player_count(bot, cody, monkeypatch):
    shown = []

    async def change(activity):
        shown.append(activity.name)
    monkeypatch.setattr(bot, "change_presence", change)
    monkeypatch.setattr(bot, "is_ready", lambda: True)
    await bot.refresh()
    await bot.refresh()
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    cody.server("vanilla").online = ["Alex", "Bea"]
    await bot.refresh()
    assert shown == ["No server running", "Home: 0/8 players", "Home: 2/8 players"]


async def test_panel_is_posted_remembered_and_kept_current(bot, cody, monkeypatch):
    edits = []

    async def edit(embed, view):
        stop = next(button for button in view.children if button.label == "Stop")
        edits.append((embed.title, stop.disabled))

    place = SimpleNamespace(get_partial_message=lambda i: SimpleNamespace(edit=edit))
    monkeypatch.setattr(bot, "get_partial_messageable", lambda i: place)
    who = Recorder(bot)
    send = who.followup.send

    async def sent(**options):
        await send(**options)
        return SimpleNamespace(id=5, channel=SimpleNamespace(id=6))
    who.followup.send = sent
    await run(bot, "panel", who)
    assert who.button("Worlds") and "Nothing is running" in who.text
    await bot.refresh()
    await bot.refresh()
    await new_world(bot, "Home")
    await run(bot, "start", world="home")
    await run(bot, "stop")
    assert edits == [("Nothing is running", True), ("Home is running", False), ("Nothing is running", True)]
    assert "**Home**" in bot._shown.description and "every minute" in bot._shown.footer.text
