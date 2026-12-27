import io
import json
import os
import struct
import zipfile
import zlib
from datetime import timedelta

import pytest

from guidecody import GuideCodyError, health
from guidecody.cli import main
from guidecody.core import server_config
from guidecody.mods import parse_ids, read_tmod
from guidecody.runtimes import display_version, newest_vanilla, normalise_version
from guidecody.servers import Server


def world_text(cody, slug):
    return (cody.settings.worlds / slug / "Worlds" / f"{slug}.wld").read_text()


def test_world_is_only_autocreated_once(cody):
    world = cody.create("My World", "vanilla", seed="abc")
    assert "autocreate=2" in server_config(cody.settings, world, "x")
    world = cody.start("my world")
    config = server_config(cody.settings, world, "x")
    assert "autocreate=" not in config and "seed=" not in config
    # A reboot relaunches from the file on disk, so that has to be the same.
    assert (cody.settings.run / "vanilla/serverconfig.txt").read_text().count("autocreate=") == 0


def test_missing_world_file_is_an_error_not_a_new_world(cody):
    cody.create("Lost", "vanilla")
    cody.start("lost")
    cody.stop()
    (cody.settings.worlds / "lost/Worlds/lost.wld").unlink()
    with pytest.raises(GuideCodyError, match="missing"):
        cody.start("lost")


def test_switching_worlds_waits_for_players_unless_forced(cody):
    cody.create("One", "vanilla")
    cody.create("Two", "tmodloader")
    cody.start("one")
    cody.server("vanilla").online = ["Ada"]
    with pytest.raises(GuideCodyError, match="Ada"):
        cody.start("two")
    cody.start("two", force=True)
    assert not cody.server("vanilla").up and cody.server("tmodloader").up


def test_failed_update_puts_back_version_and_world(cody):
    cody.create("Home", "vanilla")
    cody.start("home")
    before = world_text(cody, "home")
    cody.broken.add("1462")
    assert "didn't start" in cody.update("vanilla", "1.4.6.2")
    assert cody.runtimes.state("vanilla").current == "1461"
    # Only the relaunch on the old version touched the file, not the failed new one.
    assert world_text(cody, "home") == before + "1461 "
    assert cody.server("vanilla").up


def test_updating_one_type_leaves_the_other_running(cody):
    cody.create("Home", "vanilla")
    cody.start("home")
    cody.server("vanilla").online = ["Ada"]
    assert "next start" in cody.update("tmodloader", "v2026.12.1.0")
    assert cody.server("vanilla").up


def test_restore_can_be_undone_and_backups_are_capped(cody):
    cody.create("Home", "vanilla")
    for _ in range(5):
        cody.start("home")
        cody.stop()
    world = cody.store.get("home")
    assert len(cody.store.backups(world.slug)) == 3
    oldest = cody.store.backups(world.slug)[-1].name
    after = world_text(cody, "home")
    cody.restore("home", oldest)
    assert world_text(cody, "home") != after
    cody.restore("home")
    assert world_text(cody, "home") == after


def text(value):
    data = value.encode()
    assert len(data) < 128
    return bytes([len(data)]) + data


def make_wld(name="Our World", width=6400, mode=1, version=279):
    header = text(name) + text("seed") + bytes(48) + struct.pack("<ii", width, mode)
    start = struct.pack("<i", version) + b"relogic\x02" + bytes(12) + struct.pack("<h", 1)
    return start + struct.pack("<i", len(start) + 4) + header


