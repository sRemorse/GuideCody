#!/usr/bin/env bash
# Sets up Guide Cody on this machine. Safe to run again, for example after git pull.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

say() { printf '\n== %s\n' "$*"; }
fail() { printf 'setup: %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || fail "run this as root"
[[ $(uname -m) == x86_64 ]] || fail "tModLoader needs a 64-bit Intel or AMD machine, and this is $(uname -m)"

if ! command -v docker >/dev/null; then
  say "Installing Docker"
  command -v curl >/dev/null || fail "curl is needed to install Docker"
  installer="$(mktemp)"
  curl -fsSL https://get.docker.com -o "$installer"
  sh "$installer"
  rm -f "$installer"
fi
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is missing (package docker-compose-plugin)"
docker info >/dev/null 2>&1 || fail "Docker isn't running"

if [[ ! -f .env ]]; then
  say "Creating .env"
  install -m 600 .env.example .env
  if [[ -t 0 ]]; then
    read -rp "Address friends will type into the game (optional): " address
    read -rp "Port to use [7777]: " port
    port="${port:-7777}"
    [[ $port =~ ^[0-9]{1,5}$ ]] || fail "$port isn't a port number"
    [[ $address =~ ^[A-Za-z0-9.-]*$ ]] || fail "$address isn't a host name"
    sed -i "s/^PUBLIC_ADDRESS=.*/PUBLIC_ADDRESS=$address/; s/^GAME_PORT=.*/GAME_PORT=$port/" .env
  else
    echo "Not running in a terminal, so .env has the example values. Edit it before inviting friends."
  fi
fi

say "Building"
docker compose --profile servers --profile manager build

if [[ -n "$(docker ps -q --filter name='^guide-cody-(vanilla|tmodloader)$')" ]]; then
  echo "A game server is running, so its container was left alone. Stop it and run setup.sh again to update it."
else
  docker compose --profile servers create
fi

say "Installing the guidecody command"
cat > /usr/local/bin/guidecody <<WRAPPER
#!/usr/bin/env bash
# Written by Guide Cody's setup.sh
cd "$PWD" || exit 1
tty=(-T); [[ -t 0 && -t 1 ]] && tty=()
exec docker compose --progress quiet run --rm "\${tty[@]}" manager "\$@"
WRAPPER
chmod 755 /usr/local/bin/guidecody

say "Installing the game servers"
for flavour in vanilla tmodloader; do
  guidecody update "$flavour" --if-missing
done

say "Done"
echo "Create a world:  guidecody create \"My World\""
echo "Start it:        guidecody start my-world"
