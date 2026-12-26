#!/bin/bash
# Runs a Terraria server with its console on a named pipe, so the manager can type
# commands into it and a container stop becomes a clean, saving "exit".
set -u

flavour="$1"
run_dir="/data/run/$flavour"
config="$run_dir/serverconfig.txt"
console=/tmp/console

if [[ ! -f "$config" || ! -f "$run_dir/version" ]]; then
  echo "guide-cody: nothing to launch, use the guidecody command to start a world" >&2
  exit 0
fi

version="$(<"$run_dir/version")"
runtime="/data/runtimes/$flavour/$version"
cd "$runtime" || exit 1
export HOME=/tmp TERM=xterm

case "$flavour" in
  vanilla)
    command=(./TerrariaServer.bin.x86_64 -config "$config")
    ;;
  tmodloader)
    command=(dotnet tModLoader.dll -server -config "$config"
      -tmlsavedirectory "$(<"$run_dir/savedir")"
      -steamworkshopfolder /data/workshop/steamapps/workshop)
    ;;
  *)
    echo "guide-cody: unknown server type $flavour" >&2
    exit 1
    ;;
esac

rm -f "$console"
mkfifo -m 600 "$console"
exec 3<>"$console"

stopping=0
# shellcheck disable=SC2317,SC2329  # called by the trap below
stop() {
  stopping=1
  echo exit >&3
}
trap stop TERM INT

echo "guide-cody: starting $flavour $version"
"${command[@]}" <&3 &
child=$!

# A trapped signal interrupts wait, so keep waiting until the server is really gone.
while true; do
  wait "$child"
  status=$?
  kill -0 "$child" 2>/dev/null || break
done

[[ $stopping == 1 ]] && exit 0
exit "$status"
