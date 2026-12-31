#!/usr/bin/env python3
"""A bloodipfs node and a Kubo node that only know each other: libp2p, Bitswap and the gateway.

    python3 test/peers.py build/bloodipfs /path/to/ipfs [MIB]
"""
import json, os, random, shutil, socket, subprocess, sys, tempfile, time

BIN, KUBO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
MIB = int(sys.argv[3]) if len(sys.argv) > 3 else 64
TMP = tempfile.mkdtemp(prefix="bipfs-peers-")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


GW, SW, KSW, KAPI, KGW = (port() for _ in range(5))
ENV = dict(os.environ, BIPFS_DHT="off", BLOODIPFS_PATH=TMP + "/ours", IPFS_PATH=TMP + "/kubo", IPFS_TELEMETRY="off", BIPFS_GATEWAY=f"127.0.0.1:{GW}", BIPFS_SWARM=f"127.0.0.1:{SW}", BIPFS_API="off")
procs = []


def run(*cmd, ok=True, timeout=120, env=ENV):
    p = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout)
    if ok and p.returncode:
        sys.exit(f"{' '.join(cmd)}: {p.stderr.decode()}")
    return p.stdout


try:
    tree = TMP + "/tree"
    os.makedirs(tree)
    rng = random.Random(3)
    open(tree + "/big", "wb").write(rng.randbytes(MIB << 20))
    for i in range(400):
        open(f"{tree}/{i}", "wb").write(rng.randbytes(rng.randrange(5000)))
    root = run(BIN, "add", "-r", "-q", tree).decode().strip()
    ident = run(BIN, "id").decode().split()[0]
    procs.append(subprocess.Popen([BIN, "serve"], env=ENV))

    run(KUBO, "init", "--profile", "test")
    run(KUBO, "config", "--json", "Addresses.Swarm", json.dumps([f"/ip4/127.0.0.1/tcp/{KSW}"]))
    run(KUBO, "config", "Addresses.API", f"/ip4/127.0.0.1/tcp/{KAPI}")
    run(KUBO, "config", "Addresses.Gateway", f"/ip4/127.0.0.1/tcp/{KGW}")
    run(KUBO, "config", "Routing.Type", "none")
    procs.append(subprocess.Popen([KUBO, "daemon"], env=ENV, stdout=subprocess.DEVNULL, stderr=open(TMP + "/kubo.log", "w")))
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", KAPI), 1).close()
            break
        except OSError:
            time.sleep(0.1)
    addr = f"/ip4/127.0.0.1/tcp/{SW}/p2p/{ident}"
    print(run(KUBO, "swarm", "connect", addr).decode().strip())
    assert ident in run(KUBO, "swarm", "peers").decode()
    info = json.loads(run(KUBO, "id", ident))
    assert info["AgentVersion"].startswith("bloodipfs/") and "/ipfs/bitswap/1.2.0" in info["Protocols"], info
    print(run(KUBO, "ping", "-n", "2", ident).decode().strip().split("\n")[-1])
    start = time.time()
    run(KUBO, "cat", root + "/big")
    big = time.time() - start
    start = time.time()
    run(KUBO, "get", "-o", TMP + "/got", root)
    small = time.time() - start
    assert subprocess.run(["diff", "-r", tree, TMP + "/got"]).returncode == 0
    print(f"Kubo got {MIB} MiB over Bitswap in {big:.2f} s ({MIB / big:.0f} MiB/s), and 400 small files in {small:.2f} s")
    # Something nobody has: the refusal must not hang the connection.
    run(KUBO, "cat", "--timeout=2s", "bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am", ok=False)
    assert ident in run(KUBO, "swarm", "peers").decode()

    if True:
        kid = json.loads(run(KUBO, "id"))["ID"]
        open(TMP + "/theirs", "wb").write(rng.randbytes(MIB << 20))
        theirs = run(KUBO, "add", "-Q", TMP + "/theirs").decode().strip()
        env = dict(ENV, BLOODIPFS_PATH=TMP + "/other", BIPFS_ROUTERS="", BIPFS_GATEWAYS="")
        start = time.time()
        run(BIN, "fetch", "--peer", f"/ip4/127.0.0.1/tcp/{KSW}/p2p/{kid}", theirs, env=env)
        took = time.time() - start
        run(BIN, "get", theirs, "-o", TMP + "/back", env=env)
        assert subprocess.run(["cmp", TMP + "/theirs", TMP + "/back"]).returncode == 0
        print(f"bloodipfs got {MIB} MiB from Kubo over Bitswap in {took:.2f} s ({MIB / took:.0f} MiB/s)")
    print("ok")
except BaseException:
    print(open(TMP + "/kubo.log").read()[-1500:], file=sys.stderr)
    raise
finally:
    for p in procs:
        p.kill()
    shutil.rmtree(TMP, ignore_errors=True)
