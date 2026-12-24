"""Times how fast channels show and guest names arrive, against bench/fake_slack.py. Uses a throwaway
HOME and tokens from the environment, so the real app folder and the Keychain are never touched.
Build the app with `git apply bench/bench_lines.patch` first: it prints the BENCH lines read here.
usage: python3 -I bench/run_bench.py APP CHANNELS GUESTS RTT_MS SECONDS [--rate429 P] [--drop N,SECONDS] [--port N]"""
import argparse, os, re, shutil, subprocess, sys, tempfile, threading, time

ap = argparse.ArgumentParser()
ap.add_argument("app"); ap.add_argument("chans", type=int); ap.add_argument("guests", type=int)
ap.add_argument("rtt", type=int); ap.add_argument("secs", type=float)
ap.add_argument("--rate429", type=float, default=0)
ap.add_argument("--drop", default="", help="N,SECONDS: stop the server once N users.info calls were answered, start it again after SECONDS")
ap.add_argument("--port", type=int, default=0); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
port = a.port or 18000 + os.getpid() % 1000
tmp = tempfile.mkdtemp(); home = os.path.join(tmp, "home"); os.mkdir(home)
logf = os.path.join(tmp, "log.tsv")
env = dict(os.environ, EXTERNAL=str(a.guests), RATE429=str(a.rate429), SEED=str(a.seed))
def serve(): return subprocess.Popen([sys.executable, "-I", os.path.join(here, "fake_slack.py"), str(port), "50", str(a.chans), str(a.rtt), logf], env=env)
srv = serve(); time.sleep(0.7)
appenv = {"HOME": home, "PATH": "/usr/bin:/bin", "SLACK_API_BASE": f"http://127.0.0.1:{port}", "SLACK_USER_TOKEN": "xoxp-bench-token-1234", "SLACK_APP_TOKEN": "xapp-bench-token-1234"}
t0 = time.time()
app = subprocess.Popen([a.app, "--headless-render"], env=appenv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
want = a.chans * a.guests
first = shown = named = None
last = (0, 0)
def read():
    global first, shown, named, last
    for line in app.stderr:
        m = re.match(r"BENCH loaded=(\d+) guests=(\d+) named=(\d+)", line)
        if not m: continue
        if os.environ.get("BENCH_DEBUG"): print(f"{time.time()-t0:.2f} {line.strip()}", file=sys.stderr)
        t = time.time() - t0; loaded, g, n = map(int, m.groups())
        last = (g, n)
        if first is None and loaded >= 1: first = t
        if shown is None and loaded >= a.chans: shown = t
        if named is None and loaded >= a.chans and g >= want and n >= want: named = t
threading.Thread(target=read, daemon=True).start()
if a.drop:
    n, gap = a.drop.split(",")
    while time.time() - t0 < a.secs and sum(1 for l in open(logf) if "\tusers.info\t" in l) < int(n): time.sleep(0.02)
    srv.kill(); srv.wait(); time.sleep(float(gap)); srv = serve()
while time.time() - t0 < a.secs and named is None: time.sleep(0.1)
time.sleep(0.5)
app.kill(); srv.kill(); app.wait(); srv.wait()
info = [l.split("\t") for l in open(logf) if "\tusers.info\t" in l]
ok = [r[3].strip() for r in info if r[3].strip() != "429"]
dups = len(ok) - len(set(ok))
ev = sorted([(float(r[0]), 1) for r in info] + [(float(r[1]), -1) for r in info], key=lambda e: (e[0], e[1]))
cur = peak = 0
for _, d in ev: cur += d; peak = max(peak, cur)
fmt = lambda x: "-" if x is None else f"{x:.2f}"
print(f"first_shown={fmt(first)} all_shown={fmt(shown)} all_named={fmt(named)} users_info={len(info)} answered={len(ok)} dup={dups} peak_in_flight={peak} names={last[1]}/{last[0]} n429={sum(1 for l in open(logf) if l.rstrip().endswith(chr(9)+'429'))}")
shutil.rmtree(tmp, ignore_errors=True)
