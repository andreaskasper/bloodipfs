#!/usr/bin/env python3
"""Times bloodipfs against Kubo on one big file and on many small ones.

    python3 test/bench/add.py build/bloodipfs /path/to/ipfs [GIB]
"""
import os, shutil, subprocess, sys, tempfile

BIN, KUBO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
GIB = int(sys.argv[3]) if len(sys.argv) > 3 else 4
TMP = tempfile.mkdtemp(prefix="bipfs-bench-")
ENV = dict(os.environ, BLOODIPFS_PATH=TMP + "/ours", IPFS_PATH=TMP + "/kubo", IPFS_TELEMETRY="off")
MEASURE = TMP + "/measure"
subprocess.run(["cc", "-O2", "-o", MEASURE, os.path.join(os.path.dirname(os.path.abspath(__file__)), "measure.c")], check=True)


def timed(label, *cmd):
    """Runs a command; prints wall time, CPU time and peak memory."""
    p = subprocess.Popen([MEASURE, *cmd], env=dict(ENV, MEASURE=TMP + "/measured"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    last = b""
    while chunk := p.stdout.read(1 << 20):
        last = chunk
    status = p.wait()
    wall, cpu, peak = map(float, open(TMP + "/measured").read().split())
    print(f"{label:34} {wall:7.2f} s {cpu:7.2f} s CPU {peak / 1024:7.0f} MB{'' if status == 0 else '  FAILED'}")
    return last.decode(errors="replace").split()[-1] if last and len(last) < 200 else ""


try:
    subprocess.run([KUBO, "init", "--profile", "unixfs-v1-2025"], env=ENV, stdout=subprocess.DEVNULL, check=True)
    big, small = TMP + "/big", TMP + "/small"
    with open(big, "wb") as f:
        for _ in range(GIB * 64):
            f.write(os.urandom(1 << 24))
    for d in range(200):
        os.makedirs(f"{small}/{d}")
        for i in range(250):
            open(f"{small}/{d}/{i}", "wb").write(os.urandom(4000))
    subprocess.run(["sync"])
    print(f"{GIB} GiB file, data in the page cache")
    timed("bloodipfs add -n", BIN, "add", "-q", "-n", big)
    timed("kubo add -n", KUBO, "add", "-Q", "-n", big)
    root = timed("bloodipfs add", BIN, "add", "-q", big)
    assert root == timed("kubo add", KUBO, "add", "-Q", big)
    timed("bloodipfs cat", BIN, "cat", root)
    timed("kubo cat", KUBO, "cat", root)
    timed("bloodipfs verify", BIN, "verify")
    timed("kubo repo verify", KUBO, "repo", "verify")
    print("50,000 files of 4 kB")
    root = timed("bloodipfs add -r", BIN, "add", "-r", "-q", small)
    assert root == timed("kubo add -r", KUBO, "add", "-r", "-Q", small)
    timed("bloodipfs get", BIN, "get", root, "-o", TMP + "/o1")
    timed("kubo get", KUBO, "get", root, "-o", TMP + "/o2")
finally:
    shutil.rmtree(TMP, ignore_errors=True)
