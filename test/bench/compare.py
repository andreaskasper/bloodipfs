#!/usr/bin/env python3
"""bloodipfs next to other IPFS software: size, memory and speed on this machine.

    python3 test/bench/compare.py build/bloodipfs --kubo /path/to/ipfs [--rainbow /path/to/rainbow]
        [--js FOLDER_WITH_NODE_MODULES] [--load build/get_load] [--gib 1]

Rainbow is a gateway only, so it gets its data from the Kubo node over Bitswap and is measured once
it has everything. Helia and ipfs-car are JavaScript and import only. Each number is the best of three.
"""
import argparse, json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request

a = argparse.ArgumentParser()
a.add_argument("bin"); a.add_argument("--kubo", required=True); a.add_argument("--rainbow"); a.add_argument("--js"); a.add_argument("--load"); a.add_argument("--gib", type=float, default=1)
a = a.parse_args()
BIN, KUBO = os.path.abspath(a.bin), os.path.abspath(a.kubo)
TMP = tempfile.mkdtemp(prefix="bipfs-compare-")
procs = []
MEASURE = TMP + "/measure"
subprocess.run(["cc", "-O2", "-o", MEASURE, os.path.join(os.path.dirname(os.path.abspath(__file__)), "measure.c")], check=True)


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


KP, KA, KG, OG, RG, RC, RL = (port() for _ in range(7))
ENV = dict(os.environ, IPFS_PATH=TMP + "/kubo", IPFS_TELEMETRY="off", BLOODIPFS_PATH=TMP + "/ours", BIPFS_DHT="off", BIPFS_API="off", BIPFS_SWARM="off", BIPFS_GATEWAY=f"127.0.0.1:{OG}")


def sh(*c, env=ENV):
    return subprocess.run(c, env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()


def size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs if not os.path.islink(os.path.join(d, f)))