def make_zip(**files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(f"Worlds/{name.replace('_', '.')}", content)
    return data.getvalue()


TWLD = b"\x1f\x8b modded"


def test_imported_world_keeps_its_files_and_is_never_generated_again(cody):
    world = cody.import_world({"w.zip": make_zip(Our_wld=make_wld(), Our_twld=TWLD, Our_wld_bak=b"old")})
    assert (world.slug, world.flavour, world.size, world.difficulty) == ("our-world", "tmodloader", "medium", "expert")
    files = cody.settings.worlds / "our-world" / "Worlds"
    assert (files / "our-world.wld").read_bytes() == make_wld() and (files / "our-world.twld").read_bytes() == TWLD
    assert "autocreate" not in server_config(cody.settings, cody.store.get("our-world"), "x")
    plain = cody.import_world({"a.wld": make_wld(width=8400, mode=2)}, "Plain")
    assert (plain.slug, plain.flavour, plain.size, plain.difficulty) == ("plain", "vanilla", "large", "master")


@pytest.mark.parametrize("uploads, reason", [
    ({"a.twld": TWLD}, "no .wld"),
    ({"a.txt": b"x"}, "no .wld"),
    ({"a.wld": b"nonsense"}, "isn't a Terraria world"),
    ({"a.wld": make_wld()[:60]}, "damaged"),
    ({"a.wld": make_wld(version=194)}, "before Terraria 1.4"),
    ({"a.wld": make_wld(), "a.twld": b"x"}, "damaged"),
    ({"a.wld": make_wld(), "b.wld": make_wld()}, "more than one"),
    ({"a.zip": b"x"}, "Couldn't read"),
])
def test_bad_imports_are_refused_and_leave_nothing(cody, uploads, reason):
    with pytest.raises(GuideCodyError, match=reason):
        cody.import_world(uploads)
    assert cody.store.all() == []


def test_automatic_backups_need_players_and_time_and_keep_their_own_count(cody, monkeypatch):
    world = cody.create("Home", "vanilla")
    cody.start("home")
    server = cody.server("vanilla")
    monkeypatch.setattr(cody, "_save_now", lambda server: None)
    server.online = ["Bea"]
    assert "auto" in cody.backup_if_due()  # The first start has nothing to back up, so there is none yet.
    assert cody.backup_if_due() == ""

    def pass_time():
        for path in cody.store.backups(world.slug):
            day, rest = path.name.split("-", 1)
            path.rename(path.with_name(f"{int(day) - 10000}-{rest}"))
    pass_time()
    server.online = []
    assert cody.backup_if_due() == ""
    server.online = ["Bea"]
    cody.backup("home")
    for _ in range(5):
        pass_time()
        assert cody.backup_if_due()
    names = [path.name for path in cody.store.backups(world.slug)]
    assert sum("auto" in name for name in names) == 3 and len(names) == 4
    pass_time()
    cody.stop(force=True)
    assert cody.backup_if_due() == ""


def test_deleting_keeps_a_backup_that_brings_the_world_back(cody):
    cody.create("Home", "vanilla", password="hunter2")
    cody.start("home")
    with pytest.raises(GuideCodyError, match="Stop Home"):
        cody.delete("home")
    cody.stop()
    before = world_text(cody, "home")
    cody.delete("home")
    assert cody.store.all() == [] and not cody.store.folder("home").exists()
    assert cody.store.restorable() == ["home"]
    cody.restore("Home")
    assert world_text(cody, "home") == before and cody.store.get("home").password == "hunter2"
    with pytest.raises(GuideCodyError, match="no backups"):
        cody.restore("../..")


def test_status_tells_a_restart_by_docker_from_our_own(cody):
    cody.create("Home", "vanilla")
    cody.start("home")
    assert cody.status()["unplanned"] is False
    cody.server("vanilla").started += timedelta(minutes=5)
    assert cody.status()["unplanned"] is True
    cody.stop()
    cody.start("home")
    assert cody.status()["unplanned"] is False


def test_status_shows_saves_made_since_the_start(cody):
    cody.create("Home", "vanilla")
    cody.start("home")
    file, started = cody.store.world_file(cody.store.get("home")), cody.server("vanilla").started.timestamp()
    os.utime(file, (started - 60, started - 60))
    assert cody.status()["saved_at"] is None
    os.utime(file, (started + 600, started + 600))
    assert cody.status()["saved_at"] == started + 600


def test_start_updates_mods_and_says_which(cody, monkeypatch):
    monkeypatch.setattr("guidecody.mods.look_up", lambda ids: dict.fromkeys(ids, ""))
    monkeypatch.setattr(cody, "_check_mods_loaded", lambda world: None)
    install_mod(cody, "1000001", "One", [])
    cody.create("Modded", "tmodloader")

    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    cody.set_mods("modded", "1000001")
    assert cody.start("modded").mod_updates == {}
    cody.stop()
    monkeypatch.setattr(cody.mods, "download", lambda ids: install_mod(cody, "1000001", "One", [], version="2.0"))
    assert cody.start("modded").mod_updates == {"One": ["1.0", "2.0"]}
    cody.stop()
    assert cody.start("modded").mod_updates == {}


def test_health_figures(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "HOST", tmp_path)
    assert health.cpu(0) is None and health.memory() is None  # Without the files from compose.yaml.
    (tmp_path / "stat").write_text("cpu  10 5 10 70 5 0 0 0 9 9\n")
    assert health.busy_and_total() == (25, 100)
    (tmp_path / "meminfo").write_text("MemTotal: 6291456 kB\nMemFree: 1 kB\nMemAvailable: 6290628 kB\n")
    assert health.memory() == {"used": 828 * 1024, "total": 6 * 1024 ** 3}
    (tmp_path / "cgroup").mkdir()  # Only a Proxmox container has these, and there they are the ones to trust.
    (tmp_path / "cgroup/memory.current").write_text("2000000000\n")
    (tmp_path / "cgroup/memory.stat").write_text("anon 1100000000\nfile 800000000\n")
    assert health.memory() == {"used": 1_200_000_000, "total": 6 * 1024 ** 3}
    stats = {"read": "2026-01-01T00:00:02.000000001Z", "preread": "2026-01-01T00:00:01.000000001Z",
             "cpu_stats": {"cpu_usage": {"total_usage": 2_500_000_000}},
             "precpu_stats": {"cpu_usage": {"total_usage": 1_000_000_000}},
             "memory_stats": {"usage": 1000, "stats": {"inactive_file": 400}}}
    assert health.container_usage(stats, 3) == {"cpu": 50, "memory": 600}


def test_a_second_change_is_refused(cody):
    with cody.lock(), pytest.raises(GuideCodyError, match="busy"):
        cody.create("Late", "vanilla")


@pytest.mark.parametrize("bad", ["../../etc", "a\nport=1", "", "---", "x" * 28])
def test_names_cannot_escape_or_inject(cody, bad):
    try:
        world = cody.create(bad, "vanilla")
    except GuideCodyError:
        return
    assert cody.store.folder(world.slug).parent == cody.settings.worlds


def test_password_cannot_add_settings_and_is_private(cody):
    cody.create("Home", "vanilla")
    with pytest.raises(GuideCodyError):
        cody.set_password("home", "x\nmaxplayers=255")
    cody.set_password("home", "secret")
    assert (cody.settings.worlds / "home/world.json").stat().st_mode & 0o077 == 0


def test_parse_ids():
    link = "https://steamcommunity.com/sharedfiles/filedetails/?id=2824688072&searchtext="
    assert parse_ids(f"2824688072, {link}\n2824688266") == ["2824688072", "2824688266"]
    for bad in ("calamity", "https://example.com/?id=abc", "12; rm"):
        with pytest.raises(GuideCodyError):
            parse_ids(bad)


def make_tmod(path, name, needs, compress, version="1.0"):
    info = b"".join([text("author"), text("me" * 40), text("modReferences"), *map(text, needs), text(""),
                     text("!hideCode"), text("side"), b"\x01", text("version"), text("1.0"), text("")])
    stored = info
    if compress:
        deflate = zlib.compressobj(wbits=-15)
        stored = deflate.compress(info) + deflate.flush()
    body = text(name) + text(version) + struct.pack("<i", 2)
    body += text("icon.png") + struct.pack("<ii", 3, 3)
    body += text("Info") + struct.pack("<ii", len(info), len(stored)) + b"abc" + stored
    path.write_bytes(b"TMOD" + text("2026.10.3.1") + bytes(276) + struct.pack("<i", len(body)) + body)


def install_mod(cody, mod_id, name, needs, compress=False, version="1.0"):
    folder = cody.mods.content(mod_id) / "2026.10"
    folder.mkdir(parents=True, exist_ok=True)
    make_tmod(folder / f"{name}.tmod", name, needs, compress, version)


def test_mods_are_enabled_by_internal_name_and_dependencies_checked(cody, monkeypatch):
    monkeypatch.setattr("guidecody.mods.look_up", lambda ids: {i: "" for i in ids})
    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    install_mod(cody, "1000001", "BigMod", ["Library@1.2"], compress=True)
    install_mod(cody, "1000002", "Library", [])
    cody.create("Modded", "tmodloader")
    with pytest.raises(GuideCodyError, match=r"Library \(needed by BigMod\)"):
        cody.set_mods("modded", "1000001")
    assert cody.store.get("modded").mods == []
    cody.set_mods("modded", "1000001 1000002")
    enabled = json.loads((cody.settings.worlds / "modded/Mods/enabled.json").read_text())
    assert enabled == ["BigMod", "Library"]
    cody.create("Plain", "vanilla")
    with pytest.raises(GuideCodyError, match="vanilla"):
        cody.set_mods("plain", "1000001")


def test_broken_mod_file_is_reported(tmp_path):
    (tmp_path / "x.tmod").write_bytes(b"TMOD\x05ab")
    with pytest.raises(GuideCodyError, match="x.tmod"):
        read_tmod(tmp_path / "x.tmod")


def test_versions():
    assert normalise_version("vanilla", "1.4.6.2") == "1462"
    assert display_version("vanilla", "1462") == "1.4.6.2"
    assert normalise_version("tmodloader", "2026.10.3.1") == "v2026.10.3.1"
    with pytest.raises(GuideCodyError):
        normalise_version("tmodloader", "../../x")
    assert newest_vanilla('["terraria-server-1449.zip","terraria-server-1462.zip"]') == "1462"
    assert newest_vanilla('["terraria-server-14410.zip","terraria-server-1449.zip"]') == "14410"


def test_a_mod_that_does_not_load_stops_the_start(cody, monkeypatch):
    monkeypatch.setattr("guidecody.mods.look_up", lambda ids: {i: "" for i in ids})
    monkeypatch.setattr(cody.mods, "download", lambda ids: None)
    install_mod(cody, "1000001", "BigMod", [])
    cody.create("Modded", "tmodloader")
    cody.set_mods("modded", "1000001")
    log = cody.runtimes.folder("tmodloader", "v2026.10.3.1") / "tModLoader-Logs/server.log"
    log.parent.mkdir(parents=True)
    log.write_text("[tML]: Adding Content: ModLoader (tModLoader) v2026.10.3.1")
    with pytest.raises(GuideCodyError, match="couldn't load: BigMod"):
        cody.start("modded")
    assert not cody.server("tmodloader").up
    log.write_text("[tML]: Adding Content: BigMod (Big Mod) v1.0")
    assert cody.start("modded").generated


@pytest.mark.parametrize("arguments", [[], ["help"], ["--help"]])
def test_help_lists_every_command(arguments, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["guidecody", *arguments])
    try:
        assert main() == 0
    except SystemExit as stop:
        assert stop.code == 0
    shown = capsys.readouterr().out
    assert "upgrade" in shown and "start a world" in shown and "    serve " not in shown


def test_a_line_break_never_reaches_the_console():
    server = object.__new__(Server)
    with pytest.raises(GuideCodyError, match="line breaks"):
        server.type("say hi\nexit-nosave")


def test_time_can_be_shown_without_changing_it(cody, monkeypatch, capsys):
    cody.create("Home", "vanilla")
    cody.start("home")
    monkeypatch.setattr("guidecody.cli.GuideCody", lambda: cody)
    monkeypatch.setattr("sys.argv", ["guidecody", "time"])
    assert main() == 0 and capsys.readouterr().out == "12:00 PM\n"
    assert cody.server("vanilla").typed == ["time"]
