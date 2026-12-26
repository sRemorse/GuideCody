"""Steam Workshop mods: turn a list of IDs into installed, enabled, checked mods."""

import io
import json
import re
import struct
import subprocess
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

from guidecody import GuideCodyError
from guidecody.settings import Settings, give_to_server
from guidecody.worlds import World, WorldStore

TML_APP = 1281930
DETAILS = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
MAX_MODS = 100


def parse_ids(text: str) -> list[str]:
    """Accept IDs or Workshop links, separated by spaces, commas or new lines."""
    ids = []
    for part in re.split(r"[\s,]+", text.strip()):
        if not part:
            continue
        match = re.fullmatch(r"\d{6,20}", part) or re.search(r"[?&]id=(\d{6,20})(?:&|#|$)", part)
        if not match:
            raise GuideCodyError(f"{part} isn't a Workshop ID or link.")
        ids.append(match[1] if match.lastindex else match[0])
    ids = list(dict.fromkeys(ids))
    if len(ids) > MAX_MODS:
        raise GuideCodyError(f"That is {len(ids)} mods. The limit is {MAX_MODS}.")
    return ids


def look_up(ids: list[str]) -> dict[str, str]:
    """Names by ID, refusing anything that isn't a tModLoader mod."""
    if not ids:
        return {}
    form = {"itemcount": len(ids), **{f"publishedfileids[{i}]": v for i, v in enumerate(ids)}}
    request = urllib.request.Request(DETAILS, data=urllib.parse.urlencode(form).encode())
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            items = json.load(response)["response"]["publishedfiledetails"]
    except (OSError, ValueError, KeyError) as error:
        raise GuideCodyError(f"Steam didn't answer, so the mods weren't changed: {error}") from error
    names = {}
    for item in items:
        app = item.get("consumer_app_id", item.get("consumer_appid"))
        if item.get("result") == 1 and int(app or 0) == TML_APP:
            names[str(item["publishedfileid"])] = item.get("title", "")
    wrong = [i for i in ids if i not in names]
    if wrong:
        raise GuideCodyError(f"Not public tModLoader mods: {', '.join(wrong)}.")
    return names


# .tmod files

def read_string(stream) -> str:
    """A .NET BinaryReader string: a 7-bit encoded length, then UTF-8."""
    length = shift = 0
    while True:
        byte = stream.read(1)[0]
        length |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return stream.read(length).decode()
        shift += 7


def read_int(stream) -> int:
    return struct.unpack("<i", stream.read(4))[0]


def read_tmod(path: Path) -> tuple[str, str, list[str]]:
    """The mod's internal name, its version, and the names of the mods it can't run without."""
    try:
        with path.open("rb") as f:
            if f.read(4) != b"TMOD":
                raise ValueError("not a .tmod file")
            read_string(f)  # tModLoader version
            f.read(20 + 256 + 4)  # hash, signature, data length
            name = read_string(f)
            version = read_string(f)
            offset, info = 0, None
            for _ in range(read_int(f)):
                entry, length, stored = read_string(f), read_int(f), read_int(f)
                if entry == "Info":
                    info = (offset, length, stored)
                offset += stored
            if info is None:
                return name, version, []
            f.seek(info[0], io.SEEK_CUR)
            data = f.read(info[2])
            if info[1] != info[2]:
                data = zlib.decompress(data, -15)
        return name, version, references(io.BytesIO(data))
    except (OSError, ValueError, IndexError, struct.error, zlib.error) as error:
        raise GuideCodyError(f"Couldn't read the mod file {path.name}: {error}") from error


def references(info) -> list[str]:
    lists = {"dllReferences", "modReferences", "weakReferences", "sortAfter", "sortBefore"}
    strings = {"author", "version", "displayName", "homepage", "description", "eacPath",
               "buildVersion", "modSource"}
    needed = []
    while tag := read_string(info):
        if tag in lists:
            while value := read_string(info):
                if tag == "modReferences":
                    needed.append(value.split("@")[0])
        elif tag in strings:
            read_string(info)
        elif tag == "side":
            info.read(1)
    return needed


class Mods:
    def __init__(self, settings: Settings, store: WorldStore):
        self.settings = settings
        self.store = store

    def content(self, mod_id: str) -> Path:
        return self.settings.workshop / "steamapps/workshop/content" / str(TML_APP) / mod_id

    def newest_file(self, mod_id: str) -> Path | None:
        """Workshop items hold one build per tModLoader version, in folders like 2026.10."""
        root = self.content(mod_id)

        def version(path: Path):
            folder = "" if path.parent == root else path.parent.name
            return tuple(int(n) for n in re.findall(r"\d+", folder))
        return max(root.rglob("*.tmod"), key=version, default=None)

    def download(self, ids: list[str]) -> None:
        """Fetch or update mods. Steam being down only matters for mods not on disk yet."""
        if not ids:
            return
        self.settings.workshop.mkdir(parents=True, exist_ok=True)
        command = ["steamcmd", "+force_install_dir", str(self.settings.workshop), "+login", "anonymous"]
        for mod_id in ids:
            command += ["+workshop_download_item", str(TML_APP), mod_id]
        try:
            result = subprocess.run([*command, "+quit"], capture_output=True, text=True, timeout=1800)
            output = result.stdout
        except (OSError, subprocess.TimeoutExpired) as error:
            output = str(error)
        missing = [i for i in ids if self.newest_file(i) is None]
        if missing:
            reasons = [line for line in output.splitlines() if "ERROR" in line.upper()]
            raise GuideCodyError(
                f"Steam couldn't download: {', '.join(missing)}. {' '.join(reasons[-2:])}".strip())
        give_to_server(self.settings, self.settings.workshop)

    def download_missing(self, ids: list[str]) -> None:
        self.download([mod_id for mod_id in ids if self.newest_file(mod_id) is None])

    def names(self, ids: list[str]) -> list[str]:
        """Internal names, which is what tModLoader's settings and logs use."""
        return [read_tmod(self.newest_file(mod_id))[0] for mod_id in ids]

    def versions(self, ids: list[str]) -> dict[str, str]:
        """By internal name, for the mods that are on disk."""
        files = [file for file in map(self.newest_file, ids) if file]
        return {name: version for name, version, _ in map(read_tmod, files)}

    def enable(self, world: World, ids: list[str]) -> None:
        """Write the world's enabled list, or explain which required mods are absent."""
        found = {}
        for mod_id in ids:
            name, _, needs = read_tmod(self.newest_file(mod_id))
            found[name] = needs
        absent = {need: mod for mod, needs in found.items() for need in needs if need not in found}
        if absent:
            wanted = ", ".join(f"{need} (needed by {mod})" for need, mod in sorted(absent.items()))
            raise GuideCodyError(f"Add these mods to the list too: {wanted}.")
        path = self.store.folder(world.slug) / "Mods" / "enabled.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(sorted(found), indent=2))
        give_to_server(self.settings, path.parent)

    def set(self, world: World, text: str) -> dict[str, str]:
        if world.flavour != "tmodloader":
            raise GuideCodyError(f"{world.name} is a vanilla world, so it can't have mods.")
        ids = parse_ids(text)
        names = look_up(ids)
        self.download_missing(ids)
        self.enable(world, ids)
        world.mods = ids
        self.store.save(world)
        return names
