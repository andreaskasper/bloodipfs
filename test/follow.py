#!/usr/bin/env python3
"""A mirror that keeps itself up to date.

    python3 test/follow.py build/bloodipfs
"""
import http.server, json, os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request

BIN = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="bipfs-follow-")
procs, links = [], {}


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


GW, DNS, OWN = port(), port(), port()
OFF = dict(BIPFS_DHT="off", BIPFS_ROUTERS="", BIPFS_API="off", BIPFS_SWARM="off")
FAR = dict(os.environ, **OFF, BLOODIPFS_PATH=TMP + "/far", BIPFS_GATEWAY=f"127.0.0.1:{GW}")
NEAR = dict(os.environ, **OFF, BLOODIPFS_PATH=TMP + "/near", BIPFS_GATEWAYS=f"http://127.0.0.1:{GW}", BIPFS_GATEWAY=f"127.0.0.1:{OWN}", BIPFS_DNS=f"http://127.0.0.1:{DNS}/q")


class Dns(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        name = urllib.parse.parse_qs(self.path.split("?")[1])["name"][0].removeprefix("_dnslink.")
        body = json.dumps({"Answer": [{"data": f'"dnslink=/ipfs/{links[name]}"'}]} if name in links else {}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(env, *args, ok=True):
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True)
    if (p.returncode == 0) != ok:
        sys.exit(f"{args}: {p.returncode} {p.stderr}")
    return p.stdout.strip() if ok else p.stderr


def serve(env, at):
    procs.append(subprocess.Popen([BIN, "serve"], env=env, stderr=open(TMP + "/log", "a")))
    for _ in range(200):
        try:
            return socket.create_connection(("127.0.0.1", at), 1).close()
        except OSError:
            time.sleep(0.05)
    sys.exit("a node does not start")


def page():
    r = urllib.request.Request(f"http://127.0.0.1:{OWN}/", headers={"Host": "site.example.org"})
    return urllib.request.urlopen(r).read().decode()


def version(text, extra=b""):
    os.makedirs(TMP + "/site", exist_ok=True)
    open(TMP + "/site/index.html", "w").write(text)
    open(TMP + "/site/extra", "wb").write(extra)
    return run(FAR, "add", "-r", "-q", TMP + "/site")


def overdue():
    """Pretends that the last look was long ago."""
    f = TMP + "/near/followed"
    lines = [l.split(" ") for l in open(f).read().splitlines()]
    open(f, "w").write("".join(" ".join(l[:3] + ["5"]) + "\n" for l in lines))


def until(what, f):
    for _ in range(300):
        if f():
            return
        time.sleep(0.1)
    sys.exit(f"{what}\n{open(TMP + '/log').read()}")


try:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", DNS), Dns).serve_forever, daemon=True).start()
    first = version("one", random.randbytes(3_000_000))
    links["site.example.org"] = first
    serve(FAR, GW)
    assert "following" in run(NEAR, "follow", "--every", "1h", "--gc", "site.example.org")
    run(NEAR, "follow", "nobody.example.org", ok=False)
    run(NEAR, "follow", "--every", "5s", "site.example.org", ok=False)
    assert first in run(NEAR, "follow") and "every 1h gc" in run(NEAR, "follow")
    serve(NEAR, OWN)
    assert page() == "one"
    links["site.example.org"] = second = version("two")
    time.sleep(1)
    assert page() == "one", "it is not time yet"
    overdue()
    until("the mirror does not follow", lambda: page() == "two")
    # The old version went, with its large file.
    until("nothing was cleaned up", lambda: first not in run(NEAR, "pin", "ls"))
    until("nothing was cleaned up", lambda: subprocess.run([BIN, "cat", first + "/extra"], env=NEAR, capture_output=True).returncode != 0)
    assert subprocess.run([BIN, "cat", second + "/index.html"], env=NEAR, capture_output=True).stdout == b"two"

    # A name that breaks does not cost what is here.
    del links["site.example.org"]
    overdue()
    until("nobody complains", lambda: "leads nowhere" in open(TMP + "/log").read())
    assert page() == "two"
    run(NEAR, "follow", "--remove", "site.example.org")
    assert run(NEAR, "follow") == "" and second in run(NEAR, "pin", "ls")
    run(NEAR, "follow", "--remove", "site.example.org", ok=False)
    for p in procs:
        p.send_signal(signal.SIGTERM)
        assert p.wait(10) == 0
    print("ok")
finally:
    for p in procs:
        p.kill()
    shutil.rmtree(TMP, ignore_errors=True)
