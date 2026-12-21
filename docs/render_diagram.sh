#!/bin/sh
# Renders docs/architecture.svg to docs/architecture.png (1400 x 1020) with headless Chrome.
# The take-home doc shows the PNG from this repo's main branch.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
chrome="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
html="$(mktemp -d)/diagram.html"
printf '<!doctype html><html><body style="margin:0">%s</body></html>' "$(cat "$here/architecture.svg")" > "$html"
"$chrome" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
  --window-size=1400,1020 --screenshot="$here/architecture.png" "file://$html" >/dev/null 2>&1
echo "wrote $here/architecture.png"
