"""Runs the app headless against bench/fake_actions.py behind bench/delay_proxy.py with a drive script.
Throwaway HOME and env-var tokens: the real app folder and the Keychain are never touched.
Build with BLOOD_SLACK_BENCH support (bench lines in main.blood), then:
usage: python3 -I bench/run_actions.py APP DRIVE RTT_MS KBIT SECONDS CHANNELS HISTORY [--until REGEX]
Prints every BENCH line as `+ms what` from the first request, then the server log."""
import argparse, os, re, shutil, subprocess, sys, tempfile, time

ap = argparse.ArgumentParser()
for k in ("app", "drive"): ap.add_argument(k)
for k in ("rtt", "kbit"): ap.add_argument(k, type=int)
ap.add_argument("secs", type=float); ap.add_argument("chans", type=int); ap.add_argument("hist", type=int)
ap.add_argument("--until", default=""); ap.add_argument("--quiet", action="store_true")
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
sport = 20000 + os.getpid() % 900; pport = sport + 1000
tmp = tempfile.mkdtemp(); home = os.path.join(tmp, "home"); os.makedirs(home + "/Downloads")
logf = os.path.join(tmp, "srv.tsv")
srv = subprocess.Popen([sys.executable, "-I", os.path.join(here, "fake_actions.py"), str(sport), str(pport), str(a.chans), str(a.hist), logf])
os.environ["PROXY_LOG"] = logf + ".conn"
prx = subprocess.Popen([sys.executable, "-I", os.path.join(here, "delay_proxy.py"), str(pport), str(sport), str(a.rtt), str(a.kbit)])
# `attach @FILE` in a drive script gets a fresh file of UPLOAD_MB (default 20) random bytes.
drive = os.path.join(tmp, "drive.txt")
up = os.path.join(tmp, "upload.bin")
with open(up, "wb") as f: f.write(os.urandom(int(os.environ.get("UPLOAD_MB", "20")) << 20))
with open(drive, "w") as f: f.write(open(a.drive).read().replace("@FILE", up))
time.sleep(1.0)
env = {"HOME": home, "PATH": "/usr/bin:/bin", "SLACK_API_BASE": f"http://127.0.0.1:{pport}", "SLACK_USER_TOKEN": "xoxp-bench-token-1234",
       "SLACK_APP_TOKEN": "xapp-bench-token-1234", "BLOOD_SLACK_DRIVE": drive, "BLOOD_SLACK_BENCH": "1"}
app = subprocess.Popen([a.app, "--headless-render"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
lines = []
t_end = time.time() + a.secs
os.set_blocking(app.stderr.fileno(), False)
buf = ""
while time.time() < t_end and app.poll() is None:
    try: chunk = app.stderr.read() or ""
    except Exception: chunk = ""
    buf += chunk
    while "\n" in buf:
        l, buf = buf.split("\n", 1)
        if l.startswith("BENCH "): lines.append(l)
        if a.until and re.search(a.until, l): t_end = min(t_end, time.time() + 0.3)
    time.sleep(0.02)
for p in (app, prx, srv): p.kill()
for p in (app, prx, srv): p.wait()
srvlog = [l.rstrip("\n").split("\t") for l in open(logf)]
t0 = float(srvlog[0][0]) * 1000 if srvlog else 0
for l in lines:
    _, ms, what = l.split(" ", 2)
    m = re.match(r"received \S+ live (\d+)", what)
    extra = f"  latency_ms={int(ms) - int(m.group(1))}" if m else ""
    print(f"+{int(ms) - t0:8.0f} {what}{extra}")
if not a.quiet:
    print("--- server (start ms, end ms, method, detail)")
    for r in srvlog: print(f"+{float(r[0])*1000 - t0:8.0f} +{float(r[1])*1000 - t0:8.0f} {r[2]} {r[3][:90]}")
try:
    conns = [l.split("\t") for l in open(logf + ".conn")]
    if not a.quiet or os.environ.get("CONNS"):
        for c in conns: print(f"+{float(c[0])*1000 - t0:8.0f} proxy conn #{c[2].strip()}")
    print(f"connections opened: {len(conns)}")
except FileNotFoundError: pass
print(f"downloads: {os.listdir(home + '/Downloads')}")
shutil.rmtree(tmp, ignore_errors=True)
