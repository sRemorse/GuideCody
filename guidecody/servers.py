"""Thin wrapper over the two game server containers that compose created."""

import re
import time
from datetime import UTC, datetime

import docker
import docker.errors

from guidecody import GuideCodyError
from guidecody.health import container_usage
from guidecody.worlds import clean_line


class Server:
    def __init__(self, client, flavour: str):
        self.flavour = flavour
        try:
            self.container = client.containers.get(f"guide-cody-{flavour}")
        except docker.errors.NotFound:
            raise GuideCodyError(f"The {flavour} container doesn't exist yet. Run setup.sh.") from None

    def running(self) -> bool:
        self.container.reload()
        return self.container.status in ("running", "restarting", "paused")

    def start(self) -> None:
        try:
            self.container.start()
        except docker.errors.APIError as error:
            raise GuideCodyError(f"Docker couldn't start the {self.flavour} server: {error.explanation}") from error

    def stop(self) -> None:
        """SIGTERM makes the entrypoint type "exit", which saves the world first."""
        self.container.stop(timeout=180)

    def log(self, since: datetime | None = None) -> list[str]:
        """Console lines from `since` on. Docker's own filter only works in whole seconds."""
        options = {"since": int(since.timestamp())} if since else {"tail": 200}
        lines = []
        for raw in self.container.logs(timestamps=True, **options).decode(errors="replace").splitlines():
            stamp, _, text = raw.partition(" ")
            if since and stamp[:26] < since.strftime("%Y-%m-%dT%H:%M:%S.%f"):
                continue
            lines.append(re.sub(r"^(: )+", "", text.rstrip()))
        return lines

    def usage(self) -> dict:
        cores = self.container.client.info()["NCPU"]
        return container_usage(self.container.stats(stream=False), cores)

    def started_at(self) -> datetime:
        self.container.reload()
        return datetime.fromisoformat(self.container.attrs["State"]["StartedAt"])

    def log_of_this_run(self) -> list[str]:
        return self.log(self.started_at())

    def type(self, command: str) -> None:
        # A line break would make the rest another command.
        command = clean_line(command, "console command", 500)
        # The command is an argument, never part of the script, so it can't run anything.
        code, output = self.container.exec_run(
            ["bash", "-c", 'printf "%s\\n" "$1" > /tmp/console', "type", command])
        if code != 0:
            raise GuideCodyError(f"Couldn't reach the server console: {output.decode(errors='replace')}")

    def wait_until_ready(self, since: datetime, timeout: int) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.container.reload()
            if self.container.status != "running" or self.container.attrs["RestartCount"]:
                raise GuideCodyError("The server stopped while starting. Last lines:\n" + self.tail(since))
            if any("Server started" in line for line in self.log(since)):
                return
            time.sleep(2)
        raise GuideCodyError(f"The server wasn't ready after {timeout} seconds. Last lines:\n" + self.tail(since))

    def tail(self, since: datetime) -> str:
        return "\n".join([line for line in self.log(since) if line][-15:])

    def ask(self, command: str, answer: str) -> str:
        """Type a command and return the first group of the line that answers it."""
        asked = datetime.now(UTC)
        self.type(command)
        for _ in range(40):
            time.sleep(0.25)
            for line in self.log(asked):
                if found := re.search(answer, line):
                    return found[1]
        raise GuideCodyError("The server didn't answer.")

    def players(self) -> list[str]:
        """Who is online, by asking the server and reading its answer."""
        asked = datetime.now(UTC)
        self.type("playing")
        for _ in range(20):
            time.sleep(0.25)
            lines = self.log(asked)
            for i, line in enumerate(lines):
                if answer := re.search(r"(No|\d+) players? connected", line):
                    count = 0 if answer[1] == "No" else int(answer[1])
                    names = [m[1] for m in (re.fullmatch(r"(.+) \([^()]*\)", x) for x in lines[:i]) if m]
                    # Trust the count over the names: calling a busy server empty could end a game.
                    return (names + ["someone"] * count)[:count]
        raise GuideCodyError("The server didn't say who is online.")


def connect():
    try:
        return docker.from_env()
    except docker.errors.DockerException as error:
        raise GuideCodyError(f"Can't reach Docker: {error}") from error
