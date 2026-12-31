#!/usr/bin/env python3
"""Compares bloodipfs with Kubo: same CIDs for everything, and CAR files that both sides read.

    python3 test/kubo.py build/bloodipfs /path/to/ipfs [--big]
"""
import os, random, shutil, socket, subprocess, sys, tempfile, time

BIN, KUBO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
BIG = "--big" in sys.argv
TMP = tempfile.mkdtemp(prefix="bipfs-kubo-")
ENV = dict(os.environ, BIPFS_DHT="off", BLOODIPFS_PATH=TMP + "/ours", IPFS_PATH=TMP + "/kubo", IPFS_TELEMETRY="off")
rng = random.Random(1)
checks = 0


def run(*cmd, data=None, ok=True):
    p = subprocess.run(cmd, input=data, env=ENV, capture_output=True)
    if ok and p.returncode != 0:
        sys.exit(f"{' '.join(cmd)[:200]} failed: {p.stderr.decode()[-500:]}")
    return p.stdout


def same(what, a, b):
    global checks
    checks += 1
    if a != b:
        sys.exit(f"MISMATCH {what}\n  bloodipfs {str(a)[:500]}\n  kubo      {str(b)[:500]}")


def cids(path, *flags):
    ours = run(BIN, "add", "-r", "-q", *flags, path).decode().split()[-1]
    kubo = run(KUBO, "add", "-r", "-Q", *flags, path).decode().split()[-1]
    return ours, kubo


def write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        while size > 0:
            n = min(size, 1 << 24)
            f.write(rng.randbytes(n))
            size -= n


