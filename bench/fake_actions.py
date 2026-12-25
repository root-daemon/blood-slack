"""Fake Slack (Web API, Socket Mode, file upload/download) for timing user actions. Loopback only.
usage: python3 -I bench/fake_actions.py PORT PUBLIC_PORT CHANNELS HISTORY LOG
PUBLIC_PORT: where the app reaches us (a delay proxy in front), used in URLs we hand out.
HISTORY: messages in every channel. LOG: one line per request: start, end, method, detail.
env: LIVE_EVERY=S  send a message event on the socket every S seconds (text "live <wall ms>").
     FILE_MB=N     size of the downloadable file. WS_FAIL=1 refuse the socket upgrade (404)."""
import base64, hashlib, json, os, struct, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT, PUB, CHANS, HIST, LOG = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
LIVE_EVERY = float(os.environ.get("LIVE_EVERY", "0"))
FILE_MB = int(os.environ.get("FILE_MB", "20"))
WS_FAIL = os.environ.get("WS_FAIL") == "1"
BASE = f"http://127.0.0.1:{PUB}"
lock = threading.Lock()
log = open(LOG, "w")
BLOB = os.urandom(FILE_MB << 20)
NOW = int(time.time())
seq = [0]

def note(t, m, d=""):
    with lock: log.write(f"{t:.3f}\t{time.time():.3f}\t{m}\t{d}\n"); log.flush()

def user(i):
    return {"id": f"U{i}", "name": f"user.{i}", "real_name": f"User {i}", "profile": {"display_name": f"User {i}", "real_name": f"User {i}"}}

def conv(i):
    return {"id": f"C{i}", "name": f"room-{i}", "is_channel": True, "is_member": True, "num_members": 10, "updated": 1700000000000 + i}

def ts_of(j):  # message j of HIST, j=0 oldest
    return f"{NOW - 10 * (HIST - j)}.{j:06d}"

def msg(ch, j):
    m = {"type": "message", "user": f"U{1 + j % 20}", "text": f"message {j} in {ch}", "ts": ts_of(j)}
    if j == HIST - 1 and ch == "C1": m["files"] = [{"id": "F1", "name": "big.bin", "title": "big.bin", "mimetype": "application/octet-stream", "size": len(BLOB), "url_private": f"{BASE}/files/big.bin", "url_private_download": f"{BASE}/files/big.bin"}]
    return m

