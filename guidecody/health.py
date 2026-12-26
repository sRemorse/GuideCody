"""How the machine and the running game server are doing."""

import shutil
import time
from datetime import datetime
from pathlib import Path

# The machine's own figures, passed in by compose.yaml. Inside a Proxmox container, Docker's
# /proc shows the whole Proxmox host instead.
HOST = Path("/host")


def busy_and_total() -> tuple[int, int]:
    ticks = [int(n) for n in (HOST / "stat").read_text().split("\n", 1)[0].split()[1:9]]
    return sum(ticks) - ticks[3] - ticks[4], sum(ticks)  # All but idle and waiting for the disk.


def cpu(seconds: float = 1) -> float | None:
    """Percent of the whole machine, or None if it can't be read."""
    try:
        busy, total = busy_and_total()
        time.sleep(seconds)
        busy_after, total_after = busy_and_total()
        return 100 * (busy_after - busy) / (total_after - total)
    except (OSError, ValueError, IndexError, ZeroDivisionError):
        return None


def memory() -> dict | None:
    try:
        lines = dict(line.split(":", 1) for line in (HOST / "meminfo").read_text().splitlines())
        total, free = (int(lines[name].split()[0]) * 1024 for name in ("MemTotal", "MemAvailable"))
    except (OSError, ValueError, KeyError):
        return None
    # A Proxmox container's meminfo has the right total, but answers "free" for whoever reads it,
    # which is this small container. Its control group knows better. Ordinary machines have no such file.
    try:
        used = int((HOST / "cgroup/memory.current").read_text())
        details = dict(line.split() for line in (HOST / "cgroup/memory.stat").read_text().splitlines())
        return {"used": used - int(details["file"]), "total": total}
    except (OSError, ValueError, KeyError):
        return {"used": total - free, "total": total}


def disk(folder: Path) -> dict:
    usage = shutil.disk_usage(folder)
    return {"free": usage.free, "total": usage.total}


def size(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        try:
            total += path.lstat().st_size if path.is_file() else 0
        except FileNotFoundError:
            pass  # The game replaces files while saving.
    return total


def container_usage(stats: dict, cores: int) -> dict:
    """What Docker measured over about a second, as a percentage of the whole machine."""
    now, before = stats["cpu_stats"], stats["precpu_stats"]
    seconds = (datetime.fromisoformat(stats["read"]) - datetime.fromisoformat(stats["preread"])).total_seconds()
    spent = (now["cpu_usage"]["total_usage"] - before["cpu_usage"]["total_usage"]) / 1e9
    used = stats["memory_stats"]
    # Files the kernel keeps in memory only because there is room don't count.
    cache = used.get("stats", {}).get("inactive_file", 0)
    return {"cpu": 100 * spent / seconds / cores, "memory": used["usage"] - cache}
