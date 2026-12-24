"""Fake Slack Web API for timing start-up round trips. Loopback only.
usage: python3 -I bench/fake_slack.py PORT USERS CHANNELS RTT_MS LOG
env: EXTERNAL guests per channel, SHARED=1 same guests in every channel, RATE429 share of answers
that are 429 (seeded), SEED."""
import json, os, random, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT, USERS, CHANS, RTT, LOG = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]) / 1000, sys.argv[5]
EXTERNAL = int(os.environ.get("EXTERNAL", "0"))
SHARED = os.environ.get("SHARED") == "1"
RATE429 = float(os.environ.get("RATE429", "0"))
rng = random.Random(int(os.environ.get("SEED", "1")))
lock = threading.Lock()
log = open(LOG, "a")

def user(i):
    return {"id": f"U{i}", "name": f"user.{i}", "real_name": f"User {i}", "profile": {"display_name": f"User {i}", "real_name": f"User {i}"}}

def conv(i):
    if i % 2:
        return {"id": f"D{i}", "is_im": True, "user": f"U{i % USERS}", "updated": 1700000000000 + i}
    return {"id": f"C{i}", "name": f"room-{i}", "is_channel": True, "num_members": 10, "updated": 1700000000000 + i}

def page(items, q, key, maxlimit):
    limit = min(int(q.get("limit", ["100"])[0]), maxlimit)
    start = int(q.get("cursor", ["0"])[0] or 0)
    end = min(start + limit, len(items))
    return {"ok": True, key: items[start:end], "response_metadata": {"next_cursor": str(end) if end < len(items) else ""}}

def guest(ch, j):
    return f"Wx{j}" if SHARED else f"W{ch}x{j}"

USERS_L = [user(i) for i in range(USERS)]
CONVS_L = [conv(i) for i in range(CHANS)]

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def answer(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        n = int(self.headers.get("content-length") or 0)
        if n: self.rfile.read(n)
        m = u.path.rsplit("/", 1)[-1]
        t = time.time()
        time.sleep(RTT)
        with lock: limited = rng.random() < RATE429
        if limited:
            with lock: log.write(f"{t:.3f}\t{time.time():.3f}\t{m}\t429\n"); log.flush()
            self.send_response(429); self.send_header("retry-after", "1"); self.send_header("content-length", "0"); self.end_headers()
            return
        if m == "auth.test": body = {"ok": True, "user_id": "U0", "team_id": "T1", "team": "Bench", "url": "https://bench.slack.com/"}
        elif m == "users.list": body = page(USERS_L, q, "members", 1000)
        elif m == "users.conversations": body = page(CONVS_L, q, "channels", 1000)
        elif m == "conversations.history":
            ch = q.get("channel", ["X"])[0]
            # Guests write, and the last one mentions the first.
            ext = [{"type": "message", "user": guest(ch, j), "text": "from a guest" + (f" <@{guest(ch, 0)}>" if j == EXTERNAL - 1 else ""), "ts": f"1700000001.{j:06d}"} for j in range(EXTERNAL)]
            body = {"ok": True, "messages": [{"type": "message", "user": "U1", "text": "hi", "ts": "1700000000.000100"}] + ext, "has_more": False}
        elif m == "conversations.info": body = {"ok": True, "channel": {"id": q.get("channel", [""])[0], "last_read": "1700000000.000100"}}
        elif m == "users.info":
            uid = q.get("user", ["U9"])[0]
            body = {"ok": True, "user": {"id": uid, "name": uid.lower(), "profile": {"display_name": "Guest " + uid}}}
        elif m == "apps.connections.open": body = {"ok": False, "error": "invalid_auth"}
        elif m == "users.getPresence": body = {"ok": True, "presence": "away"}
        else: body = {"ok": True}
        data = json.dumps(body).encode()
        with lock:
            log.write(f"{t:.3f}\t{time.time():.3f}\t{m}\t{q.get('user', q.get('cursor', ['']))[0]}\n"); log.flush()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    do_GET = answer
    do_POST = answer

ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
