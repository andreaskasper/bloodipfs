#!/usr/bin/env python3
"""From node to node over Bitswap, bloodipfs and Kubo in every combination, on this machine.

    python3 test/bench/swap.py build/bloodipfs /path/to/ipfs [GIB]

The time of the receiver counts, from the command to the last block on disk. Best of three.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time

BIN, KUBO = map(os.path.abspath, sys.argv[1:3])
GIB = float(sys.argv[3]) if len(sys.argv) > 3 else 1
TMP = tempfile.mkdtemp(prefix="bipfs-swap-")
procs = []


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def up(p):
    for _ in range(300):
        try:
            return socket.create_connection(("127.0.0.1", p), 1).close()
        except OSError:
            time.sleep(0.1)
    sys.exit("a node does not start")


def sh(env, *cmd):
    return subprocess.run(cmd, env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=600).stdout.decode()


def start(env, *cmd):
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(p)
    return p


def kubo(name):
    env, swarm, api = dict(os.environ, IPFS_PATH=f"{TMP}/{name}", IPFS_TELEMETRY="off"), port(), port()
    sh(env, KUBO, "init", "--profile", "unixfs-v1-2025")
    for k, v in (("Routing.Type", "none"), ("Bootstrap", []), ("Discovery.MDNS.Enabled", False), ("AutoConf.Enabled", False), ("Addresses.Swarm", [f"/ip4/127.0.0.1/tcp/{swarm}"]),
                 ("Addresses.API", f"/ip4/127.0.0.1/tcp/{api}"), ("Addresses.Gateway", [])):
        sh(env, KUBO, "config", "--json", k, json.dumps(v))
    return env, swarm, api


def ours(name):
    swarm = port()
    return dict(os.environ, BLOODIPFS_PATH=f"{TMP}/{name}", BIPFS_DHT="off", BIPFS_ROUTERS="", BIPFS_GATEWAYS="", BIPFS_API="off", BIPFS_GATEWAY="off", BIPFS_SWARM=f"127.0.0.1:{swarm}"), swarm


def receive(who, address, cid):
    try:
        if who == "bloodipfs":
            env, _ = ours("receiver")
            begin = time.time()
            sh(env, BIN, "fetch", "--peer", address, cid)
            return time.time() - begin
        env, _, api = kubo("receiver")
        daemon = start(env, KUBO, "daemon")
        up(api)
        time.sleep(1)
        sh(env, KUBO, "swarm", "connect", address)
        begin = time.time()
        sh(env, KUBO, "pin", "add", cid)
        took = time.time() - begin
        daemon.kill()
        daemon.wait()
        return took
    finally:
        shutil.rmtree(f"{TMP}/receiver", ignore_errors=True)
        os.sync()


def cpu(p):
    f = open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


try:
    with open(TMP + "/big", "wb") as f:
        for _ in range(int(GIB * 64)):
            f.write(os.urandom(1 << 24))
    os.mkdir(TMP + "/small")
    for i in range(5000):
        open(f"{TMP}/small/{i}", "wb").write(os.urandom(4000))
    kenv, kport, _ = kubo("kubo")
    oenv, oport = ours("ours")
    cids = {}
    for what, path in ((f"{GIB:g} GiB", [TMP + "/big"]), ("5,000 files", ["-r", TMP + "/small"])):
        cids[what] = sh(oenv, BIN, "add", "-q", *path).split()[-1]
        assert cids[what] in sh(kenv, KUBO, "add", "-Q", *path)
    k, o = start(kenv, KUBO, "daemon"), start(oenv, BIN, "serve")
    up(kport), up(oport)
    kid = json.loads(sh(kenv, KUBO, "id", "--enc=json"))["ID"]
    senders = (("Kubo", k, f"/ip4/127.0.0.1/tcp/{kport}/p2p/{kid}"), ("bloodipfs", o, f"/ip4/127.0.0.1/tcp/{oport}/p2p/" + sh(oenv, BIN, "id").split()[0]))
    for what, cid in cids.items():
        for name, p, address in senders:
            for who in ("Kubo", "bloodipfs"):
                before = cpu(p)
                took = min(receive(who, address, cid) for _ in range(3))
                peak = [l for l in open(f"/proc/{p.pid}/status") if l.startswith("VmHWM")][0].split()[1]
                print(f"{what:12} {name:>9} -> {who:9} {took:6.2f} s, sender {(cpu(p) - before) / 3:5.2f} s CPU, {int(peak) // 1024:4} MB", flush=True)
finally:
    for p in procs:
        p.kill()
    for p in procs:
        p.wait()
    shutil.rmtree(TMP, ignore_errors=True)
