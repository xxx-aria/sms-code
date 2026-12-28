#!/usr/bin/env bash
# Builds the signed release APK: android/dist/otp-bridge.apk
#
# The first run creates the signing key in ~/.local/share/otp-bridge/android/
# (outside the repository, never committed). Keep that folder: updates of the app
# must be signed with the same key, otherwise the phone refuses to update and the
# app has to be removed and paired again.
set -euo pipefail
cd "$(dirname "$0")"

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
data="${XDG_DATA_HOME:-$HOME/.local/share}/otp-bridge/android"
props="$data/keystore.properties"

if [[ ! -f "$props" ]]; then
  echo "Creating the app signing key (once)…"
  mkdir -p "$data"
  chmod 700 "$data"
  OTPB_STOREPASS="$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 40)"
  export OTPB_STOREPASS
  keytool -genkeypair -keystore "$data/release.jks" -storetype PKCS12 -alias otpbridge \
    -keyalg RSA -keysize 4096 -validity 36500 -dname "CN=OTP Bridge" \
    -storepass:env OTPB_STOREPASS -keypass:env OTPB_STOREPASS >/dev/null
  umask 077
  cat > "$props" <<EOF
storeFile=$data/release.jks
storePassword=$OTPB_STOREPASS
keyAlias=otpbridge
keyPassword=$OTPB_STOREPASS
EOF
  chmod 600 "$props" "$data/release.jks"
  unset OTPB_STOREPASS
fi

./gradlew --quiet :core:test :app:assembleRelease

mkdir -p dist
cp app/build/outputs/apk/release/app-release.apk dist/otp-bridge.apk
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify dist/otp-bridge.apk
echo "Built: $(pwd)/dist/otp-bridge.apk ($(du -h dist/otp-bridge.apk | cut -f1))"
