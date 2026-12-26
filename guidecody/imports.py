"""Bring in a world made on someone's own computer. Mods that change world generation often only
offer their options on the singleplayer world creation screen, which a server doesn't have."""

import io
import struct
import zipfile
import zlib
from dataclasses import dataclass

from guidecody import GuideCodyError
from guidecody.mods import read_int, read_string
from guidecody.worlds import DIFFICULTIES, SIZES

MAX_BYTES = 200 * 1024 * 1024
WIDTHS = dict(zip(SIZES, (4200, 6400, 8400), strict=True))


@dataclass
class WorldFiles:
    name: str
    size: str
    difficulty: str
    world: bytes  # .wld
    modded: bytes | None  # .twld, which only tModLoader worlds have


def unpack(uploads: dict[str, bytes]) -> dict[str, bytes]:
    """The .wld and .twld by type, whether they came as they are or in a zip."""
    found = {}

    def keep(name: str, data: bytes):
        kind = name.lower().rpartition(".")[2]
        if kind in ("wld", "twld") and not name.rpartition("/")[2].startswith("._"):
            if kind in found:
                raise GuideCodyError(f"There is more than one .{kind} file. Send one world at a time.")
            found[kind] = data

    for name, data in uploads.items():
        if not name.lower().endswith(".zip"):
            keep(name, data)
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                wanted = [i for i in archive.infolist() if i.filename.lower().endswith((".wld", ".twld"))]
                if sum(i.file_size for i in wanted) > MAX_BYTES:
                    raise GuideCodyError("The files in that zip are too big to be a world.")
                for item in wanted:
                    keep(item.filename, archive.read(item))
        except (zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError) as error:
            raise GuideCodyError(f"Couldn't read {name}: {error}") from error
    return found


def read_files(uploads: dict[str, bytes]) -> WorldFiles:
    found = unpack(uploads)
    if "wld" not in found:
        raise GuideCodyError("There is no .wld file in that upload.")
    modded = found.get("twld")
    if modded is not None and modded[:2] != b"\x1f\x8b":
        raise GuideCodyError("The .twld file is damaged.")
    name, width, mode = read_header(found["wld"])
    return WorldFiles(name=name, size=min(WIDTHS, key=lambda size: abs(WIDTHS[size] - width)),
                      difficulty=next((d for d, number in DIFFICULTIES.items() if number == mode), "classic"),
                      world=found["wld"], modded=modded)


def read_header(data: bytes) -> tuple[str, int, int]:
    """The name, width and difficulty number of a world saved by Terraria 1.4 or later."""
    stream = io.BytesIO(data)
    try:
        version = read_int(stream)
        if stream.read(7) != b"relogic" or stream.read(1) != b"\x02":
            raise GuideCodyError("That .wld file isn't a Terraria world.")
        if version < 225:
            raise GuideCodyError("That world is from before Terraria 1.4. Open it in the game once, then try again.")
        stream.seek(12, io.SEEK_CUR)  # revision, favourite
        sections = struct.unpack("<h", stream.read(2))[0]
        if sections < 1:
            raise ValueError
        stream.seek(read_int(stream))
        name = read_string(stream)
        read_string(stream)  # seed
        stream.seek(8 + 16 + 4 + 16 + 4, io.SEEK_CUR)  # generator version, unique ID, world ID, edges, height
        return name, read_int(stream), read_int(stream)
    except (ValueError, IndexError, struct.error) as error:
        raise GuideCodyError("That .wld file is damaged.") from error
