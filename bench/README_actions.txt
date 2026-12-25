User-action timing against a fake Slack behind a delay proxy (loopback only, throwaway HOME, env tokens).
  bench/fake_actions.py   Web API + Socket Mode + upload/download endpoints
  bench/delay_proxy.py    adds RTT (half each way, one RTT per new connection) and a per-connection bandwidth cap
  bench/run_actions.py    runs the app headless with a drive script and BLOOD_SLACK_BENCH=1, prints timed BENCH lines
  bench/d_*.txt           drive scripts: open, scroll back, send, live events, files
Example: LIVE_EVERY=1 python3 -I bench/run_actions.py target/blood-slack bench/d_live.txt 300 0 14 30 200 --quiet
