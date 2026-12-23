# Memento Mori for Android

The Android app is a **Trusted Web Activity (TWA)** built with Google's
[Bubblewrap](https://github.com/GoogleChromeLabs/bubblewrap). It opens the live PWA
at `https://mementomori.carbonlg.com/aprende/#/aprender` full screen inside Chrome. Web push,
magic-link sign-in, themes and updates all come from the website. Web changes reach the
app without a reinstall. Rebuild the app only for a new icon, name, colors or package settings.

| Setting | Value |
|---|---|
| Package id | `com.carbonlawgroup.mementomori` |
| App name | Memento Mori |
| Start URL | `https://mementomori.carbonlg.com/aprende/#/aprender` |
| Scope (links that open the app) | `https://mementomori.carbonlg.com/aprende/` |
| Colors | theme / background / nav bar `#2A1145` |
| Icons | `aprende/public/icons/app-512.png`, maskable `app-maskable-512.png` (fetched from the live site at generation time) |
| Min / target SDK | 24 / 36 |
| Signing key | `~/.android-keys/memento-mori.jks`, alias `memento-mori` (never in git) |
| Key SHA-256 | `F6:84:B5:AC:E9:4D:67:CB:0A:97:49:73:45:47:7D:D4:DB:F7:69:2A:D7:D6:63:D2:6F:23:A7:68:FE:EF:75:C8` |

## Digital Asset Links

`web/.well-known/assetlinks.json` is published by the Pages workflow at
`https://mementomori.carbonlg.com/.well-known/assetlinks.json`. It proves the app and the site
belong together. Until it is live (merged to `main` and deployed), the app still works but
Chrome shows a small URL bar at the top. After deploy, the bar goes away. You may need to
clear Chrome's data or reinstall once on a phone that cached the old result.

If the app is later signed by **Google Play App Signing**, add the Play app-signing
SHA-256 (Play Console > Setup > App signing) as a second entry in
`sha256_cert_fingerprints` and in `fingerprints` in `twa-manifest.json`.

## Signing key (keep it safe)

- Keystore: `~/.android-keys/memento-mori.jks` (chmod 600)
- Passwords: `~/.android-keys/memento-mori.env` (chmod 600), variables
  `BUBBLEWRAP_KEYSTORE_PASSWORD` and `BUBBLEWRAP_KEY_PASSWORD`
- Back both files up somewhere private (for example a password manager). Every update of an
  installed app must be signed with the same key. Losing it means users must uninstall and
  reinstall, and the Play upload key would need a reset.

## Toolchain (WSL Ubuntu, no sudo)

One-time setup. Versions used for the first build: Temurin JDK 17.0.21, Android
cmdline-tools 19.0, build-tools 35/36.1, platform android-36, Bubblewrap CLI 1.28.1, Node 22.

```bash
mkdir -p ~/opt ~/android-sdk/cmdline-tools
curl -sL 'https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse' | tar xz -C ~/opt
curl -sLo /tmp/clt.zip https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip
unzip -q /tmp/clt.zip -d ~/android-sdk/cmdline-tools && mv ~/android-sdk/cmdline-tools/cmdline-tools ~/android-sdk/cmdline-tools/latest
ln -sfn ~/android-sdk/cmdline-tools/latest ~/android-sdk/tools   # Bubblewrap checks for <sdk>/tools
export JAVA_HOME=$(ls -d ~/opt/jdk-17*) PATH=$(ls -d ~/opt/jdk-17*)/bin:$PATH
yes | ~/android-sdk/cmdline-tools/latest/bin/sdkmanager --licenses
~/android-sdk/cmdline-tools/latest/bin/sdkmanager 'platform-tools' 'build-tools;35.0.0' 'platforms;android-36'
npm i -g @bubblewrap/cli
```

Create the signing key once (skip if `~/.android-keys/memento-mori.jks` exists):

```bash
mkdir -p ~/.android-keys && chmod 700 ~/.android-keys
PW=$(openssl rand -base64 24 | tr -d '/+=')
printf 'BUBBLEWRAP_KEYSTORE_PASSWORD=%s\nBUBBLEWRAP_KEY_PASSWORD=%s\n' "$PW" "$PW" > ~/.android-keys/memento-mori.env
keytool -genkeypair -keystore ~/.android-keys/memento-mori.jks -alias memento-mori -keyalg RSA -keysize 2048 \
  -validity 10000 -storepass "$PW" -keypass "$PW" -dname 'CN=Carbon Law Group APLC, O=Carbon Law Group APLC, C=US'
chmod 600 ~/.android-keys/*
```

A new key has a new SHA-256: update `web/.well-known/assetlinks.json` and `twa-manifest.json`.

## Build

```bash
android/build.sh          # signed android/app-release-signed.apk + android/app-release-bundle.aab
android/build.sh --copy   # also copies both to C:\Users\bestf\Desktop\Carbon Law\Memento Mori Android\
```

Before a new release, raise `appVersionCode` (and `appVersion`) in `twa-manifest.json`, then
regenerate the gradle project and build:

```bash
cd android && bubblewrap update --skipVersionUpgrade && ./build.sh --copy
```

`bubblewrap update` rewrites `app/`, `build.gradle` etc. from `twa-manifest.json`. Edit the
manifest, not the generated files.

## Install on a phone

Simplest: copy `MementoMori.apk` to the phone (Google Drive, email to yourself, or USB),
tap it, allow "Install unknown apps" for the app that opened it, then tap Install.
Chrome must be installed and up to date on the phone.

With adb from Windows (USB debugging on: Settings > About phone > tap Build number 7 times,
then Settings > System > Developer options > USB debugging):

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install -r "C:\Users\bestf\Desktop\Carbon Law\Memento Mori Android\MementoMori.apk"
```

For Wi-Fi instead of USB: Developer options > Wireless debugging > Pair device with pairing
code, then `adb pair <ip>:<port>` and `adb connect <ip>:<port>` before `adb install`.

## Test in the emulator (from WSL)

```bash
SDK='C:\Users\bestf\AppData\Local\Android\Sdk'; ADB=/mnt/c/Users/bestf/AppData/Local/Android/Sdk/platform-tools/adb.exe
powershell.exe -c "Start-Process '$SDK\emulator\emulator.exe' -ArgumentList '-avd','Medium_Phone_API_37.0','-no-snapshot-load'"
$ADB wait-for-device && $ADB install -r 'C:\Users\bestf\Desktop\Carbon Law\Memento Mori Android\MementoMori.apk'
$ADB shell am start -n com.carbonlawgroup.mementomori/.LauncherActivity
$ADB exec-out screencap -p > /tmp/mm.png
$ADB emu kill
```

## Play Store (later)

Upload `app-release-bundle.aab`. Opt in to Play App Signing with this keystore as the upload
key, then add Play's app-signing SHA-256 to `assetlinks.json` (see above).
