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
if ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
  say "Installing Docker Compose"
  command -v apt-get >/dev/null || fail "install Docker Compose v2 and buildx, then run this again"
  apt-get update -q
  # Docker's own packages first, then Ubuntu's.
  apt-get install -yq docker-compose-plugin docker-buildx-plugin \
    || apt-get install -yq docker-compose-v2 docker-buildx
fi
# Containers come back after a reboot only if Docker does.
if command -v systemctl >/dev/null; then systemctl enable --quiet docker || true; fi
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

setting() { sed -n "s/^$1=//p" .env | tail -1; }

# Settings added in later versions, so an existing .env keeps working.
while IFS= read -r line; do
  grep -q "^${line%%=*}=" .env || echo "$line" >> .env
done < <(grep -E '^[A-Z_]+=' .env.example)

if [[ -z "$(setting MANAGER_TOKEN)" ]]; then
  sed -i "s/^MANAGER_TOKEN=.*/MANAGER_TOKEN=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')/" .env
fi

profiles=(--profile servers --profile manager --profile bot)

say "Building"
docker compose "${profiles[@]}" build

if [[ -n "$(docker ps -q --filter name='^guide-cody-(vanilla|tmodloader)$')" ]]; then
  echo "A game server is running, so its container was left alone. Stop it and run setup.sh again if you want that updated too."
else
  docker compose --profile servers create
fi

say "Installing the guidecody command"
cat > /usr/local/bin/guidecody <<WRAPPER
#!/usr/bin/env bash
# Written by Guide Cody's setup.sh
cd "$PWD" || exit 1
[[ "\${1:-}" != upgrade ]] || exec ./upgrade.sh
tty=(-T); [[ -t 0 && -t 1 ]] && tty=()
# The running service answers much faster than a new container does.
if [[ -n "\$(docker ps -q --filter name='^guide-cody-service\$')" ]]; then
  exec docker compose exec "\${tty[@]}" service python3 -m guidecody "\$@"
fi
exec docker compose --progress quiet run --rm "\${tty[@]}" manager "\$@"
WRAPPER
chmod 755 /usr/local/bin/guidecody

say "Starting the manager"
docker compose --profile bot up -d service

say "Installing the game servers"
for flavour in vanilla tmodloader; do
  guidecody update "$flavour" --if-missing
done

if [[ -n "$(setting DISCORD_TOKEN)" ]]; then
  say "Starting the Discord bot"
  docker compose --profile bot up -d bot
else
  say "The Discord bot is off"
  echo "Fill in the DISCORD_ settings in .env and run setup.sh again to turn it on."
fi

say "Done"
echo "Create a world:  guidecody create \"My World\""
echo "Start it:        guidecody start my-world"