def timed(label, make, reset, want=None):
    best = None
    for _ in range(3):
        reset()
        subprocess.run(["sync"])
        p = subprocess.run([MEASURE, *make()], env=dict(ENV, MEASURE=TMP + "/measured"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        out = p.stdout.decode().split()
        if p.returncode:
            return print(f"  {label:28} failed")
        wall, cpu, peak = map(float, open(TMP + "/measured").read().split())
        if best is None or wall < best[0]:
            best = (wall, cpu, peak / 1024)
    same = "" if want is None else "same CID" if want in out else f"another CID {out[-1:]}"
    print(f"  {label:28} {best[0]:7.3f} s {best[1]:7.2f} s CPU {best[2]:6.0f} MB  {same}", flush=True)


def up(p):
    for _ in range(300):
        try:
            return socket.create_connection(("127.0.0.1", p), 1).close()
        except OSError:
            time.sleep(0.1)
    sys.exit("a node does not start")


def rss(pid):
    return int([l for l in open(f"/proc/{pid}/status") if l.startswith("VmRSS")][0].split()[1]) / 1024


try:
    print("program size")
    for name, path in (("bloodipfs", BIN), ("Kubo", KUBO), ("Rainbow", a.rainbow)):
        if path:
            print(f"  {name:28} {size(path) / 1e6:7.1f} MB")

    big, small = TMP + "/big", TMP + "/small"
    with open(big, "wb") as f:
        for _ in range(int(a.gib * 64)):
            f.write(os.urandom(1 << 24))
    for d in range(100):
        os.makedirs(f"{small}/{d}")
        for i in range(100):
            open(f"{small}/{d}/{i}", "wb").write(os.urandom(4000))

    def fresh_ours():
        shutil.rmtree(TMP + "/ours", ignore_errors=True)

    def fresh_kubo():
        shutil.rmtree(TMP + "/kubo", ignore_errors=True)
        sh(KUBO, "init", "--profile", "unixfs-v1-2025")

    def fresh_js():
        shutil.rmtree(TMP + "/js", ignore_errors=True)

    print("start and stop (`version`)")
    timed("bloodipfs", lambda: [BIN, "version"], lambda: None)
    timed("Kubo", lambda: [KUBO, "version"], lambda: None)
    for what, path, extra in ((f"add one file of {a.gib:g} GiB", big, []), ("add 10,000 files of 4 kB", small, ["-r"])):
        print(what)
        fresh_ours()
        want = sh(BIN, "add", *extra, "-q", "-n", path).split()[-1]
        timed("bloodipfs", lambda: [BIN, "add", *extra, "-q", path], fresh_ours, want)
        timed("Kubo", lambda: [KUBO, "add", *extra, "-Q", path], fresh_kubo, want)
        if a.js:
            timed("Helia", lambda: ["node", a.js + "/helia-add.mjs", TMP + "/js", path], fresh_js, want)
            timed("ipfs-car pack", lambda: ["node", a.js + "/node_modules/ipfs-car/bin.js", "pack", path, *([] if extra else ["--no-wrap"]), "--output", TMP + "/js.car"], fresh_js, want)

    if a.load:
        fresh_ours(); fresh_kubo()
        for k, v in (("Routing.Type", '"none"'), ("Addresses.Swarm", json.dumps([f"/ip4/127.0.0.1/tcp/{KP}"])), ("Addresses.API", f'"/ip4/127.0.0.1/tcp/{KA}"'), ("Addresses.Gateway", f'"/ip4/127.0.0.1/tcp/{KG}"')):
            sh(KUBO, "config", "--json", k, v)
        roots = [sh(BIN, "add", "-r", "-q", small + "/7").strip(), sh(BIN, "add", "-q", big).strip()]
        sh(KUBO, "add", "-r", "-Q", small + "/7"), sh(KUBO, "add", "-Q", big)
        nodes = []

        def start(name, at, *cmd, env=ENV):
            p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            procs.append(p); up(at); nodes.append((name, at, p))

        start("bloodipfs", OG, BIN, "serve")
        start("Kubo", KG, KUBO, "daemon")
        if a.rainbow:
            me = json.loads(sh(KUBO, "id", "--enc=json"))["ID"]
            os.makedirs(TMP + "/rainbow")
            start("Rainbow", RG, os.path.abspath(a.rainbow), "--datadir", TMP + "/rainbow", "--gateway-listen-address", f"127.0.0.1:{RG}", "--ctl-listen-address", f"127.0.0.1:{RC}", "--libp2p-listen-addrs", f"/ip4/127.0.0.1/tcp/{RL}",
                  "--dht-routing", "off", "--http-routers", "", "--bootstrap", "", "--dnslink-resolvers", ". : https://cloudflare-dns.com/dns-query", "--autoconf=false", "--denylists", "", "--gc-interval", "0", "--peering", f"/ip4/127.0.0.1/tcp/{KP}/p2p/{me}", env=dict(ENV, GOLOG_LOG_LEVEL="error"))
        time.sleep(5)
        print("memory of an idle node")
        for name, _, p in nodes:
            print(f"  {name:28} {rss(p.pid):7.1f} MB")
        lists = (("4 kB raw blocks, 64 connections", "64", [f"/ipfs/{l.split()[0]}?format=raw" for l in sh(BIN, "ls", roots[0]).splitlines()]),
                 ("4 kB files by path, 64 connections", "64", [f"/ipfs/{roots[0]}/{i}" for i in range(100)]),
                 ("the big file, 4 connections", "4", [f"/ipfs/{roots[1]}"]))
        for what, conns, paths in lists:
            print("gateway: " + what)
            open(TMP + "/paths", "w").write("\n".join(paths))
            for name, at, p in nodes:
                # Once through everything, so that Rainbow has it all.
                for x in paths:
                    with urllib.request.urlopen(f"http://127.0.0.1:{at}{x}", timeout=120) as r:
                        while r.read(1 << 20):
                            pass
                out = max((sh(os.path.abspath(a.load), str(at), conns, "5", TMP + "/paths").strip() for _ in range(3)), key=lambda t: float(t.split()[0]))
                print(f"  {name:28} {out}  {rss(p.pid):5.0f} MB", flush=True)
finally:
    for p in procs:
        p.kill()
    for p in procs:
        p.wait()
    shutil.rmtree(TMP, ignore_errors=True)
