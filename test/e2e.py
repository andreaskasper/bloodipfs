#!/usr/bin/env python3
"""End to end: the command line and a running node, with ordinary and hostile input.

    python3 test/e2e.py build/bloodipfs

Needs nothing but Python. `test/kubo.py` and `test/peers.py` add comparisons with Kubo.
"""
import base64, hashlib, http.client, http.server, json, os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time

from urllib.parse import parse_qs, quote, urlsplit

BIN = os.path.abspath(sys.argv[1])
# What is tested here must not depend on the public network.
os.environ["BIPFS_DHT"] = "off"
TMP = tempfile.mkdtemp(prefix="bipfs-e2e-")
rng = random.Random(7)
nodes = []


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(*args, repo="repo", data=None, ok=True, cwd=None):
    p = subprocess.run([BIN, *args], input=data, capture_output=True, cwd=cwd, env=dict(os.environ, BLOODIPFS_PATH=f"{TMP}/{repo}"))
    if ok is not None and (p.returncode == 0) != ok:
        sys.exit(f"{args}: exit {p.returncode}\n{p.stderr.decode()}")
    return p.stdout if ok is not False else p.stderr.decode()


def serve(repo="repo", **env):
    base = dict(os.environ, BLOODIPFS_PATH=f"{TMP}/{repo}", BIPFS_GATEWAY=f"127.0.0.1:{port()}", BIPFS_API="off", BIPFS_SWARM="off")
    base.update(env)
    p = subprocess.Popen([BIN, "serve"], env=base, stderr=subprocess.DEVNULL)
    nodes.append(p)
    at = int(base["BIPFS_GATEWAY"].split(":")[1])
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", at), 1).close()
            return p, at
        except OSError:
            time.sleep(0.05)
    sys.exit("the node does not start")


def get(at, path, method="GET", **headers):
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=20)
    c.request(method, path, headers={k.replace("_", "-"): v for k, v in headers.items()})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, dict((k.lower(), v) for k, v in r.getheaders()), body


def raw(at, data, wait=2.0):
    with socket.create_connection(("127.0.0.1", at), 5) as s:
        s.settimeout(wait)
        s.sendall(data)
        out = b""
        try:
            while chunk := s.recv(65536):
                out += chunk
        except (TimeoutError, ConnectionResetError):
            pass
        return out


def varint(b, i):
    n = shift = 0
    while True:
        n |= (b[i] & 127) << shift
        shift += 7
        i += 1
        if b[i - 1] < 128:
            return n, i


def car_blocks(b):
    """Checks every hash in a CAR and returns the digests in order."""
    n, i = varint(b, 0)
    i += n
    out = []
    while i < len(b):
        n, i = varint(b, i)
        sect = b[i:i + n]
        i += n
        cid = 34 if sect[0] == 0x12 else 36
        assert hashlib.sha256(sect[cid:]).digest() == sect[cid - 32:cid]
        out.append(sect[cid - 32:cid])
    return out


