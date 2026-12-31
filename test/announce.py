#!/usr/bin/env python3
"""Announces to a stand-in for cid.contact that reads the advertisements with IPNI's own library.

    (cd test/ipni && go build -o ../../build/ipnicheck .)
    python3 test/announce.py build/bloodipfs build/ipnicheck
"""
import os, shutil, socket, subprocess, sys, tempfile, time

BIN, CHECK = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
TMP = tempfile.mkdtemp(prefix="bipfs-announce-")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


GW, IX = port(), port()
ENV = dict(os.environ, BIPFS_DHT="off", BLOODIPFS_PATH=TMP + "/repo", BIPFS_GATEWAY=f"127.0.0.1:{GW}", BIPFS_API="off", BIPFS_SWARM="off", BIPFS_PUBLIC_URL=f"http://127.0.0.1:{GW}", BIPFS_INDEXERS=f"http://127.0.0.1:{IX}")


def run(*args, data=None):
    return subprocess.run([BIN, *args], env=ENV, input=data, check=True, stdout=subprocess.PIPE).stdout.decode()


def announce(*args):
    p = subprocess.Popen([CHECK, "-listen", f"127.0.0.1:{IX}"], stdout=subprocess.PIPE)
    time.sleep(0.7)
    run("announce", *args)
    out = p.communicate(timeout=30)[0].decode()
    assert p.returncode == 0
    print(out, end="")
    return out.strip().split("\n")


node = None
try:
    os.makedirs(TMP + "/many")
    for i in range(20000):
        open(f"{TMP}/many/{i}", "w").write(str(i))
    many = run("add", "-r", "-q", TMP + "/many").strip()
    one = run("add", "-q", "-", data=b"hello\n").strip()
    node = subprocess.Popen([BIN, "serve"], env=ENV)
    time.sleep(0.5)
    ads = announce()
    assert len(ads) == 2 and f"root={one} entries=1 " in ads[0] and f"root={many} " in ads[1]
    # More than one block of entries.
    assert int(ads[1].split("entries=")[1].split()[0]) > 20000
    assert len(announce()) == 2, "nothing new, nothing added"
    ads = announce("--remove", one)
    assert len(ads) == 3 and "entries=0 remove=true" in ads[0]
    assert len(announce()) == 4

    # Both in one step. With -q, only the CID comes out.
    p = subprocess.Popen([CHECK, "-listen", f"127.0.0.1:{IX}"], stdout=subprocess.PIPE)
    time.sleep(0.7)
    new = run("add", "-q", "--announce", "-", data=b"added and announced\n").strip()
    assert "\n" not in new, new
    assert f"root={new} entries=1 " in p.communicate(timeout=30)[0].decode()
    assert new in run("pin", "ls")
    for bad, env in ((["-n"], ENV), (["--no-pin"], ENV), ([], dict(ENV, BIPFS_PUBLIC_URL="")), ([], dict(ENV, BIPFS_PUBLIC_URL="nonsense"))):
        r = subprocess.run([BIN, "add", "-q", "--announce", *bad, "-"], env=env, input=b"not added", capture_output=True)
        assert r.returncode == 2 and not r.stdout, r
    # Nobody listens now: the file is here all the same, and the exit code says what went wrong.
    r = subprocess.run([BIN, "add", "-q", "--announce", "-"], env=ENV, input=b"kept\n", capture_output=True, text=False)
    assert r.returncode == 1 and b"added, but not announced" in r.stderr, r
    assert r.stdout.decode().strip() in run("pin", "ls")
    print("ok")
finally:
    if node:
        node.kill()
    shutil.rmtree(TMP, ignore_errors=True)
