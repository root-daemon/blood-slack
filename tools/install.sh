#!/bin/zsh
# Builds the app and installs it to ~/Applications/Blood Slack.app.
set -e
cd ${0:A:h}/..
export PATH="$HOME/.blood/bin:$PATH"
command -v blood >/dev/null || { echo "Install Blood first: https://github.com/anomalyco/blood"; exit 1; }
APP="${BLOOD_SLACK_APP:-$HOME/Applications/Blood Slack.app}"
SIGN="${BLOOD_SLACK_SIGNING:-$HOME/.config/blood-slack-signing}"
NAME="Blood Slack Local"
# The Rust version of this app made an identity already; macOS knows its notification choice by it.
if [ -z "$BLOOD_SLACK_SIGNING" ] && [ -f "$HOME/.config/rust-slack-signing/signing.keychain-db" ]; then
  SIGN="$HOME/.config/rust-slack-signing"; NAME="Rust Slack Local"
fi

# macOS only lets signed apps post notifications, and remembers that choice per identity. This
# makes one self-signed identity in its own keychain. It is not trusted for anything else and
# the login keychain is not touched.
if [ ! -f "$SIGN/signing.keychain-db" ]; then
  mkdir -p "$SIGN"; chmod 700 "$SIGN"
  T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
  (umask 077; /usr/bin/openssl rand -hex 24 > "$SIGN/password")
  PW=$(<"$SIGN/password")
  cat > "$T/cert.cnf" <<CNF
[req]
distinguished_name=dn
x509_extensions=v3
prompt=no
[dn]
CN=$NAME
[v3]
basicConstraints=critical,CA:false
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,codeSigning
CNF
  /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -keyout "$T/key.pem" -out "$T/cert.pem" -days 3650 -config "$T/cert.cnf" 2>/dev/null
  /usr/bin/openssl pkcs12 -export -inkey "$T/key.pem" -in "$T/cert.pem" -out "$T/id.p12" -passout pass:local -name "$NAME"
  security create-keychain -p "$PW" "$SIGN/signing.keychain-db"
  security set-keychain-settings "$SIGN/signing.keychain-db"
  security unlock-keychain -p "$PW" "$SIGN/signing.keychain-db"
  security import "$T/id.p12" -k "$SIGN/signing.keychain-db" -P local -T /usr/bin/codesign >/dev/null
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$PW" "$SIGN/signing.keychain-db" >/dev/null 2>&1
fi

mkdir -p target "$APP/Contents/MacOS" "$APP/Contents/Resources"
blood build slack.main -o target/blood-slack
if [ -z "$BLOOD_SLACK_APP" ] && pgrep -x blood-slack >/dev/null; then
  # Asking it to quit lets it save drafts and its window position.
  osascript -e 'tell application id "local.blood-slack" to quit' >/dev/null 2>&1 || true
  for i in {1..30}; do pgrep -x blood-slack >/dev/null || break; sleep 0.1; done
  pkill -x blood-slack 2>/dev/null || true
fi
cp tools/Info.plist "$APP/Contents/Info.plist"
cp tools/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
cp target/blood-slack "$APP/Contents/MacOS/blood-slack.new"
mv -f "$APP/Contents/MacOS/blood-slack.new" "$APP/Contents/MacOS/blood-slack"
security unlock-keychain -p "$(<"$SIGN/password")" "$SIGN/signing.keychain-db"
codesign --force --keychain "$SIGN/signing.keychain-db" --sign "$NAME" "$APP"
echo "Installed $APP"
