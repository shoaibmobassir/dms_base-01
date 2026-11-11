#!/usr/bin/env bash
# Merge upstream GenOffice into the fork's `precentis` branch (vendor/genoffice) and check it (see
# frontend/vendor/GENOFFICE_PATCHES.md). Pushes nothing: review, push the fork branch, then move the submodule pointer.
set -euo pipefail
cd "$(dirname "$0")/../frontend/vendor/genoffice"
git remote get-url upstream >/dev/null 2>&1 || git remote add upstream https://github.com/genspark-ai/genoffice.git
git fetch --quiet upstream main
git checkout --quiet precentis
git merge --no-edit upstream/main
npm install --ignore-scripts --no-audit --no-fund --workspace packages/docx-engine --include-workspace-root=false >/dev/null
(cd packages/docx-engine && ../../node_modules/.bin/vitest run --reporter=dot | tail -4)
cd ../..
npx tsc --noEmit -p tsconfig.editor.json && echo "editor host type-checks against the new upstream"
