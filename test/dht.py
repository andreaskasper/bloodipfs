#!/usr/bin/env python3
"""A DHT of Kubo nodes on this machine, and a bloodipfs node that searches it and writes into it.

    python3 test/dht.py build/bloodipfs /path/to/ipfs [NODES]
"""
import json, os, random, shutil, socket, subprocess, sys, tempfile, time

BIN, KUBO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
NODES = int(sys.argv[3]) if len(sys.argv) > 3 else 10
TMP = tempfile.mkdtemp(prefix="bipfs-dht-")
procs = []


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(*cmd, env=None, ok=True, timeout=120, data=None):
    p = subprocess.run(cmd, env=env, input=data, capture_output=True, timeout=timeout)
    if ok and p.returncode:
        raise SystemExit(f"{' '.join(cmd)}: {p.stderr.decode()}")
    return p


def wait(port_):
    for _ in range(300):
        try:
            return socket.create_connection(("127.0.0.1", port_), 1).close()
        except OSError:
            time.sleep(0.1)
    raise SystemExit("a node does not start")


class Kubo:
    def __init__(self, i, boot):
        self.env = dict(os.environ, IPFS_PATH=f"{TMP}/kubo{i}", IPFS_TELEMETRY="off")
        self.swarm, api = port(), port()
        run(KUBO, "init", "--profile", "test", env=self.env)
        cfg = f"{TMP}/kubo{i}/config"
        c = json.load(open(cfg))
        c["Addresses"].update(Swarm=[f"/ip4/127.0.0.1/tcp/{self.swarm}"], API=f"/ip4/127.0.0.1/tcp/{api}", Gateway=[])
        if i >= 2:
            # Nobody listens at the first of these.
            c["Addresses"]["Announce"] = ["/ip4/127.0.0.1/tcp/1", f"/ip4/127.0.0.1/tcp/{self.swarm}"]
        c["Routing"] = {"Type": "dhtserver", "LoopbackAddressesOnLanDHT": True}
        c["Bootstrap"], c["Discovery"] = boot, {"MDNS": {"Enabled": False}}
        c.setdefault("AutoConf", {})["Enabled"] = False
        c["DNS"], c["Ipns"] = {"Resolvers": {}}, dict(c.get("Ipns", {}), DelegatedPublishers=[])
        json.dump(c, open(cfg, "w"))
        self.id = c["Identity"]["PeerID"]
        self.addr = f"/ip4/127.0.0.1/tcp/{self.swarm}/p2p/{self.id}"
        self.proc = subprocess.Popen([KUBO, "daemon"], env=self.env, stdout=subprocess.DEVNULL, stderr=open(f"{TMP}/kubo{i}.log", "w"))
        procs.append(self.proc)
        wait(api)

    def __call__(self, *a, **k):
        return run(KUBO, *a, env=self.env, **k)


def node(name, **extra):
    base = dict(os.environ, BLOODIPFS_PATH=f"{TMP}/{name}", BIPFS_DHT="on", BIPFS_DHT_LAN="1", BIPFS_BOOTSTRAP=boot[0], BIPFS_ROUTERS="", BIPFS_GATEWAYS="", BIPFS_API="off", BIPFS_GATEWAY="off")
    return dict(base, **extra)


def ours(env, *a, **k):
    start = time.time()
    p = run(BIN, *a, env=env, **k)
    print(f"  {' '.join(a)[:60]}: {time.time() - start:.2f} s")
    return p


