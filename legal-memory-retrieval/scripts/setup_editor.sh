#!/usr/bin/env bash
# Installs the Word editor (submodule frontend/vendor/genoffice) at the commit this repo pins.
# `git submodule update --init` alone can fail ("did not contain <sha>"): the pin is on the editor's `precentis` branch,
# and a shallow clone only fetches its default branch. This fetches the pinned commit itself.
set -euo pipefail
cd "$(dirname "$0")/.."
git submodule init frontend/vendor/genoffice
dir=frontend/vendor/genoffice
if [ ! -e "$dir/.git" ]; then git submodule update --init --depth 1 "$dir" 2>/dev/null || true; fi
[ -e "$dir/.git" ] || { git clone --no-checkout "$(git config -f ../.gitmodules submodule.legal-memory-retrieval/$dir.url)" "$dir"; }
sha=$(git ls-tree HEAD "$dir" | awk '{print $3}')
git -C "$dir" fetch --depth 1 origin "$sha"
git -C "$dir" checkout -q "$sha"
echo "editor at $(git -C "$dir" log --oneline -1)"
