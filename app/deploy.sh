#!/usr/bin/env bash
# Vendor the review engine into the app, sync app/ to the workspace, and deploy.
#   PROFILE=shm-shed app/deploy.sh
# app/legal_review is a copy of src/legal_review (gitignored). databricks sync honours .gitignore, so the sync
# runs from a staging copy outside the repo; otherwise the vendored engine would not reach the workspace.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="${PROFILE:-shm-shed}"
APP="legal-ontology-shim"
DEST="/Workspace/Users/scott.mckean@databricks.com/apps/${APP}"

rm -rf "$ROOT/app/legal_review"
cp -R "$ROOT/src/legal_review" "$ROOT/app/legal_review"
find "$ROOT/app/legal_review" -name __pycache__ -prune -exec rm -rf {} +

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp -R "$ROOT/app/." "$STAGE/"
rm -rf "$STAGE/.databricks" "$STAGE/deploy.sh"

databricks sync "$STAGE" "$DEST" --profile "$PROFILE" --full --exclude __pycache__
databricks apps deploy "$APP" --source-code-path "$DEST" --profile "$PROFILE"
