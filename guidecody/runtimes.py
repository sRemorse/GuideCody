"""Server versions. Each is unpacked beside the others, so an update can be undone."""

import json
import re
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

from guidecody import GuideCodyError
from guidecody.settings import Settings, give_to_server

VANILLA_NAMES = "https://terraria.org/api/get/dedicated-servers-names"
VANILLA_ZIP = "https://terraria.org/api/download/pc-dedicated-server/terraria-server-{version}.zip"
TML_LATEST = "https://github.com/tModLoader/tModLoader/releases/latest"
TML_ZIP = "https://github.com/tModLoader/tModLoader/releases/download/{version}/tModLoader.zip"


@dataclass
class RuntimeState:
    current: str = ""
    previous: str = ""
    # Whether `current` has ever brought a world up. Until it has, a failed start rolls back.
    proven: bool = False


def open_url(url: str, timeout: int = 60):
    request = urllib.request.Request(url, headers={"User-Agent": "guide-cody"})
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except (urllib.error.URLError, TimeoutError) as error:
        raise GuideCodyError(f"Couldn't download {url}: {error}") from error


def normalise_version(flavour: str, version: str) -> str:
    version = version.strip()
    if flavour == "vanilla":
        version = version.replace(".", "")
        if re.fullmatch(r"\d{3,6}", version):
            return version
        raise GuideCodyError("A vanilla version looks like 1.4.6.2.")
    version = "v" + version.removeprefix("v")
    if re.fullmatch(r"v\d{4}(\.\d+){3}", version):
        return version
    raise GuideCodyError("A tModLoader version looks like v2026.10.3.1.")


def display_version(flavour: str, version: str) -> str:
    # 1462 is 1.4.6.2, and 14410 would be 1.4.4.10: only the last part can have two digits.
    if flavour == "vanilla" and len(version) > 3:
        return ".".join([*version[:3], version[3:]])
    return version


class Runtimes:
    def __init__(self, settings: Settings):
        self.settings = settings

    def folder(self, flavour: str, version: str) -> Path:
        return self.settings.runtimes / flavour / version

    def state(self, flavour: str) -> RuntimeState:
        path = self.settings.runtimes / flavour / "state.json"
        return RuntimeState(**json.loads(path.read_text())) if path.is_file() else RuntimeState()

    def save_state(self, flavour: str, state: RuntimeState) -> None:
        path = self.settings.runtimes / flavour / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".tmp")
        partial.write_text(json.dumps(asdict(state)))
        partial.replace(path)

    def latest(self, flavour: str) -> str:
        if flavour == "tmodloader":
            with open_url(TML_LATEST) as response:
                return normalise_version(flavour, response.url.rsplit("/", 1)[-1])
        with open_url(VANILLA_NAMES) as response:
            return newest_vanilla(response.read().decode())

    def install(self, flavour: str, version: str) -> None:
        target = self.folder(flavour, version)
        if target.is_dir():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        url = (VANILLA_ZIP if flavour == "vanilla" else TML_ZIP).format(version=version)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".install-") as scratch:
            archive = Path(scratch) / "server.zip"
            with open_url(url) as response, archive.open("wb") as out:
                shutil.copyfileobj(response, out)
            unpacked = Path(scratch) / "unpacked"
            try:
                with zipfile.ZipFile(archive) as z:
                    z.extractall(unpacked)
            except zipfile.BadZipFile:
                raise GuideCodyError(f"{url} isn't a server download. Is the version right?") from None
            if flavour == "vanilla":
                source = next((p.parent for p in unpacked.rglob("TerrariaServer.bin.x86_64")), None)
            else:
                source = next((p.parent for p in unpacked.rglob("tModLoader.dll")), None)
            if source is None:
                raise GuideCodyError(f"The {flavour} {version} download has no Linux server in it.")
            if flavour == "vanilla":
                (source / "TerrariaServer.bin.x86_64").chmod(0o755)
            source.rename(target)
        give_to_server(self.settings, target)

    def switch(self, flavour: str, version: str) -> None:
        state = self.state(flavour)
        if state.current == version:
            return
        # An unproven version is not worth going back to, so keep the last good one.
        previous = state.current if state.proven else state.previous
        self.save_state(flavour, RuntimeState(current=version, previous=previous))
        self.prune(flavour)

    def mark_proven(self, flavour: str) -> None:
        state = self.state(flavour)
        state.proven = True
        self.save_state(flavour, state)

    def roll_back(self, flavour: str) -> str:
        """Return to the last good version, or "" when there isn't one."""
        state = self.state(flavour)
        if state.proven or not state.previous:
            return ""
        self.save_state(flavour, RuntimeState(current=state.previous, proven=True))
        return state.previous

    def prune(self, flavour: str) -> None:
        state = self.state(flavour)
        for folder in (self.settings.runtimes / flavour).iterdir():
            if folder.is_dir() and folder.name not in (state.current, state.previous):
                shutil.rmtree(folder)


def newest_vanilla(listing: str) -> str:
    versions = re.findall(r"terraria-server-(\d{3,6})\.zip", listing)
    if not versions:
        raise GuideCodyError("Couldn't find the latest vanilla version. Give one, such as 1.4.6.2.")
    return max(versions, key=lambda v: (*map(int, v[:3]), int(v[3:] or 0)))
