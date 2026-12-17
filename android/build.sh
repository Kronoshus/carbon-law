#!/usr/bin/env bash
# Build the signed Memento Mori release APK + AAB (Trusted Web Activity via Bubblewrap).
# Usage: android/build.sh [--copy]   (--copy also copies the APK to Kevin's Windows Desktop)
set -euo pipefail
cd "$(dirname "$0")"

KEY_DIR="${KEY_DIR:-$HOME/.android-keys}"
export JAVA_HOME="${JAVA_HOME:-$(ls -d "$HOME"/opt/jdk-17* | head -1)}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
export PATH="$JAVA_HOME/bin:$PATH"

[ -f "$KEY_DIR/memento-mori.jks" ] || { echo "missing $KEY_DIR/memento-mori.jks (see README)"; exit 1; }
[ -f "$KEY_DIR/memento-mori.env" ] || { echo "missing $KEY_DIR/memento-mori.env (see README)"; exit 1; }
set -a; . "$KEY_DIR/memento-mori.env"; set +a   # BUBBLEWRAP_KEYSTORE_PASSWORD / BUBBLEWRAP_KEY_PASSWORD

# Bubblewrap reads the toolchain location from ~/.bubblewrap/config.json
mkdir -p "$HOME/.bubblewrap"
printf '{"jdkPath":"%s","androidSdkPath":"%s"}\n' "$JAVA_HOME" "$ANDROID_HOME" > "$HOME/.bubblewrap/config.json"

[ -s "$HOME/.nvm/nvm.sh" ] && . "$HOME/.nvm/nvm.sh"
command -v bubblewrap >/dev/null || npm i -g @bubblewrap/cli

bubblewrap build --skipPwaValidation --signingKeyPath="$KEY_DIR/memento-mori.jks" --signingKeyAlias=memento-mori

apksigner="$(ls -d "$ANDROID_HOME"/build-tools/*/apksigner | tail -1)"
"$apksigner" verify --print-certs app-release-signed.apk | grep SHA-256
echo "APK: $PWD/app-release-signed.apk"
echo "AAB: $PWD/app-release-bundle.aab"

if [ "${1:-}" = "--copy" ]; then
  dest="/mnt/c/Users/bestf/Desktop/Carbon Law/Memento Mori Android"
  mkdir -p "$dest"
  cp app-release-signed.apk "$dest/MementoMori.apk"
  cp app-release-bundle.aab "$dest/MementoMori.aab"
  echo "copied to $dest"
fi
