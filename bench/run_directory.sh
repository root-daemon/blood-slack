#!/bin/sh
# Times the directory load (users.list + users.conversations) against bench/fake_slack.py.
# Throwaway HOME, env-var tokens: the real app folder and the Keychain are never touched.
# usage: [RATE=20] [DROP=3] bench/run_directory.sh BINARY USERS CHANNELS RTT_MS MAX_SECONDS
# Prints: requests, sidebar_s (last users.conversations page answered), full_s (last directory page
# answered), both from the first request. It waits for the backfill, which starts after the full sync.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
bin=$1; users=$2; chans=$3; rtt=$4; secs=$5
port=$((18000 + $$ % 1000))
tmp=$(mktemp -d); mkdir -p "$tmp/home"
RATE=${RATE:-0} DROP=${DROP:-0} REJECT_BIG=${REJECT_BIG:-0} python3 -I "$here/bench/fake_slack.py" $port $users $chans $rtt "$tmp/log.tsv" & srv=$!
sleep 1
HOME="$tmp/home" SLACK_API_BASE="http://127.0.0.1:$port" SLACK_USER_TOKEN=xoxp-bench-token-1234 SLACK_APP_TOKEN=xapp-bench-token-1234 \
  "$bin" --headless-render >/dev/null 2>&1 & app=$!
i=0
while [ $i -lt $((secs * 10)) ] && [ "$(grep -c conversations.history "$tmp/log.tsv" 2>/dev/null)" -lt 5 ]; do sleep 0.1; i=$((i + 1)); done
kill $app 2>/dev/null || true; kill $srv 2>/dev/null || true; wait 2>/dev/null || true
awk -F'\t' -v u=$users -v c=$chans -v r=$rtt '
  NR==1 {f=$1}
  $3 ~ /^users\.(list|conversations)/ {n++}
  $3 ~ /-rejected$/ {rej++}
  $3=="users.list-429" {lim++}
  $4=="DROP" {drop++}
  $3=="users.conversations" {side=$2}
  $3 ~ /^users\.(list|conversations)/ {full=$2}
  $3=="conversations.history" {hist++}
  END {printf "users=%d chans=%d rtt=%d requests=%d (429s=%d drops=%d rejected=%d) sidebar_s=%.2f full_s=%s\n", u, c, r, n+drop, lim, drop, rej, side-f, (hist >= 5) ? sprintf("%.2f", full-f) : "TIMEOUT"}' "$tmp/log.tsv"
cp "$tmp/log.tsv" "${LOGCOPY:-/dev/null}" 2>/dev/null || true
rm -rf "$tmp"
