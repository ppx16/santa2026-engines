#!/usr/bin/env bash
# Pull the inputs a farm worker needs through the Kaggle API (no competition data is stored in this repo).
#   farm/fetch.sh [DEST]
# KAGGLE_API_TOKEN is either the content of kaggle.json ({"username":..,"key":..}) or "username:key".
set -euo pipefail
DEST="${1:-data}"
mkdir -p "$DEST/base" "$HOME/.kaggle"
if [[ -n "${KAGGLE_API_TOKEN:-}" ]]; then
  if [[ "$KAGGLE_API_TOKEN" == \{* ]]; then
    printf '%s' "$KAGGLE_API_TOKEN" > "$HOME/.kaggle/kaggle.json"
    chmod 600 "$HOME/.kaggle/kaggle.json"
  elif [[ "$KAGGLE_API_TOKEN" == KGAT_* ]]; then
    # New-format access token: the modern Kaggle CLI reads this file or the env var.
    printf '%s' "$KAGGLE_API_TOKEN" > "$HOME/.kaggle/access_token"
    chmod 600 "$HOME/.kaggle/access_token"
    rm -f "$HOME/.kaggle/kaggle.json"
  else
    IFS=: read -r u k <<< "$KAGGLE_API_TOKEN"
    printf '{"username":"%s","key":"%s"}\n' "$u" "$k" > "$HOME/.kaggle/kaggle.json"
    chmod 600 "$HOME/.kaggle/kaggle.json"
  fi
fi
python3 -m pip install -q --disable-pip-version-check kaggle >/dev/null
K="python3 -m kaggle"
$K competitions download -c santa-2026 -f puzzles.csv -p "$DEST" --unzip
# Base programs and seed bank are pinned in this repository (our verified current best).
cp base/submission.csv "$DEST/base/submission.csv"
cp base/seeds.jsonl.gz "$DEST/base/seeds.jsonl.gz"
$K datasets download ghazarosbarseghyan91/santa-2026-program-pool -f cuts.csv -p "$DEST" --unzip
$K datasets download ghazarosbarseghyan91/santa-2026-program-pool -f lens_history.csv -p "$DEST" --unzip
ls -la "$DEST" "$DEST/base"
