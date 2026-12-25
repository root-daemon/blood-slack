"""TCP proxy that adds latency (RTT/2 each way) and an optional bandwidth cap. Loopback only.
usage: python3 -I bench/delay_proxy.py LISTEN_PORT TARGET_PORT RTT_MS [KBIT_PER_S]"""
import asyncio, sys, time

LP, TP, RTT = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]) / 1000
import os
LOGF = os.environ.get("PROXY_LOG", "")
RATE = int(sys.argv[4]) * 1000 / 8 if len(sys.argv) > 4 and int(sys.argv[4]) > 0 else 0  # bytes/s

async def pipe(r, w):
    q = asyncio.Queue()
    async def feed():
        while True:
            b = await r.read(16384)
            q.put_nowait((time.monotonic(), b))
            if not b: return
    async def drain():
        free_at = 0.0  # when the link is free again (bandwidth)
        while True:
            t, b = await q.get()
            if RATE and b:
                free_at = max(free_at, t) + len(b) / RATE
                arrive = free_at + RTT / 2
            else:
                arrive = t + RTT / 2
            d = arrive - time.monotonic()
            if d > 0: await asyncio.sleep(d)
            if not b:
                try: w.write_eof()
                except Exception: pass
                return
            w.write(b)
            try: await w.drain()
            except Exception: return
    await asyncio.gather(feed(), drain(), return_exceptions=True)

CONNS = [0]
async def handle(cr, cw):
    CONNS[0] += 1
    if LOGF:
        with open(LOGF, "a") as f: f.write(f"{time.time():.3f}\tconn\t{CONNS[0]}\n")
    try:
        await asyncio.sleep(RTT)  # TCP handshake: one round trip before the first byte
        sr, sw = await asyncio.open_connection("127.0.0.1", TP)
    except Exception:
        cw.close(); return
    await asyncio.gather(pipe(cr, sw), pipe(sr, cw), return_exceptions=True)
    for w in (cw, sw):
        try: w.close()
        except Exception: pass

async def main():
    s = await asyncio.start_server(handle, "127.0.0.1", LP)
    async with s: await s.serve_forever()

asyncio.run(main())
