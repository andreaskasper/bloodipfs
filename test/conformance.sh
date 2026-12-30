#!/bin/sh
# IPFS' own gateway-conformance suite against bloodipfs. Needs Go.
#
#   sh test/conformance.sh build/bloodipfs [SPECS] [go test arguments...]
set -eu
bin=$(realpath "$1")
specs=${2:-trustless-block-gateway,trustless-car-gateway,trustless-car-gateway-optional,path-raw-gateway,path-range-gateway,path-unixfs-gateway}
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
"$bin" serve 2> /dev/null &
trap 'kill $!; rm -rf "$work"' EXIT
sleep 1
# The skipped test wants the wording of Kubo's folder page.
./gateway-conformance test --gateway-url http://127.0.0.1:18480 --specs "$specs" --json "$work/report.json" -- -timeout 5m -skip "${SKIP:-^TestUnixFSDirectoryListing$}" "$@" > "$work/log" 2>&1 || true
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
