#!/usr/bin/env python3
"""A drive that gets what is missing: another node has everything, this one nothing.

    python3 test/mount_fetch.py build/bloodipfs
"""
import concurrent.futures, errno, http.server, json, os, random, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.parse

BIN = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="bipfs-lazy-")
MNT = TMP + "/mnt"
rng = random.Random(9)
procs = []


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


GW, DNS = port(), port()
OFF = dict(BIPFS_DHT="off", BIPFS_ROUTERS="", BIPFS_API="off", BIPFS_SWARM="off")
FAR = dict(os.environ, **OFF, BLOODIPFS_PATH=TMP + "/far", BIPFS_GATEWAY=f"127.0.0.1:{GW}")
NEAR = dict(os.environ, **OFF, BLOODIPFS_PATH=TMP + "/near", BIPFS_GATEWAYS=f"http://127.0.0.1:{GW}", BIPFS_DNS=f"http://127.0.0.1:{DNS}/dns-query")
links = {}


class Dns(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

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


def mount(*args):
    p = subprocess.Popen([BIN, "mount", "--fetch", MNT, *args], env=NEAR, stderr=subprocess.PIPE, text=True)
    procs.append(p)
    line = p.stderr.readline()
    assert "mounted" in line, line
    return p


def unmount(p):
    p.send_signal(signal.SIGTERM)
    assert p.wait(10) == 0, p.stderr.read()
    assert not os.path.ismount(MNT)


def fails(code, f):
    try:
        f()
    except OSError as e:
        assert e.errno == code, e
        return
    raise AssertionError("no failure")


def blocks():
    return int([l for l in run(NEAR, "stat").splitlines() if l.startswith("blocks")][0].split()[1])


def timed(what, f):
    start = time.time()
    r = f()
    print(f"  {what}: {time.time() - start:.2f} s", flush=True)
    return r


try:
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", DNS), Dns).serve_forever, daemon=True).start()
    os.makedirs(MNT)
    tree = TMP + "/tree"
    os.makedirs(tree + "/many"), os.makedirs(tree + "/deep/er")
    for i in range(3000):
        open(f"{tree}/many/a rather long name, so that the folder gets several parts {i}", "w").write(str(i))
    big = rng.randbytes(200 << 20)
    open(tree + "/big", "wb").write(big)
    small = [rng.randbytes(3_000_000) for _ in range(40)]
    for i, b in enumerate(small):
        open(f"{tree}/deep/er/{i}", "wb").write(b)
    open(tree + "/note", "w").write("hello")
    root = run(FAR, "add", "-r", "-q", tree)
    links["site.example.org"] = root
    procs.append(subprocess.Popen([BIN, "serve"], env=FAR, stderr=subprocess.DEVNULL))
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", GW), 1).close()
            break
        except OSError:
            time.sleep(0.05)

    run(NEAR, "init")
    assert "not here" in run(NEAR, "mount", MNT, root, ok=False)
    p = mount(root)
    assert blocks() == 0
    assert timed("the first look", lambda: sorted(os.listdir(MNT))) == ["big", "deep", "many", "note"]
    # Sizes are known without the files, once the folder has said what it says.
    time.sleep(0.5)
    before = blocks()
    assert os.path.getsize(MNT + "/note") == 5 and blocks() == before
    assert open(MNT + "/note").read() == "hello"
    assert timed("listing 3,000 files in a large folder", lambda: len(os.listdir(MNT + "/many"))) == 3000
    before = blocks()
    with open(MNT + "/big", "rb") as f:
        f.seek(150_000_000)
        assert timed("a jump into a large file", lambda: f.read(100_000)) == big[150_000_000:150_100_000]
    time.sleep(0.5)
    assert blocks() - before < 5, f"{blocks() - before} blocks: a jump should not fetch everything"
    assert timed("reading 200 MiB", lambda: open(MNT + "/big", "rb").read()) == big
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        got = timed("40 files at the same time", lambda: list(pool.map(lambda i: open(f"{MNT}/deep/er/{i}", "rb").read(), range(40))))
    assert got == small
    fails(errno.ENOENT, lambda: open(MNT + "/nothing"))
    unmount(p)

    print("names and CIDs that nobody mentioned before")
    shutil.rmtree(TMP + "/near")
    p = mount()
    assert os.listdir(MNT) == []
    assert open(f"{MNT}/{root}/note").read() == "hello"
    assert timed("a file on a site, by its name", lambda: open(MNT + "/site.example.org/deep/er/7", "rb").read()) == small[7]
    fails(errno.ENOENT, lambda: os.listdir(MNT + "/nobody.example.org"))
    fails(errno.ENOENT, lambda: os.listdir(MNT + "/plain"))
    # What does not exist takes a while, but the rest goes on.
    nobody = run(FAR, "add", "-n", "-q", "/etc/hostname")
    slow = subprocess.Popen(["cat", f"{MNT}/{nobody}"], stderr=subprocess.PIPE)
    time.sleep(0.2)
    assert open(MNT + "/site.example.org/deep/er/8", "rb").read() == small[8]
    slow.send_signal(signal.SIGINT)
    assert slow.wait(5) != 0
    unmount(p)

    print("a source that goes away")
    shutil.rmtree(TMP + "/near")
    p = mount("/ipns/site.example.org")
    assert open(MNT + "/note").read() == "hello"
    procs[0].kill(), procs[0].wait()
    timed("a file that is gone", lambda: fails(errno.EIO, lambda: open(MNT + "/deep/er/9", "rb").read()))
    assert open(MNT + "/note").read() == "hello"
    unmount(p)
    # Nothing of it is pinned, so a clean-up takes it away again.
    assert blocks() > 0
    run(NEAR, "gc")
    assert blocks() == 0
    print("ok")
finally:
    subprocess.run(["umount", "-l", MNT], capture_output=True)
    for p in procs:
        p.kill()
    shutil.rmtree(TMP, ignore_errors=True)
