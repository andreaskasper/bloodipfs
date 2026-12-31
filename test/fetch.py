#!/usr/bin/env python3
"""Several sources at once: fast ones, slow ones, liars and dead ends, all on this machine.

    python3 test/fetch.py build/bloodipfs
"""
import http.client, http.server, json, os, random, shutil, socket, subprocess, sys, tempfile, threading, time

BIN = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="bipfs-fetch-")
os.environ.update(BIPFS_ROUTERS="", BIPFS_API="off", BIPFS_SWARM="off")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(repo, *args, ok=True, **env):
    p = subprocess.run([BIN, *args], capture_output=True, text=True, env=dict(os.environ, BIPFS_DHT="off", BLOODIPFS_PATH=f"{TMP}/{repo}", **env), timeout=120)
    if (p.returncode == 0) != ok:
        sys.exit(f"{args}: {p.returncode} {p.stderr}")
    return p.stdout if ok else p.stderr


class Source:
    """A gateway in front of the real one that takes its time, loses things or lies."""

    def __init__(self, delay=0.0, missing=0.0, broken=0.0, lies=0.0, hang=0.0):
        self.served = 0
        me, rng = self, random.Random(1)

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                super().setup()

            def do_GET(self):
                time.sleep(delay)
                r = rng.random()
                if r < hang:
                    time.sleep(20)
                r = rng.random()
                if r < missing:
                    return self.reply(404, b"")
                if r < missing + broken:
                    return self.reply(502, b"")
                if r < missing + broken + lies:
                    return self.reply(200, b"trust me")
                c = http.client.HTTPConnection("127.0.0.1", ORIGIN)
                c.request("GET", self.path)
                a = c.getresponse()
                body = a.read()
                c.close()
                me.served += 1
                self.reply(a.status, body)

            def reply(self, status, body):
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *_):
                pass

        class S(http.server.ThreadingHTTPServer):
            request_queue_size = 256

        self.server = S(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


ORIGIN = port()
node = None
try:
    tree = f"{TMP}/tree"
    os.makedirs(tree)
    rng = random.Random(3)
    for i in range(1500):
        open(f"{tree}/{i}", "wb").write(rng.randbytes(rng.randrange(1, 20000)))
    open(f"{tree}/big", "wb").write(rng.randbytes(40 << 20))
    root = run("origin", "add", "-r", "-q", tree).strip()
    node = subprocess.Popen([BIN, "serve"], env=dict(os.environ, BIPFS_DHT="off", BLOODIPFS_PATH=f"{TMP}/origin", BIPFS_GATEWAY=f"127.0.0.1:{ORIGIN}"), stderr=subprocess.DEVNULL)
    time.sleep(0.5)

    def fetch(name, sources, limit, ok=True):
        t = time.time()
        out = run(name, "fetch", root, ok=ok, BIPFS_GATEWAYS=",".join(s if isinstance(s, str) else s.url for s in sources))
        t = time.time() - t
        assert t < limit, (name, t)
        if ok:
            assert run(name, "verify").strip().endswith("all good") and run(name, "stat").split("blocks")[1].split()[0] == run("origin", "stat").split("blocks")[1].split()[0]
        print(f"{name}: {t:.1f} s, " + ", ".join("-" if isinstance(s, str) else str(s.served) for s in sources))
        return out

    dead = f"http://127.0.0.1:{port()}"
    fetch("direct", [f"http://127.0.0.1:{ORIGIN}"], 10)
    fetch("one", [Source(0.02)], 60)
    three = [Source(0.02), Source(0.02), Source(0.02)]
    fetch("three", three, 40)
    assert min(s.served for s in three) > 200, "the work is not shared"
    # A crawling source must not hold up a fast one.
    slow, fast = Source(1.5), Source(0.005)
    fetch("slow and fast", [slow, fast], 25)
    assert fast.served > slow.served * 5
    fetch("trouble", [dead, Source(0.002, lies=1), Source(0.002, missing=0.3), Source(0.002, broken=0.1), Source(0.002)], 40)
    fetch("hanging", [Source(0.002, hang=0.004), Source(0.002)], 60)
    err = fetch("nobody", [dead, Source(missing=1)], 30, ok=False)
    assert "nobody could deliver" in err and "does not have it" in err, err
    print("ok")
finally:
    if node:
        node.kill()
    shutil.rmtree(TMP, ignore_errors=True)
