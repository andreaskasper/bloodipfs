#!/usr/bin/env python3
"""From nothing to the first provider in the public DHT, bloodipfs against Kubo. Needs outgoing TCP
to any port.

    python3 test/bench/dht.py build/bloodipfs /path/to/ipfs [ROUNDS]
"""
import json, os, shutil, statistics, subprocess, sys, tempfile, time

BIN, KUBO = map(os.path.abspath, sys.argv[1:3])
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 5
CIDS = ["bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi", "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG", "bafybeiemxf5abjwjbikoz4mc3a3dla6ual3jsgpdr4cjr3oz3evfyavhwq"]


def ask(*cmd, env):
    """Runs a command until its first line. Returns the seconds it took, or None."""
    start = time.time()
    p = subprocess.Popen(["timeout", "60", *cmd], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    line = p.stdout.readline()
    took = time.time() - start
    p.kill(); p.wait()
    return took if line.strip() else None


def show(what, got):
    ok = [g for g in got if g is not None]
    print(f"{what:58} {statistics.median(ok) if ok else float('nan'):6.2f} s median, {len(ok)} of {len(got)} answered", flush=True)


cold, warm, kcold, kwarm = [], [], [], []
for i in range(ROUNDS):
    cid = CIDS[i % len(CIDS)]
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, BLOODIPFS_PATH=tmp + "/ours", IPFS_PATH=tmp + "/kubo", IPFS_TELEMETRY="off", BIPFS_DHT="on", BIPFS_ROUTERS="")
    cold.append(ask(BIN, "find", "--dht", cid, env=env))
    warm.append(ask(BIN, "find", "--dht", cid, env=env))
    subprocess.run([KUBO, "init"], env=env, stdout=subprocess.DEVNULL, check=True)
    # Without the HTTP routers Kubo asks by default, so that both search the same DHT.
    subprocess.run([KUBO, "config", "Routing.Type", "dhtclient"], env=env, check=True)
    start = time.time()
    d = subprocess.Popen([KUBO, "daemon"], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for l in d.stdout:
        if "Daemon is ready" in l:
            break
    up = time.time() - start
    t = ask(KUBO, "routing", "findprovs", "-n", "1", cid, env=env)
    kcold.append(None if t is None else up + t)
    time.sleep(20)
    kwarm.append(ask(KUBO, "routing", "findprovs", "-n", "1", cid, env=env))
    d.kill(); d.wait()
    shutil.rmtree(tmp, ignore_errors=True)
show("bloodipfs, new repository", cold)
show("bloodipfs, second time, still without a daemon", warm)
show("Kubo, new repository, starting its daemon included", kcold)
show("Kubo, daemon up for 20 s", kwarm)
