#!/usr/bin/env python3
"""bloodfs: the repository as a drive. Needs /dev/fuse, and fusermount3 unless run by root.

    python3 test/mount.py build/bloodipfs [UID]

With a UID, root runs everything as that user.
"""
import concurrent.futures, errno, os, random, shutil, signal, subprocess, sys, tempfile, time

if len(sys.argv) > 2:
    os.setgroups([])
    os.setgid(int(sys.argv[2]))
    os.setuid(int(sys.argv[2]))
BIN = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="bipfs-mount-")
MNT = TMP + "/mnt"
os.environ["BLOODIPFS_PATH"] = TMP + "/repo"
rng = random.Random(5)
drives = []


def run(*args, ok=True):
    p = subprocess.run([BIN, *args], capture_output=True, text=True)
    if (p.returncode == 0) != ok:
        sys.exit(f"{args}: {p.returncode} {p.stderr}")
    return p.stdout.strip() if ok else p.stderr


def mount(*args, program=(BIN, "mount")):
    p = subprocess.Popen([*program, MNT, *args], stderr=subprocess.PIPE, text=True)
    drives.append(p)
    line = p.stderr.readline()
    assert "mounted" in line, line
    return p


def unmount(p):
    p.send_signal(signal.SIGTERM)
    assert p.wait(5) == 0, p.stderr.read()
    assert not os.path.ismount(MNT)


def fails(code, f):
    try:
        f()
    except OSError as e:
        assert e.errno == code, e
        return
    raise AssertionError("no failure")


try:
    os.makedirs(MNT)
    tree = TMP + "/tree"
    os.makedirs(tree + "/many")
    os.makedirs(tree + "/deep/er/and/deeper")
    # Enough entries for a sharded folder.
    names = [f"a rather long file name, so that the folder gets big {i} äöü" for i in range(6000)]
    for i, n in enumerate(names):
        open(f"{tree}/many/{n}", "w").write(str(i))
    big = rng.randbytes(50_000_000)
    open(f"{tree}/big", "wb").write(big)
    open(f"{tree}/empty", "w").close()
    open(f"{tree}/deep/er/and/deeper/x", "w").write("x")
    os.symlink("deep/er", f"{tree}/short")
    root = run("add", "-r", "-q", tree)

    d = mount(root)
    assert subprocess.run(["diff", "-r", tree, MNT]).returncode == 0
    assert sorted(os.listdir(MNT + "/many")) == sorted(names)
    assert os.readlink(MNT + "/short") == "deep/er" and open(MNT + "/short/and/deeper/x").read() == "x"
    s = os.stat(MNT + "/big")
    assert s.st_size == len(big) and s.st_mode == 0o100444 and s.st_uid == os.getuid()
    for f in [lambda: open(MNT + "/new", "w"), lambda: open(MNT + "/big", "r+"), lambda: os.unlink(MNT + "/big"), lambda: os.mkdir(MNT + "/d"), lambda: os.rename(MNT + "/big", MNT + "/b")]:
        fails(errno.EROFS, f)
    fails(errno.ENOENT, lambda: os.stat(MNT + "/nope"))
    fails(errno.ENOTDIR, lambda: os.stat(MNT + "/big/x"))

    # Many readers at once, at random places, with and without the kernel's cache.
    def reader(seed):
        r = random.Random(seed)
        fd = os.open(MNT + "/big", os.O_RDONLY | (os.O_DIRECT if seed % 2 else 0))
        for _ in range(200):
            a = r.randrange(len(big) // 4096) * 4096
            n = r.randrange(1, 64) * 4096
            if seed % 2:
                import mmap
                buf = mmap.mmap(-1, n)
                k = os.preadv(fd, [buf], a)
                got = buf[:k]
            else:
                got = os.pread(fd, n, a)
            assert got == big[a:a + n]
            assert open(f"{MNT}/many/{names[r.randrange(6000)]}").read().isdigit()
        os.close(fd)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(reader, range(8)))
    if os.getuid() == 0:
        # The kernel forgets what it knew, and asks again.
        for _ in range(3):
            subprocess.run("sync; echo 2 > /proc/sys/vm/drop_caches; ls -lR " + MNT + " > /dev/null", shell=True, check=True)
    unmount(d)
    print("reading: ok")

    # All pins, and what changes while the drive is there. This time under its other name.
    os.symlink(BIN, TMP + "/bloodfs")
    d = mount(program=(TMP + "/bloodfs",))
    assert os.listdir(MNT) == ["tree"] and os.path.getsize(f"{MNT}/tree/big") == len(big)
    assert os.listdir(f"{MNT}/{root}") and open(f"{MNT}/{run('add', '-q', '--no-pin', tree + '/deep/er/and/deeper/x')}").read() == "x"
    one = run("add", "-r", "-q", tree + "/deep")
    run("pin", "add", "--name", "/ipns/site.test", one)
    time.sleep(1.6)
    assert sorted(os.listdir(MNT)) == ["site.test", "tree"] and os.listdir(MNT + "/site.test") == ["er"]
    run("pin", "add", "--name", "/ipns/site.test", "--replace", root)
    time.sleep(1.6)
    assert "big" in os.listdir(MNT + "/site.test")
    run("pin", "rm", root)
    run("gc")
    time.sleep(1.6)
    assert os.listdir(MNT) == []
    fails(errno.ENOENT, lambda: os.stat(f"{MNT}/{root}"))
    # Taken away from outside.
    subprocess.run(["umount" if os.getuid() == 0 else "fusermount3", *([] if os.getuid() == 0 else ["-u"]), MNT], check=True)
    assert d.wait(5) == 0
    print("pins: ok")

    # A damaged block is an error, not wrong data.
    root = run("add", "-r", "-q", tree)
    pack = max((f"{TMP}/repo/packs/{p}" for p in os.listdir(TMP + "/repo/packs")), key=os.path.getsize)
    with open(pack, "r+b") as f:
        at = f.read().index(big[7_000_000:7_000_032])
        f.seek(at)
        f.write(b"oops")
    d = mount(root)
    with open(MNT + "/big", "rb", buffering=0) as f:
        assert f.read(1000) == big[:1000]
        f.seek(6_990_000)
        fails(errno.EIO, lambda: [f.read(4096) for _ in range(100)])
        f.seek(20_000_000)
        assert f.read(1000) == big[20_000_000:20_001_000]
    unmount(d)
    print("damage: ok")
    assert "is not here" in run("mount", MNT, "/ipns/none.test", ok=False)
    print("ok")
finally:
    for p in drives:
        if p.poll() is None:
            p.terminate()
            p.wait(5)
    shutil.rmtree(TMP, ignore_errors=True)