def history(ch, q):
    limit = min(int(q.get("limit", ["100"])[0]), 999)
    latest = q.get("latest", [""])[0]
    oldest = q.get("oldest", [""])[0]
    incl = q.get("inclusive", ["false"])[0] in ("true", "1")
    idx = list(range(HIST))
    if latest: idx = [j for j in idx if float(ts_of(j)) < float(latest) or (incl and ts_of(j) == latest)]
    if oldest:
        idx = [j for j in idx if float(ts_of(j)) > float(oldest)]
        page = idx[:limit]
        return {"ok": True, "messages": [msg(ch, j) for j in reversed(page)], "has_more": len(idx) > limit}
    page = idx[-limit:] if limit else []
    return {"ok": True, "messages": [msg(ch, j) for j in reversed(page)], "has_more": len(idx) > len(page)}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def reply(self, body, t, m, d=""):
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(200)
        self.send_header("content-type", "application/json" if not isinstance(body, bytes) else "application/octet-stream")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        note(t, m, d)
    def answer(self):
        t = time.time()
        u = urlparse(self.path)
        if u.path == "/ws": return self.socket()
        q = parse_qs(u.query)
        n = int(self.headers.get("content-length") or 0)
        raw = b""
        if n:
            left = n
            parts = []
            while left:
                c = self.rfile.read(min(left, 1 << 20))
                if not c: break
                parts.append(c); left -= len(c)
            raw = b"".join(parts)
        if u.path == "/upload":
            return self.reply({"ok": True}, t, "upload", str(len(raw)))
        if u.path.startswith("/files/"):
            return self.reply(BLOB, t, "download", str(len(BLOB)))
        ctype = self.headers.get("content-type", "")
        if raw and "json" in ctype:
            try: q.update({k: [str(v)] for k, v in json.loads(raw).items()})
            except Exception: pass
        elif raw: q.update(parse_qs(raw.decode(errors="replace")))
        m = u.path.rsplit("/", 1)[-1]
        d = ""
        if m == "auth.test": body = {"ok": True, "user_id": "U0", "team_id": "T1", "team": "Bench", "url": "https://bench.slack.com/"}
        elif m == "users.list": body = {"ok": True, "members": [user(i) for i in range(50)], "response_metadata": {"next_cursor": ""}}
        elif m == "users.conversations": body = {"ok": True, "channels": [conv(i) for i in range(CHANS)], "response_metadata": {"next_cursor": ""}}
        elif m == "conversations.history":
            ch = q.get("channel", ["X"])[0]
            body = history(ch, q)
            d = f"{ch} latest={q.get('latest', [''])[0]} limit={q.get('limit', [''])[0]} got={len(body['messages'])}"
        elif m == "conversations.info": body = {"ok": True, "channel": {"id": q.get("channel", [""])[0], "last_read": ts_of(HIST - 1)}}
        elif m == "apps.connections.open": body = {"ok": True, "url": f"ws://127.0.0.1:{PUB}/ws"}
        elif m == "chat.postMessage":
            with lock: seq[0] += 1; k = seq[0]
            ts = f"{int(time.time())}.{k:06d}"
            body = {"ok": True, "ts": ts, "channel": q.get("channel", [""])[0], "message": {"type": "message", "user": "U0", "text": q.get("text", [""])[0], "ts": ts}}
            d = q.get("text", [""])[0]
        elif m == "files.getUploadURLExternal": body = {"ok": True, "upload_url": f"{BASE}/upload", "file_id": "F9"}
        else: body = {"ok": True}
        self.reply(body, t, m, d)
    do_GET = answer
    do_POST = answer

    def socket(self):
        if WS_FAIL:
            self.send_response(404); self.send_header("content-length", "0"); self.end_headers(); return
        key = self.headers["Sec-WebSocket-Key"]
        note(time.time(), "ws-upgrade", repr(key))
        acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        s = self.connection
        s.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
        wl = threading.Lock()
        def send(obj):
            p = json.dumps(obj).encode()
            h = bytes([0x81]) + (bytes([len(p)]) if len(p) < 126 else (bytes([126]) + struct.pack(">H", len(p)) if len(p) < 65536 else bytes([127]) + struct.pack(">Q", len(p))))
            with wl: s.sendall(h + p)
        def reader():
            try:
                while True:
                    b = s.recv(2)
                    if len(b) < 2: return
                    ln = b[1] & 127
                    if ln == 126: ln = struct.unpack(">H", s.recv(2))[0]
                    elif ln == 127: ln = struct.unpack(">Q", s.recv(8))[0]
                    if b[1] & 128: s.recv(4)
                    left = ln
                    while left: left -= len(s.recv(left))
                    if b[0] & 15 == 9:
                        with wl: s.sendall(bytes([0x8A, 0]))
            except OSError: return
        threading.Thread(target=reader, daemon=True).start()
        send({"type": "hello"}); note(time.time(), "ws-hello")
        k = 0
        try:
            while True:
                if LIVE_EVERY <= 0: time.sleep(1); continue
                time.sleep(LIVE_EVERY)
                k += 1
                ms = int(time.time() * 1000)
                send({"type": "events_api", "envelope_id": f"e{k}", "payload": {"event_id": f"Ev{k}", "event": {"type": "message", "channel": "C1", "user": "U2", "text": f"live {ms}", "ts": f"{int(time.time())}.{900000 + k:06d}"}}})
                note(time.time(), "ws-event", str(ms))
        except OSError: return

ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
