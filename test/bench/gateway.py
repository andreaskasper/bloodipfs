#!/usr/bin/env python3
"""Gateway throughput of bloodipfs and Kubo: small raw blocks, 1 MiB blocks and a big file.

    cc -O2 -o build/get_load test/bench/get_load.c
    python3 test/bench/gateway.py build/bloodipfs /path/to/ipfs build/get_load [SECONDS]
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time

BIN, KUBO, LOAD = map(os.path.abspath, sys.argv[1:4])
SECONDS = sys.argv[4] if len(sys.argv) > 4 else "5"
TMP = tempfile.mkdtemp(prefix="bipfs-gw-")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


G, K, KA, KS = port(), port(), port(), port()
ENV = dict(os.environ, BLOODIPFS_PATH=TMP + "/ours", IPFS_PATH=TMP + "/kubo", IPFS_TELEMETRY="off", BIPFS_GATEWAY=f"127.0.0.1:{G}", BIPFS_API="off", BIPFS_SWARM="off")
procs = []


def run(*c):
    return subprocess.run(c, env=ENV, check=True, stdout=subprocess.PIPE, stderr=None if c[0] == LOAD else subprocess.DEVNULL).stdout.decode()


def cpu(pid):
    f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def rss(pid):
    return int([l for l in open(f"/proc/{pid}/status") if l.startswith("VmRSS")][0].split()[1]) / 1024


try:
    os.makedirs(TMP + "/small")
    for i in range(5000):
        open(f"{TMP}/small/{i}", "wb").write(os.urandom(4096))
    open(TMP + "/big", "wb").write(os.urandom(256 << 20))
    run(KUBO, "init", "--profile", "unixfs-v1-2025")
    run(KUBO, "config", "Routing.Type", "none")
    run(KUBO, "config", "--json", "Addresses.Swarm", json.dumps([f"/ip4/127.0.0.1/tcp/{KS}"]))
    run(KUBO, "config", "Addresses.API", f"/ip4/127.0.0.1/tcp/{KA}")
    run(KUBO, "config", "Addresses.Gateway", f"/ip4/127.0.0.1/tcp/{K}")
    roots = [run(BIN, "add", "-r", "-q", TMP + "/small").strip(), run(BIN, "add", "-q", TMP + "/big").strip()]
    assert roots == [run(KUBO, "add", "-r", "-Q", TMP + "/small").strip(), run(KUBO, "add", "-Q", TMP + "/big").strip()]
    lists = {}
    lists["4 KiB raw blocks"] = [f"/ipfs/{l.split()[0]}?format=raw" for l in run(BIN, "ls", roots[0]).splitlines()]
    lists["1 MiB raw blocks"] = [f"/ipfs/{c['Cid']['/'] if isinstance(c, dict) else c}?format=raw" for c in run(KUBO, "refs", roots[1]).split()]
    lists["4 KiB files by path"] = [f"/ipfs/{roots[0]}/{i}" for i in range(5000)]
    lists["256 MiB file"] = [f"/ipfs/{roots[1]}"]
    procs += [subprocess.Popen([BIN, "serve"], env=ENV, stderr=subprocess.DEVNULL), subprocess.Popen([KUBO, "daemon"], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    for p in (G, K):
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", p), 1).close()
                break
            except OSError:
                time.sleep(0.1)
    time.sleep(2)
    print(f"idle: bloodipfs {rss(procs[0].pid):.0f} MB, Kubo {rss(procs[1].pid):.0f} MB")
    for name, paths in lists.items():
        open(TMP + "/paths", "w").write("\n".join(paths))
        conns = "4" if "MiB" in name else "64"
        for who, p, proc in (("bloodipfs", G, procs[0]), ("Kubo", K, procs[1])):
            before = cpu(proc.pid)
            out = run(LOAD, str(p), conns, SECONDS, TMP + "/paths").strip()
            print(f"{name:20} {who:10} {out}  {(cpu(proc.pid) - before) / float(SECONDS):.2f} cores  {rss(proc.pid):.0f} MB")
finally:
    for p in procs:
        p.kill()
    shutil.rmtree(TMP, ignore_errors=True)