try:
    run(KUBO, "init", "--profile", "unixfs-v1-2025")
    MIB = 1 << 20
    sizes = [0, 1, 1000, MIB - 1, MIB, MIB + 1, 2 * MIB, 5 * MIB + 7]
    if BIG:
        sizes += [1024 * MIB, 1024 * MIB + 1, 1025 * MIB + 5]
    for n in sizes:
        write(TMP + "/f", n)
        same(f"file of {n} bytes", *cids(TMP + "/f"))
    os.remove(TMP + "/f")
    print("files: same CIDs")

    d = TMP + "/tree"
    for i in range(300):
        parts = [rng.choice("abcdefg") * rng.randint(1, 3) for _ in range(rng.randint(0, 4))]
        write("/".join([d, *parts, f"file {i} ü.bin"]), rng.choice([0, 5, 3000, MIB, 3 * MIB // 2]))
    os.makedirs(d + "/empty")
    write(d + "/.hidden/x", 5)
    os.symlink("../nowhere", d + "/link")
    ours, kubo = cids(d)
    same("folder", ours, kubo)
    same("folder with hidden files", *cids(d, "-H"))
    same("wrapped", *cids(d, "-w"))
    print("folders: same CIDs")

    # Around the size where a folder becomes a HAMT, and well beyond it.
    for count, name in [(4200, 8), (4300, 8), (12000, 8), (30000, 20)]:
        h = f"{TMP}/h{count}"
        os.makedirs(h)
        for i in range(count):
            open(f"{h}/{i:0{name}d}", "w").write(str(i % 7))
        same(f"{count} entries", *cids(h))
        shutil.rmtree(h)
    # Byte by byte across the limit of 262144: 4 + 5241 * 50 bytes, and a last entry of 44 + its name.
    h = TMP + "/edge"
    os.makedirs(h)
    for i in range(5241):
        open(f"{h}/{i:06d}", "w").write("x")
    sharded = []
    for length in range(43, 50):
        last = f"{h}/{'y' * length}"
        open(last, "w").write("x")
        ours, kubo = cids(h)
        same(f"edge {length}", ours, kubo)
        sharded.append(len(run(BIN, "block", ours)) < 100_000)
        os.remove(last)
    same("edge is where it should be", sharded, [False] * 4 + [True] * 3)
    print("sharded folders: same CIDs")

    out = TMP + "/a.car"
    root = cids(d)[0]
    run(BIN, "car", "export", root, "-o", out)
    same("CAR read by Kubo", run(KUBO, "dag", "import", "--pin-roots=false", out).decode().count("Error"), 0)
    same("CAR bytes", open(out, "rb").read() == run(KUBO, "dag", "export", root), True)
    shutil.rmtree(TMP + "/ours")
    k = run(KUBO, "dag", "export", root)
    same("CAR read by us", run(BIN, "car", "import", "-", data=k).decode().strip(), root)
    run(BIN, "get", root, "-o", TMP + "/back")
    same("restored folder", subprocess.run(["diff", "-r", "--no-dereference", "-x", ".hidden", d, TMP + "/back"]).returncode, 0)
    v0 = run(KUBO, "add", "-r", "-Q", "--cid-version=0", "--chunker=size-262144", d).decode().strip()
    k = run(KUBO, "dag", "export", v0)
    run(BIN, "car", "import", "-", data=k)
    run(BIN, "get", v0, "-o", TMP + "/back0")
    same("restored version 0", subprocess.run(["diff", "-r", "--no-dereference", "-x", ".hidden", d, TMP + "/back0"]).returncode, 0)
    print("CAR files: both ways")
    # Kubo's command line as a client of our API.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        at = sock.getsockname()[1]
    env = dict(ENV, BIPFS_API=f"127.0.0.1:{at}", BIPFS_GATEWAY="off", BIPFS_SWARM="off")
    node = subprocess.Popen([BIN, "serve"], env=env, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", at), 1).close()
                break
            except OSError:
                time.sleep(0.05)
        api = [KUBO, f"--api=/ip4/127.0.0.1/tcp/{at}"]
        shutil.rmtree(d + "/.hidden")
        for flags in [[], ["-w"]]:
            same("ipfs add over the API", run(*api, "add", "-r", "-Q", *flags, d).decode().strip(), run(KUBO, "add", "-r", "-Q", *flags, d).decode().strip())
        write(TMP + "/g", 7 * MIB + 11)
        c = run(*api, "add", "-Q", TMP + "/g").decode().strip()
        same("one file over the API", c, run(KUBO, "add", "-Q", TMP + "/g").decode().strip())
        same("ipfs cat over the API", run(*api, "cat", c) == open(TMP + "/g", "rb").read(), True)
        same("part of a file", run(*api, "cat", "--offset", "5", "--length", "2000000", c) == open(TMP + "/g", "rb").read()[5:2000005], True)
        same("ipfs ls over the API", run(*api, "ls", root), run(KUBO, "ls", root))
        same("ipfs block get", run(*api, "block", "get", root), run(KUBO, "block", "get", root))
        same("ipfs dag export", run(*api, "dag", "export", root), run(KUBO, "dag", "export", root))
        same("ipfs pin ls", c in run(*api, "pin", "ls").decode(), True)
        run(*api, "pin", "rm", c)
        same("ipfs pin rm", c in run(*api, "pin", "ls").decode(), False)
        run(*api, "pin", "add", c)
        print("API: Kubo's commands work")
    finally:
        node.kill()
    # A name of ours, checked by Kubo.
    import http.server, threading
    record = []

    class Router(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404)
            self.end_headers()

        def do_PUT(self):
            record.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    router = http.server.HTTPServer(("127.0.0.1", 0), Router)
    threading.Thread(target=router.serve_forever, daemon=True).start()
    ENV["BIPFS_ROUTERS"] = f"http://127.0.0.1:{router.server_port}"
    cid = run(BIN, "add", "-q", "-", data=b"a name").decode().strip()
    name = run(BIN, "publish", cid).decode().split()[1][6:]
    seen = run(KUBO, "name", "inspect", "--dump=false", "--verify=" + name, data=record[0]).decode()
    assert "Valid: true" in seen and cid in seen, seen
    checks += 1
    print("IPNS: Kubo accepts our record")
    print(f"ok, {checks} comparisons")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
