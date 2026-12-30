#!/usr/bin/env python3
"""Fetches one public block over Bitswap from whichever public peer answers first.

    python3 test/public_peers.py build/bloodipfs [CID]
"""
import json, os, subprocess, sys, tempfile, urllib.request

BIN = os.path.abspath(sys.argv[1])
# Folders, pages and pictures that many nodes hold.
CIDS = sys.argv[2:] or ["bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi", "bafybeiemxf5abjwjbikoz4mc3a3dla6ual3jsgpdr4cjr3oz3evfyavhwq", "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG"]
tried = 0
for cid in CIDS:
    req = urllib.request.Request(f"https://delegated-ipfs.dev/routing/v1/providers/{cid}", headers={"Accept": "application/json", "User-Agent": "bloodipfs-test"})
    for p in json.load(urllib.request.urlopen(req, timeout=20)).get("Providers") or []:
        for a in p.get("Addrs") or []:
            # Plain TCP only: ws, QUIC, WebTransport and relays are other transports.
            if a.count("/") != 4 or "/tcp/" not in a or not a.startswith(("/ip4/", "/dns4/", "/dns/")) or tried >= 25:
                continue
            tried += 1
            env = dict(os.environ, BLOODIPFS_PATH=tempfile.mkdtemp(), BIPFS_ROUTERS="", BIPFS_GATEWAYS="")
            try:
                r = subprocess.run([BIN, "fetch", cid, "--peer", f"{a}/p2p/{p['ID']}"], env=env, capture_output=True, text=True, timeout=25)
            except subprocess.TimeoutExpired:
                print(a, "timeout")
                continue
            print(a, "ok" if r.returncode == 0 else r.stderr.strip()[-200:])
            if r.returncode == 0:
                sys.exit(0)
sys.exit(f"none of {tried} peers delivered")