try:
    boot, kubos = [], []
    for i in range(NODES):
        kubos.append(Kubo(i, boot[:2]))
        boot.append(kubos[-1].addr)
    time.sleep(3)
    rng = random.Random(5)
    print("reading what Kubo has")
    data = rng.randbytes(3 << 20)
    cid = kubos[-1]("add", "-Q", "--cid-version=1", data=data).stdout.decode().strip()
    kubos[-1]("routing", "provide", cid)
    me = node("me")
    found = ours(me, "find", "--dht", cid).stdout.decode()
    assert kubos[-1].id in found, found
    ours(me, "fetch", cid)
    assert ours(me, "cat", cid).stdout == data
    assert os.path.exists(f"{TMP}/me/dht/nodes")

    print("without bootstrap nodes, from the acquaintances of last time")
    lost = "/ip4/127.0.0.1/tcp/1/p2p/" + kubos[0].id
    assert kubos[-1].id in ours(dict(me, BIPFS_BOOTSTRAP=lost), "find", "--dht", cid).stdout.decode()

    print("nobody has it")
    nobody = run(BIN, "add", "-n", "-q", "-", env=me, data=b"nobody has this", ok=False)
    missing = nobody.stdout.decode().split()[0] if nobody.returncode == 0 else "bafkreifzjut3te7nhyekklss27nh3k72ysco7y32koao5eei66wof36n5e"
    p = ours(me, "find", "--dht", missing, ok=False)
    assert p.returncode == 1 and b"nobody" in p.stderr, p

    print("a router that is down")
    p = ours(dict(node("auto"), BIPFS_DHT="auto", BIPFS_ROUTERS="http://127.0.0.1:1"), "fetch", cid)
    p = ours(dict(node("off"), BIPFS_DHT="off", BIPFS_ROUTERS="http://127.0.0.1:1"), "fetch", cid, ok=False)
    assert p.returncode != 0

    print("telling the DHT what we have")
    sw = port()
    host = dict(node("host"), BIPFS_SWARM=f"127.0.0.1:{sw}", BIPFS_PUBLIC_SWARM=f"/ip4/127.0.0.1/tcp/{sw}")
    mine = rng.randbytes(2 << 20)
    open(f"{TMP}/mine", "wb").write(mine)
    own = ours(host, "add", "-q", f"{TMP}/mine").stdout.decode().strip()
    server = subprocess.Popen([BIN, "serve"], env=host, stderr=open(f"{TMP}/host.log", "w"))
    procs.append(server)
    wait(sw)
    print(" ", ours(host, "announce", "--dht").stdout.decode().strip())
    ident = run(BIN, "id", env=host).stdout.decode().split()[0]
    assert ident in kubos[3]("routing", "findprovs", own).stdout.decode()
    assert kubos[4]("cat", "/ipfs/" + own, timeout=60).stdout == mine
    assert ident in ours(me, "find", "--dht", own).stdout.decode()

    both = ours(host, "add", "-q", "--announce", f"{TMP}/host.log").stdout.decode().strip()
    assert ident in kubos[3]("routing", "findprovs", both).stdout.decode()
    ours(host, "announce", "--dht", "--remove", both)

    # Every level is with somebody else, and only its own provider is known for it.
    alone = dict(os.environ, IPFS_PATH=f"{TMP}/alone")
    run(KUBO, "init", "--profile", "test", env=alone)
    os.makedirs(f"{TMP}/spread/sub/deep")
    leaf = rng.randbytes(700_000)
    open(f"{TMP}/spread/sub/deep/leaf", "wb").write(leaf)
    open(f"{TMP}/spread/top", "w").write("top")
    spread = run(KUBO, "add", "-Q", "-r", "--cid-version=1", f"{TMP}/spread", env=alone).stdout.decode().strip()
    for i, path in enumerate(["", "/top", "/sub", "/sub/deep", "/sub/deep/leaf"]):
        part = run(KUBO, "resolve", "-r", f"/ipfs/{spread}{path}", env=alone).stdout.decode().strip().removeprefix("/ipfs/")
        for c in [part] + run(KUBO, "refs", part, env=alone).stdout.decode().split() * (path == "/sub/deep/leaf"):
            codec = "raw" if c.startswith("bafkrei") else "dag-pb"
            kubos[i + 2]("block", "put", "--cid-codec", codec, data=run(KUBO, "block", "get", c, env=alone).stdout)
            kubos[i + 2]("routing", "provide", c)
    # Takes connections and never answers.
    deaf = socket.create_server(("127.0.0.1", 0), backlog=50)
    silent = f"http://127.0.0.1:{deaf.getsockname()[1]}"
    lonely = dict(BIPFS_DHT="auto", BIPFS_ROUTERS="http://127.0.0.1:1", BIPFS_GATEWAYS=silent)
    print("a folder that is spread over several nodes")
    ours(node("lonely", **lonely), "fetch", spread)
    assert ours(node("lonely", **lonely), "cat", f"{spread}/sub/deep/leaf").stdout == leaf

    if os.access("/dev/fuse", os.W_OK):
        print("the same through the drive")
        os.mkdir(TMP + "/mnt")
        drive = subprocess.Popen([BIN, "mount", "--fetch", TMP + "/mnt"], env=node("walk", **lonely), stderr=subprocess.PIPE, text=True)
        procs.append(drive)
        assert "mounted" in drive.stderr.readline()
        start = time.time()
        assert open(f"{TMP}/mnt/{spread}/sub/deep/leaf", "rb").read() == leaf
        took = time.time() - start
        print(f"  {took:.2f} s")
        assert took < 25, "a source that does not answer holds everything up"
        drive.terminate()
        assert drive.wait(10) == 0
        os.rmdir(TMP + "/mnt")

        print("the drive asks the DHT when nobody else has it")
        os.mkdir(TMP + "/mnt")
        drive = subprocess.Popen([BIN, "mount", "--fetch", TMP + "/mnt"], env=dict(node("drive"), BIPFS_DHT="auto", BIPFS_ROUTERS="http://127.0.0.1:1", BIPFS_GATEWAYS="http://127.0.0.1:1"), stderr=subprocess.PIPE, text=True)
        procs.append(drive)
        assert "mounted" in drive.stderr.readline()
        start = time.time()
        assert open(f"{TMP}/mnt/{cid}", "rb").read() == data
        print(f"  {time.time() - start:.2f} s")
        drive.terminate()
        assert drive.wait(10) == 0

    print("names")
    name = ours(host, "publish", own).stdout.decode()
    key = next(w for w in name.replace("/ipns/", " ").replace(":", " ").split() if w.startswith("k51"))
    assert own in kubos[5]("name", "resolve", "--nocache", "/ipns/" + key).stdout.decode()
    assert own in ours(me, "resolve", key).stdout.decode()
    kubos[2]("name", "publish", "--allow-offline=false", "/ipfs/" + cid)
    theirs = json.loads(kubos[2]("key", "list", "-l", "--ipns-base=base36", "--enc=json").stdout)["Keys"][0]["Id"]
    assert cid in ours(me, "resolve", theirs).stdout.decode()

    print("a running node renews")
    listed = f"{TMP}/host/dht/announced"
    c, _ = open(listed).read().split()
    server.terminate(); server.wait()
    open(listed, "w").write(f"{c} 5\n")
    server = subprocess.Popen([BIN, "serve"], env=host, stderr=open(f"{TMP}/host.log", "a"))
    procs.append(server)
    for _ in range(150):
        time.sleep(0.2)
        if open(listed).read().split()[1] != "5":
            break
    else:
        raise SystemExit("the node did not renew: " + open(f"{TMP}/host.log").read())
    ours(host, "announce", "--dht", "--remove", own)
    assert open(listed).read() == ""

    print("half of the nodes disappear")
    for k in kubos[: NODES // 2]:
        k.proc.kill()
    assert kubos[-1].id in ours(me, "find", "--dht", cid).stdout.decode()
    server.terminate()
    assert server.wait(10) == 0
    print("dht: ok")
finally:
    for p in procs:
        p.kill()
    for p in procs:
        p.wait()
    if os.environ.get("KEEP"):
        print(TMP)
    else:
        shutil.rmtree(TMP, ignore_errors=True)
