from datetime import UTC, datetime

import pytest

from guidecody import GuideCodyError
from guidecody.core import GuideCody
from guidecody.runtimes import RuntimeState
from guidecody.settings import Settings


class FakeServer:
    """Stands in for a container. Versions listed in `broken` never come up."""

    def __init__(self, cody, flavour, broken):
        self.cody, self.flavour, self.broken = cody, flavour, broken
        self.up, self.online, self.lines, self.typed = False, [], [], []
        self.started = datetime(2026, 1, 1, tzinfo=UTC)

    def running(self):
        return self.up

    def start(self):
        self.up = True

    def stop(self):
        self.up = False

    def players(self):
        return self.online

    def type(self, command):
        self.typed.append(command)
        if command.startswith("kick ") and command[5:] in self.online:
            self.online.remove(command[5:])

    def ask(self, command, answer):
        self.type(command)
        return "12:00 PM"

    def usage(self):
        return {"cpu": 12.4, "memory": 1.5 * 1024 ** 3}

    def started_at(self):
        return self.started

    def log_of_this_run(self):
        return self.lines

    def wait_until_ready(self, since, timeout):
        run = self.cody.settings.run / self.flavour
        slug = (run / "world").read_text()
        file = self.cody.settings.worlds / slug / "Worlds" / f"{slug}.wld"
        version = (run / "version").read_text()
        file.write_text(f"{file.read_text() if file.exists() else ''}{version} ")
        if version in self.broken:
            raise GuideCodyError("crashed")


@pytest.fixture
def cody(tmp_path, monkeypatch):
    cody = GuideCody(Settings(data=tmp_path, uid=0, gid=0, backups_kept=3))
    cody.broken = set()
    fakes = {f: FakeServer(cody, f, cody.broken) for f in ("vanilla", "tmodloader")}
    monkeypatch.setattr(cody, "server", fakes.__getitem__)
    monkeypatch.setattr(cody.runtimes, "install", lambda flavour, version: None)
    for flavour, version in (("vanilla", "1461"), ("tmodloader", "v2026.10.3.1")):
        cody.runtimes.save_state(flavour, RuntimeState(current=version, proven=True))
    return cody
