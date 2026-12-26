#!/usr/bin/env bash
# Updates Guide Cody itself from the main branch. Run it with: guidecody upgrade
set -euo pipefail

# Everything is in a function, so bash has read it all before git replaces this file.
main() {
  cd "$(dirname "$(readlink -f "$0")")"
  [[ $EUID -eq 0 ]] || { echo "upgrade: run this as root" >&2; exit 1; }
  if [[ "$(git branch --show-current)" != main ]] || ! git diff --quiet HEAD; then
    echo "upgrade: this copy isn't a clean main branch, so nothing was changed. See: git status" >&2
    exit 1
  fi

  local before after
  before="$(git rev-parse HEAD)"
  git fetch --quiet origin main
  if ! git merge --ff-only --quiet FETCH_HEAD; then
    echo "upgrade: this copy has commits that aren't on GitHub, so nothing was changed" >&2
    exit 1
  fi
  after="$(git rev-parse HEAD)"

  if [[ "$before" == "$after" ]]; then
    echo "Guide Cody is already the newest version. Checking the containers."
  else
    echo "New in this version:"
    git log --format='  - %s' "$before..$after"
  fi

  if ! ./setup.sh; then
    if [[ "$before" == "$after" ]]; then exit 1; fi
    echo "upgrade: the new version didn't set up, so going back to the old one" >&2
    git reset --quiet --keep "$before"
    ./setup.sh
    exit 1
  fi
  exit 0
}

main "$@"
