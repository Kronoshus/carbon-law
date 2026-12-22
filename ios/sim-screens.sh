#!/usr/bin/env bash
# Runs the test shell and Safari on an iPhone and an iPad simulator against the local test backend, and saves a
# screenshot of each main screen to ios/screens/. Expects the e2e servers on E2E_WEB_PORT / E2E_API_PORT (see the
# ios workflow) and ios/build/MementoMori.app (build-sim.sh).
set -euo pipefail
cd "$(dirname "$0")"
WEB="http://127.0.0.1:${E2E_WEB_PORT:-5173}"
API="http://127.0.0.1:${E2E_API_PORT:-8011}"
BUNDLE=tech.bailment.carbon.mementomori
OUT=screens
mkdir -p "$OUT"

# a fictional client, signed up through the API; the shell signs in with her token
TOKEN=$(curl -sf "$API/auth/signup" -H 'Content-Type: application/json' \
  -d "{\"name\":\"Ana Torres\",\"email\":\"ana-sim-$RANDOM@example.com\",\"password\":\"long-secure-password\",\"adult\":true,\"source\":\"aprende\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')

# an iPhone with a notch or Dynamic Island (not an SE) and an iPad, from the newest iOS this Xcode has
pick() { xcrun simctl list devices available -j | python3 -c "
import json, sys
devs = [d for rt, ds in sorted(json.load(sys.stdin)['devices'].items()) if 'iOS' in rt for d in ds
        if d['name'].startswith('$1') and 'SE' not in d['name']]
devs.sort(key=lambda d: ('Pro' in d['name'] and 'Max' not in d['name'], ))
print(devs[-1]['udid'])"; }

shoot() {   # device-label udid screen-name url [token]
  local label=$1 udid=$2 name=$3 url=$4 token=${5:-}
  local args=(-url "$url")
  [ -n "$token" ] && args+=(-token "$token")
  xcrun simctl launch --terminate-running-process "$udid" "$BUNDLE" "${args[@]}" >/dev/null
  sleep 15                                   # the page, its fonts and the 3D character
  xcrun simctl io "$udid" screenshot "$OUT/$label-$name.png" >/dev/null
  echo "$OUT/$label-$name.png"
}

for kind in iPhone iPad; do
  udid=$(pick "$kind")
  label=$(echo "$kind" | tr '[:upper:]' '[:lower:]')
  xcrun simctl boot "$udid" 2>/dev/null || true
  xcrun simctl bootstatus "$udid" -b >/dev/null
  xcrun simctl status_bar "$udid" override --time 9:41 --batteryState charged --batteryLevel 100 || true
  xcrun simctl install "$udid" build/MementoMori.app
  shoot "$label" "$udid" 0-warmup "$WEB/#/bienvenida"   # the first load compiles the web app in the dev server
  sleep 15
  shoot "$label" "$udid" 1-bienvenida "$WEB/#/bienvenida"
  shoot "$label" "$udid" 2-inicio "$WEB/#/inicio/ia" "$TOKEN"
  shoot "$label" "$udid" 3-leccion "$WEB/#/leccion/will" "$TOKEN"
  shoot "$label" "$udid" 4-perfil "$WEB/#/perfil" "$TOKEN"
  shoot "$label" "$udid" 5-plan "$WEB/#/plan" "$TOKEN"
  shoot "$label" "$udid" 6-pago "$WEB/#/pago" "$TOKEN"
  # the same app in Mobile Safari, as a client sees it before "Add to Home Screen"
  xcrun simctl terminate "$udid" "$BUNDLE" || true
  xcrun simctl openurl "$udid" "$WEB/#/bienvenida"
  sleep 15
  xcrun simctl io "$udid" screenshot "$OUT/$label-7-safari.png" >/dev/null
  xcrun simctl shutdown "$udid"
done
