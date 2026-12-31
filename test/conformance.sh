#!/bin/sh
# IPFS' own gateway-conformance suite against bloodipfs. Needs Go.
#
#   sh test/conformance.sh build/bloodipfs [SPECS] [go test arguments...]
set -eu
bin=$(realpath "$1")
specs=${2:-trustless-block-gateway,trustless-car-gateway,trustless-car-gateway-optional,path-raw-gateway,path-range-gateway,path-unixfs-gateway,subdomain-gateway,dnslink-gateway}
if [ $# -gt 1 ]; then shift 2; else shift; fi
version=v0.14.1
suite=${SUITE_DIR:-$(dirname "$bin")/gateway-conformance}
[ -d "$suite" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$version" https://github.com/ipfs/gateway-conformance "$suite"
cd "$suite"
[ -x ./gateway-conformance ] || go build -o ./gateway-conformance ./cmd/gateway-conformance
work=$(mktemp -d)
./gateway-conformance extract-fixtures --merged=true --dir "$work/fixtures" > /dev/null 2>&1

export BLOODIPFS_PATH="$work/repo" BIPFS_GATEWAY=127.0.0.1:18480 BIPFS_API=off BIPFS_SWARM=off
"$bin" car import --no-pin "$work"/fixtures/*.car > /dev/null
# Names as if they had been fetched: the domains and keys of the fixtures.
python3 - "$bin" fixtures << 'PY'
import glob, re, subprocess, sys
hello = "bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am"
names = {k: hello for k in ("k51qzi5uqu5dk3v4rmjber23h16xnr23bsggmqqil9z2gduiis5se8dht36dam", "QmVujd5Vb7moysJj8itnGufN7MEtPRCNHkKpNuA4onsRa3")}
for f in glob.glob(sys.argv[2] + "/*/dnslink.yml"):
    for domain, path in re.findall(r"domain: (\S+)[^/]*?(?:#[^\n]*\n\s*)*path: (\S+)", open(f).read()):
        names[domain] = hello if path.startswith("/ipns/") else path.removeprefix("/ipfs/")
for name, cid in names.items():
    p = subprocess.run([sys.argv[1], "pin", "add", "--name", "/ipns/" + name, cid], capture_output=True, text=True)
    if p.returncode and "not here" not in p.stderr: print(name, p.stderr.strip())
PY
export BIPFS_SUBDOMAINS=example.com
"$bin" serve 2> /dev/null &
trap 'kill $!; rm -rf "$work"' EXIT
sleep 1
# The skipped tests want the wording of Kubo's folder page.
./gateway-conformance test --gateway-url http://127.0.0.1:18480 --subdomain-url http://example.com --specs "$specs" --json "$work/report.json" -- -timeout 5m -skip "${SKIP:-^TestUnixFSDirectoryListing$|^Test.*$/(Kubo-specifics|valid_.*_in_directory_listing)}" "$@" > "$work/log" 2>&1 || true
python3 - "$work/report.json" << 'PY'
import json, sys
n = {"pass": 0, "fail": 0}
for line in open(sys.argv[1]):
    e = json.loads(line)
    if "Test" in e and e["Action"] in n:
        n[e["Action"]] += 1
        if e["Action"] == "fail": print("FAIL", e["Test"])
print(f"conformance: {n['pass']} passed, {n['fail']} failed")
sys.exit(n["fail"] > 0 or n["pass"] < 50)
PY