def command_line():
    tree = f"{TMP}/tree"
    os.makedirs(f"{tree}/sub/deep")
    big = rng.randbytes(5 * (1 << 20) + 123)
    files = {"big.bin": big, "sub/a.txt": b"hello\n", "sub/deep/b.txt": b"deep\n", "empty": b"", "sub/<b>&\"'.txt": b"odd\n", "ü/ä.txt": b"umlaut\n"}
    for name, data in files.items():
        os.makedirs(os.path.dirname(f"{tree}/{name}"), exist_ok=True)
        open(f"{tree}/{name}", "wb").write(data)
    assert "add -r" not in run("add", tree, ok=False) and "use -r" in run("add", tree, ok=False)
    root = run("add", "-r", "-q", tree).decode().strip()
    assert run("add", "-r", "-q", "-n", tree).decode().strip() == root
    assert run("add", "-q", "-", data=big).decode().strip() == run("add", "-q", f"{tree}/big.bin").decode().strip()
    assert run("add", "-q", "-", data=b"").decode().strip() == "bafkreihdwdcefgh4dqkjv67uzcmw7ojee6xedzdetojuzjevtenxquvyku"
    for name, data in files.items():
        assert run("cat", f"{root}/{name}") == data
        assert run("cat", f"/ipfs/{root}/{name}") == data
    run("get", root, "-o", f"{TMP}/back")
    assert subprocess.run(["diff", "-r", tree, f"{TMP}/back"]).returncode == 0
    run("get", root, "-o", f"{TMP}/back", ok=False)
    for bad in ["nonsense", root + "/nope", root + "/big.bin/x", "bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6an"]:
        run("cat", bad, ok=False)

    # What no pin needs goes, the rest stays.
    loose = run("add", "-q", "--no-pin", "-", data=b"loose").decode().strip()
    run("cat", loose)
    run("gc")
    run("cat", loose, ok=False)
    assert run("cat", f"{root}/big.bin") == big
    assert b"all good" in run("verify")
    assert b"all good" in run("verify", "--reindex")

    # Two folders compared.
    open(f"{tree}/sub/a.txt", "w").write("changed")
    open(f"{tree}/sub/new", "w").write("new")
    os.remove(f"{tree}/sub/deep/b.txt")
    other = run("add", "-r", "-q", tree).decode().strip()
    assert sorted(run("diff", root, other).decode().split("\n")) == ["", "+ /sub/new", "- /sub/deep/b.txt", "~ /sub/a.txt"]

    # CAR there and back, damaged, cut off.
    car = run("car", "export", root)
    assert run("car", "import", "-", repo="second", data=car).decode().strip() == root
    assert run("cat", f"{root}/big.bin", repo="second") == big
    broken = bytearray(car)
    broken[len(car) // 2] ^= 1
    assert "does not match" in run("car", "import", "-", repo="third", data=bytes(broken), ok=False)
    run("car", "import", "-", repo="third", data=car[:-5], ok=False)
    for junk in [b"", b"\x00", b"\xff" * 40, rng.randbytes(500), car[:20]]:
        run("car", "import", "-", repo="third", data=junk, ok=False)

    # Without a copy, and what happens when the original changes.
    f = f"{TMP}/original"
    open(f, "wb").write(big)
    c = run("add", "-q", "--nocopy", f, repo="refs").decode().strip()
    assert run("cat", c, repo="refs") == big
    assert sum(os.path.getsize(os.path.join(d, x)) for d, _, fs in os.walk(f"{TMP}/refs") for x in fs) < 10_000
    with open(f, "r+b") as h:
        h.seek(3 << 20)
        h.write(b"tampered")
    assert "has changed" in run("cat", c, repo="refs", ok=False)
    assert b"1 bad" in run("verify", repo="refs", ok=None)
    # Added again after a change, the new content counts.
    c2 = run("add", "-q", "--nocopy", f, repo="refs").decode().strip()
    assert c2 != c and run("cat", c2, repo="refs") == open(f, "rb").read()

    # Killed in the middle of an import: nothing half-done remains, and the next one works.
    p = subprocess.Popen([BIN, "add", "-q", "-"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=dict(os.environ, BLOODIPFS_PATH=f"{TMP}/repo"))
    p.stdin.write(rng.randbytes(80 << 20))
    p.kill()
    p.wait()
    assert b"all good" in run("verify")
    after = run("add", "-q", "-", data=b"after the crash").decode().strip()
    assert run("cat", after) == b"after the crash"
    assert b"all good" in run("verify")

    # Several at once.
    ps = [subprocess.Popen([BIN, "add", "-q", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=dict(os.environ, BLOODIPFS_PATH=f"{TMP}/repo")) for _ in range(8)]
    outs = [p.communicate(b"writer %d" % i)[0].decode().strip() for i, p in enumerate(ps)]
    for i, c in enumerate(outs):
        assert run("cat", c) == b"writer %d" % i
    pins = run("pin", "ls").decode()
    assert all(c in pins for c in outs)
    print("command line: ok")
    return root, files


def gateway(root, files):
    node, at = serve()
    big = files["big.bin"]
    for name, data in files.items():
        s, h, b = get(at, f"/ipfs/{root}/" + "/".join(quote(p, safe="") for p in name.split("/")))
        assert (s, b) == (200, data), (name, s)
        assert int(h["content-length"]) == len(data) and "immutable" in h["cache-control"]
    s, h, _ = get(at, f"/ipfs/{root}/sub/a.txt")
    assert h["content-type"].startswith("text/plain") and h["x-content-type-options"] == "nosniff"
    assert get(at, f"/ipfs/{root}/sub/a.txt", If_None_Match=h["etag"])[0] == 304
    assert h["x-ipfs-roots"].count(",") == 2

    # Ranges, over chunk borders too.
    M = 1 << 20
    for a, z in [(0, 0), (5, 9), (M - 1, M), (M - 3, 3 * M + 3), (len(big) - 1, len(big) - 1), (0, len(big) - 1)]:
        s, h, b = get(at, f"/ipfs/{root}/big.bin", Range=f"bytes={a}-{z}")
        assert s == 206 and b == big[a:z + 1] and h["content-range"] == f"bytes {a}-{z}/{len(big)}"
    for _ in range(100):
        a, z = sorted(rng.randrange(len(big)) for _ in range(2))
        assert get(at, f"/ipfs/{root}/big.bin", Range=f"bytes={a}-{z}")[2] == big[a:z + 1]
    assert get(at, f"/ipfs/{root}/big.bin", Range="bytes=-7")[2] == big[-7:]
    assert get(at, f"/ipfs/{root}/big.bin", Range=f"bytes={len(big)}-")[0] == 416
    assert get(at, f"/ipfs/{root}/empty", Range="bytes=0-")[0] == 416
    s, h, b = get(at, f"/ipfs/{root}/big.bin", "HEAD")
    assert (s, b, h["content-length"]) == (200, b"", str(len(big)))

    # Folders.
    assert get(at, f"/ipfs/{root}")[1]["location"] == f"/ipfs/{root}/"
    s, h, b = get(at, f"/ipfs/{root}/sub/")
    page = b.decode()
    assert s == 200 and "&lt;b&gt;&amp;&quot;" in page and "<b>&" not in page and "%3Cb%3E" in page and "default-src 'none'" in h["content-security-policy"]
    site = f"{TMP}/site"
    os.makedirs(site)
    open(f"{site}/index.html", "w").write("<h1>hi")
    c = run("add", "-r", "-q", site).decode().strip()
    time.sleep(0.4)
    s, h, b = get(at, f"/ipfs/{c}/")
    assert b == b"<h1>hi" and h["content-type"].startswith("text/html")

    # The verifiable formats.
    s, h, b = get(at, f"/ipfs/{root}?format=raw")
    assert h["content-type"] == "application/vnd.ipld.raw" and "attachment" in h["content-disposition"] and b == run("block", root)
    assert get(at, f"/ipfs/{root}", Accept="application/vnd.ipld.raw")[2] == b
    assert get(at, "/ipfs/bafkqaaa?format=raw")[:1] == (200,) and get(at, "/ipfs/bafkqaaa?format=raw")[2] == b""
    assert get(at, "/ipfs/bafkqaaa?format=raw", "HEAD")[0] == 200
    s, h, car = get(at, f"/ipfs/{root}?format=car")
    assert car == run("car", "export", root) and "version=1" in h["content-type"]
    whole = car_blocks(car)
    assert len(whole) == len(set(whole))
    path = car_blocks(get(at, f"/ipfs/{root}/sub/a.txt?format=car")[2])
    assert len(path) == 3 and path[0] == whole[0]
    assert len(car_blocks(get(at, f"/ipfs/{root}/big.bin?format=car&dag-scope=block")[2])) == 2
    assert len(car_blocks(get(at, f"/ipfs/{root}/big.bin?format=car&dag-scope=entity")[2])) == 8
    assert len(car_blocks(get(at, f"/ipfs/{root}?format=car&dag-scope=entity")[2])) == 1
    assert len(car_blocks(get(at, f"/ipfs/{root}/big.bin?format=car&dag-scope=entity&entity-bytes=0:9")[2])) == 3
    assert len(car_blocks(get(at, f"/ipfs/{root}/big.bin?format=car&dag-scope=entity&entity-bytes=-1:*")[2])) == 3
    twice = f"{TMP}/twice"
    os.makedirs(twice)
    for n in "ab": open(f"{twice}/{n}", "w").write("same")
    t = run("add", "-r", "-q", twice).decode().strip()
    time.sleep(0.4)
    assert len(car_blocks(get(at, f"/ipfs/{t}?format=car&car-dups=n")[2])) == 2
    s, h, b = get(at, f"/ipfs/{t}", Accept="application/vnd.ipld.car; dups=y")
    assert len(car_blocks(b)) == 3 and "dups=y" in h["content-type"]
    assert get(at, "/ipfs/bafkqaaa?format=car")[0] == 200
    old = raw(at, f"GET /ipfs/{root}?format=car HTTP/1.0\r\n\r\n".encode())
    assert old.split(b"\r\n\r\n", 1)[1] == car and b"chunked" not in old[:1500]
    print("gateway: ok")

    missing = "b" + base64.b32encode(b"\x01\x55\x12\x20" + bytes(32)).decode().lower().strip("=")
    assert get(at, f"/ipfs/{missing}")[0] == 404
    assert get(at, f"/ipfs/{missing}?format=raw", Cache_Control="only-if-cached")[0] == 412
    for path, status in [("/ipfs/", 400), ("/ipfs/nonsense", 400), (f"/ipfs/{root}/nope", 404), (f"/ipfs/{root}/../../etc/passwd", 404), ("/x", 404), (f"/ipfs/{root}?format=tar", 406),
                         ("/ipns/example.com", 404), (f"/ipfs/{root}/%zz", 400), (f"/ipfs/{root}?format=car&dag-scope=x", 400), (f"/ipfs/{root}/a?format=raw", 404)]:
        assert get(at, path)[0] == status, (path, get(at, path)[0])
    assert get(at, "/", "POST")[0] == 405 and get(at, "/", "OPTIONS")[0] == 204
    assert b"\r\nX-Evil" not in raw(at, f"GET /ipfs/{root}/%0d%0aX-Evil:1/?filename=a%0d%0aX-Evil:1 HTTP/1.0\r\n\r\n".encode()).split(b"\r\n\r\n")[0]
    s, h, b = get(at, f"/ipfs/{root}/sub/a.txt?filename=a%0d%0aX-Evil:1%22.txt")
    assert "x-evil" not in h and s == 200

    # Two requests in one packet, one request byte by byte, and noise.
    two = raw(at, f"GET /health HTTP/1.1\r\n\r\nGET /ipfs/{root}/sub/a.txt HTTP/1.1\r\nConnection: close\r\n\r\n".encode())
    assert two.count(b"HTTP/1.1 200") == 2 and two.endswith(b"hello\n")
    with socket.create_connection(("127.0.0.1", at)) as s:
        for ch in b"GET /health HTTP/1.1\r\nConnection: close\r\n\r\n":
            s.sendall(bytes([ch]))
            time.sleep(0.001)
        assert s.recv(4096).endswith(b"ok\n")
    for _ in range(300):
        raw(at, rng.randbytes(rng.randrange(1, 400)) + b"\r\n\r\n", 0.3)
    assert b"431" in raw(at, b"GET /" + b"a" * 16379)[:20]
    good = f"GET /ipfs/{root}/big.bin?format=car&filename=x HTTP/1.1\r\nRange: bytes=1-5\r\nAccept: a/b;q=1, c\r\nConnection: close\r\n\r\n".encode()
    for _ in range(400):
        b = bytearray(good)
        for _ in range(rng.randrange(1, 4)):
            b[rng.randrange(len(b))] = rng.randrange(256)
        with socket.create_connection(("127.0.0.1", at)) as s:
            s.sendall(b)
            if rng.random() < 0.5:
                s.settimeout(0.02)
                try:
                    head = s.recv(2000)
                    assert b" 500 " not in head[:20], (bytes(b), head)
                except OSError:
                    pass
    # Clients that leave in the middle.
    for _ in range(50):
        with socket.create_connection(("127.0.0.1", at)) as s:
            s.sendall(f"GET /ipfs/{root}/big.bin HTTP/1.1\r\n\r\n".encode())
            s.recv(1000)
    assert get(at, "/health")[2] == b"ok\n"

    # A clean-up while somebody downloads slowly.
    data = rng.randbytes(40 << 20)
    c = run("add", "-q", "--no-pin", "-", data=data).decode().strip()
    time.sleep(0.4)
    with socket.create_connection(("127.0.0.1", at)) as s:
        s.sendall(f"GET /ipfs/{c} HTTP/1.1\r\nConnection: close\r\n\r\n".encode())
        got = s.recv(1000)
        run("gc")
        time.sleep(1.2)
        while chunk := s.recv(1 << 20):
            got += chunk
    head, body = got.split(b"\r\n\r\n", 1)
    assert data.startswith(body), "wrong bytes after a clean-up"
    assert get(at, f"/ipfs/{c}")[0] == 404
    assert get(at, f"/ipfs/{root}/big.bin")[2] == big

    m = get(at, "/metrics")[2].decode()
    assert "bloodipfs_responses_total{outcome=\"server_error\"} 0" in m, m
    try:
        from prometheus_client.parser import text_string_to_metric_families
        assert len(list(text_string_to_metric_families(m))) >= 15
    except ImportError:
        pass
    node.send_signal(signal.SIGTERM)
    assert node.wait(5) == 0

    node, at = serve(BIPFS_TRUSTLESS="1")
    assert get(at, f"/ipfs/{root}/big.bin")[0] == 406 and get(at, f"/ipfs/{root}?format=car")[2] == car
    node.terminate()
    print("hostile input: ok")


# A record by Kubo that was valid for fifteen seconds in December 2026.
EXPIRED_NAME = "k51qzi5uqu5dhmkl9sjb2mkoiupbjrij6f1v2dfvkfyivwvq33bijppwh69pfx"
EXPIRED = bytes.fromhex("0a0e2f697066732f6261666b71616161124086d5d1894d4e7cf7990687687cce6e83df666a4b6450e6d10e41113ee0ac20b914477c4c45d81f7746dd1149c0a9381d4d793485b37b6e95a9644a0ee8e8290d1800221e323032362d31322d33305432323a32313a33302e3030303033303132385a28013080f092cbdd084240f3aef6356299fdcb2624e35ea48752d8db53d92a83a21bee24ff2f8358a46ca7066730f334a0f4540dea47b51830674646a4c2fddb5e6d39233cfbe9e170300e4a64a56354544c1b00000045d964b8006556616c75654e2f697066732f6261666b716161616853657175656e6365016856616c6964697479581e323032362d31322d33305432323a32313a33302e3030303033303132385a6c56616c69646974795479706500")


def names():
    """A site moves on: a name service of our own points first to one version, then to the next."""
    links, records, down = {}, {EXPIRED_NAME: EXPIRED}, []

    class Dns(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/routing/v1/ipns/"):
                return self.reply(records.get(self.path.split("/")[-1], b"delegate error: routing: not found\n"))
            name = parse_qs(urlsplit(self.path).query)["name"][0]
            body = json.dumps({"Answer": [{"type": 16, "data": f'"dnslink={links[name]}"'}] if name in links else []}).encode()
            self.reply(body)

        def do_PUT(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            assert self.headers["Content-Type"] == "application/vnd.ipfs.ipns-record"
            if not down:
                records[self.path.split("/")[-1]] = body
            self.reply(b"", 503 if down else 200)

        def reply(self, body, status=200):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    dns = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Dns)
    threading.Thread(target=dns.serve_forever, daemon=True).start()
    versions = []
    for n in (1, 2):
        os.makedirs(f"{TMP}/v{n}/sub")
        open(f"{TMP}/v{n}/index.html", "w").write(f"<h1>version {n}")
        open(f"{TMP}/v{n}/sub/index.html", "w").write("below")
        versions.append(run("add", "-r", "-q", f"{TMP}/v{n}", repo="author").decode().strip())
    author, source = serve("author")
    os.environ.update(BIPFS_DNS=f"http://127.0.0.1:{dns.server_port}/q", BIPFS_ROUTERS="", BIPFS_GATEWAYS=f"http://127.0.0.1:{source}")
    links.update({"_dnslink.site.test": f"/ipfs/{versions[0]}", "_dnslink.www.site.test": "/ipns/site.test", "_dnslink.a.test": "/ipns/b.test", "_dnslink.b.test": "/ipns/a.test", "_dnslink.deep.test": f"/ipfs/{versions[0]}/sub"})
    try:
        assert run("resolve", "/ipns/Site.test", "www.site.test/x").decode() == f"/ipfs/{versions[0]}\n/ipfs/{versions[0]}/x\n"
        assert "circles" in run("resolve", "a.test", ok=False) and "no DNSLink" in run("resolve", "none.test", ok=False) and "neither" in run("resolve", "nonsense", ok=False)
        assert "whole CID" in run("fetch", "/ipns/deep.test", repo="mirror", ok=False)
        run("fetch", "/ipns/site.test", repo="mirror")
        assert run("pin", "ls", repo="mirror").decode() == f"{versions[0]} /ipns/site.test\n"
        mirror, at = serve("mirror")
        time.sleep(0.6)
        for path, host in [("/ipns/site.test/", "x"), ("/", "site.test"), ("/", "SITE.test:8080"), ("/index.html", "site.test")]:
            s, h, b = get(at, path, Host=host)
            assert (s, b) == (200, b"<h1>version 1") and "immutable" not in h["cache-control"], (path, host, s)
        assert get(at, "/sub", Host="site.test")[1]["location"] == "/sub/" and get(at, "//sub", Host="site.test")[1]["location"] == "/sub/"
        assert get(at, "/ipns/site.test/sub")[1]["location"] == "/ipns/site.test/sub/"
        # The site has its host for itself: no metrics, no foreign content.
        assert get(at, "/metrics", Host="site.test")[0] == 404 and get(at, f"/ipfs/{versions[0]}/", Host="site.test")[0] == 404
        assert get(at, "/../../metrics", Host="site.test")[0] == 404 and get(at, "/ipns/other.test/")[0] == 404
        assert get(at, "/metrics")[0] == 200
        links["_dnslink.site.test"] = f"/ipfs/{versions[1]}"
        run("fetch", "--replace", "/ipns/site.test", repo="mirror")
        time.sleep(1)
        assert get(at, "/", Host="site.test")[2] == b"<h1>version 2"
        assert run("pin", "ls", repo="mirror").decode() == f"{versions[1]} /ipns/site.test\n"
        # The author can do without a name service, and without --replace the old version stays.
        run("pin", "add", "--name", "/ipns/mine.test", versions[0], repo="author")
        run("pin", "add", "--name", "/ipns/mine.test", versions[1], repo="author")
        assert run("pin", "ls", repo="author").decode().split("\n")[:2] == [f"{versions[0]}", f"{versions[1]} /ipns/mine.test"]
        time.sleep(1)
        assert get(source, "/", Host="mine.test")[2] == b"<h1>version 2"
        # Names of our own.
        os.environ["BIPFS_ROUTERS"] = f"http://127.0.0.1:{dns.server_port}"
        assert "expired" in run("resolve", EXPIRED_NAME, ok=False)
        me = run("key", "new", "blog", repo="author").decode().strip()
        assert "not know" in run("resolve", me, ok=False) and "already" in run("key", "new", "blog", repo="author", ok=False)
        run("key", "new", "../x", repo="author", ok=False)
        assert run("publish", "--key", "blog", versions[0], repo="author").decode() == f"published /ipns/{me} -> /ipfs/{versions[0]}\n"
        assert run("resolve", me).decode() == f"/ipfs/{versions[0]}\n"
        old = records[me]
        run("publish", "--key", "blog", versions[1], repo="author")
        assert run("resolve", me).decode() == f"/ipfs/{versions[1]}\n" and records[me] != old
        assert f"{me} blog /ipfs/{versions[1]}\n" in run("key", "ls", repo="author").decode()
        time.sleep(1)
        assert get(source, f"/ipns/{me}/")[2] == b"<h1>version 2"
        # Somebody swaps the record for one with another key's signature.
        records[me] = EXPIRED
        assert "signature" in run("resolve", me, ok=False)
        # A running node renews what is getting old, and tries again if that fails.
        state = f"{TMP}/author/ipns/blog"
        lines = open(state).read().split("\n")
        open(state, "w").write("\n".join([lines[0], lines[1], str(int(lines[2]) - 13 * 3600), ""]))
        records.clear()
        fresh, _ = serve("author", BIPFS_ROUTERS=os.environ["BIPFS_ROUTERS"])
        for _ in range(50):
            if me in records:
                break
            time.sleep(0.1)
        assert run("resolve", me).decode() == f"/ipfs/{versions[1]}\n"
        fresh.terminate()
        assert fresh.wait(5) == 0
        down.append(1)
        assert "503" in run("publish", "--key", "blog", versions[0], repo="author", ok=False)
        run("publish", "--stop", "--key", "blog", repo="author")
    finally:
        for k in ("BIPFS_DNS", "BIPFS_ROUTERS", "BIPFS_GATEWAYS"):
            del os.environ[k]
        dns.shutdown()
    print("names: ok")


def api():
    at = port()
    node, gw = serve(BIPFS_API=f"127.0.0.1:{at}")

    def call(path, body=b"", method="POST", **headers):
        s, _, b = post(at, "/api/v0/" + path, body, method, **headers)
        return s, b

    def post(at, path, body, method, **headers):
        c = http.client.HTTPConnection("127.0.0.1", at, timeout=20)
        c.request(method, path, body=body, headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        out = r.status, dict(r.getheaders()), r.read()
        c.close()
        return out

    def parts(*files):
        out = b""
        for name, kind, data in files:
            out += f'--XX\r\nContent-Disposition: form-data; name="file"; filename="{quote(name, safe="")}"\r\nContent-Type: {kind}\r\n\r\n'.encode() + data + b"\r\n"
        return out + b"--XX--\r\n"

    form = "multipart/form-data; boundary=XX"
    data = rng.randbytes((3 << 20) + 5) + b"\r\n--X" + b"\r\n--XY"
    s, b = call("add", parts(("f", "application/octet-stream", data)), Content_Type=form)
    assert s == 200, b
    c = json.loads(b)["Hash"]
    assert call(f"cat?arg={c}")[1] == data and run("cat", c) == data
    s, b = call("add", parts(("d/a", "application/octet-stream", b"1"), ("d/e/b", "application/octet-stream", b"2"), ("d/x", "application/x-directory", b"")), Content_Type=form)
    top = json.loads(b.decode().strip().split("\n")[-1])
    assert top["Name"] == "d" and run("cat", top["Hash"] + "/e/b") == b"2"
    assert call("version", method="GET")[0] == 405
    assert call("version", Origin="http://evil.example")[0] == 403 and call("version", Referer="http://evil.example/")[0] == 403
    assert call("nope")[0] == 404 and call("cat?arg=x")[0] == 400
    for bad in [b"", b"--XX", b"--XX\r\n\r\n", parts(("../x", "a/b", b"1")), parts(("f", "a/b", b"1"))[:-9], rng.randbytes(3000)]:
        assert call("add", bad, Content_Type=form)[0] in (400, 500), bad[:50]
    for _ in range(100):
        raw(at, b"POST /api/v0/add HTTP/1.1\r\nTransfer-Encoding: chunked\r\nContent-Type: multipart/form-data; boundary=XX\r\n\r\n" + rng.choice([b"", b"5\r\n--XX\r"]) + rng.randbytes(200) + b"\r\n", 0.05)
    assert call("version")[0] == 200
    node.send_signal(signal.SIGTERM)
    assert node.wait(5) == 0
    print("API: ok")


def handshakes():
    """Noise instead of Noise: the peer port has to survive everything."""
    at = port()
    node, gw = serve(BIPFS_SWARM=f"127.0.0.1:{at}")
    mss = b"\x13/multistream/1.0.0\n\x07/noise\n"
    assert raw(at, mss, 0.3) == mss
    assert raw(at, b"\x13/multistream/1.0.0\n\x05/tls\n", 0.3).endswith(b"\x03na\n")
    for i in range(300):
        raw(at, rng.choice([b"", mss, mss + b"\x00\x20", mss + b"\x00\x20" + rng.randbytes(32)]) + rng.randbytes(rng.randrange(1, 300)), 0.02)
    # The event loops add up their numbers twice a second.
    time.sleep(1.2)
    m = get(gw, "/metrics")[2].decode()
    assert "bloodipfs_peers_accepted_total 302" in m, m
    node.terminate()
    print("peers: ok")


try:
    gateway(*command_line())
    names()
    api()
    handshakes()
    print("ok")
finally:
    for p in nodes:
        p.kill()
    shutil.rmtree(TMP, ignore_errors=True)
