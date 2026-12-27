"""A small JSON service so the bot can use Guide Cody without any access to Docker."""

import base64
import hmac
import json
import os
import sys
import threading
import time
import traceback
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from guidecody import GuideCodyError, PlayersOnline
from guidecody.core import GuideCody
from guidecody.runtimes import display_version
from guidecody.worlds import slug_of

PORT = 8080
BACKUP_CHECK = 300  # Seconds between looks at whether a backup is due.
MAX_REQUEST = 64 * 1024 * 1024  # A world upload is the only thing near this.


class Methods:
    """The only things the bot can ask for. Each public method is one request."""

    def __init__(self, cody: GuideCody):
        self._cody = cody

    def status(self):
        return self._cody.status()

    def health(self):
        return self._cody.health()

    def storage_key(self):
        return self._cody.storage_key()

    def save(self):
        return self._cody.save()

    def game_time(self, to: str = ""):
        return self._cody.game_time(to)

    def settle(self):
        return self._cody.settle()

    def say(self, text: str):
        return self._cody.say(text)

    def kick(self, player: str):
        return self._cody.kick(player)

    def worlds(self):
        return [asdict(world) for world in self._cody.store.all()]

    def world(self, name: str):
        return asdict(self._cody.store.get(name))

    def versions(self):
        states = {f: self._cody.runtimes.state(f).current for f in ("vanilla", "tmodloader")}
        return {f: display_version(f, version) for f, version in states.items()}

    def create(self, name: str, flavour: str, size: str, difficulty: str, seed: str = ""):
        return asdict(self._cody.create(name, flavour, size, difficulty, seed))

    def import_world(self, files: dict[str, str], name: str = ""):
        return asdict(self._cody.import_world({n: base64.b64decode(data) for n, data in files.items()}, name))

    def start(self, name: str, force: bool = False):
        return asdict(self._cody.start(name, force))

    def stop(self, force: bool = False):
        return asdict(self._cody.stop(force))

    def password(self, name: str, password: str):
        return {"restart_needed": self._cody.set_password(name, password)}

    def mods(self, name: str, ids: str):
        names, restart = self._cody.set_mods(name, ids)
        return {"mods": names, "restart_needed": restart}

    def compare_mods(self, name: str, ids: str):
        return self._cody.compare_mods(name, ids)

    def backup(self, name: str):
        return self._cody.backup(name).removesuffix(".tar.gz")

    def backups(self, name: str):
        return [path.name.removesuffix(".tar.gz") for path in self._cody.store.backups(slug_of(name))]

    def restorable(self):
        return self._cody.store.restorable()

    def delete(self, name: str):
        return self._cody.delete(name).removesuffix(".tar.gz")

    def restore(self, name: str, backup: str = ""):
        return self._cody.restore(name, backup).removesuffix(".tar.gz")

    def update(self, flavour: str, version: str = "", force: bool = False):
        return self._cody.update(flavour, version, force)


def answer(methods: Methods, name: str, arguments: dict) -> tuple[int, dict]:
    method = None if name.startswith("_") else getattr(methods, name, None)
    if method is None:
        return 404, {"error": "Unknown request."}
    try:
        return 200, {"result": method(**arguments)}
    except PlayersOnline as error:
        return 409, {"error": str(error), "players": error.players}
    except GuideCodyError as error:
        return 400, {"error": str(error)}
    except Exception:
        traceback.print_exc()
        return 500, {"error": "Something went wrong. The service log has the details."}


def make_server(cody: GuideCody, token: str, address: tuple[str, int]) -> ThreadingHTTPServer:
    methods = Methods(cody)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, f"Bearer {token}".encode()):
                return self.reply(401, {"error": "Wrong or missing token."})
            try:
                arguments = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), MAX_REQUEST)))
                if not isinstance(arguments, dict):
                    raise TypeError
            except (TypeError, ValueError):
                return self.reply(400, {"error": "Bad request."})
            self.reply(*answer(methods, self.path.strip("/"), arguments))

        def reply(self, code: int, body: dict):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, text, *args):
            sys.stderr.write(f"service: {text % args}\n")

    server = ThreadingHTTPServer(address, Handler)
    server.daemon_threads = True
    return server


def keep_backed_up(cody: GuideCody) -> None:
    while True:
        time.sleep(BACKUP_CHECK)
        try:
            if made := cody.backup_if_due():
                print(f"Automatic backup: {made}", flush=True)
        except GuideCodyError as error:  # Busy or still starting. The next check tries again.
            print(f"No automatic backup this time: {error}", flush=True)
        except Exception:
            traceback.print_exc()


def serve(cody: GuideCody) -> None:
    token = os.environ.get("MANAGER_TOKEN", "")
    if len(token) < 32:
        raise GuideCodyError("MANAGER_TOKEN is missing or too short. Run setup.sh to create one.")
    threading.Thread(target=keep_backed_up, args=(cody,), daemon=True).start()
    print(f"Listening on {PORT}")
    make_server(cody, token, ("", PORT)).serve_forever()
