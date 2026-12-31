# bloodipfs

An IPFS node and command line in one small program, written in
[Blood](https://blood-lang.org/): add files, fetch them from the network and
check them, serve them over HTTP and libp2p, or mount them as a drive. Same CIDs
as Kubo, a tenth of the memory.


### Status & Stats

![Last Commit](https://img.shields.io/github/last-commit/andreaskasper/bloodipfs.svg)
![Commit Activity](https://img.shields.io/github/commit-activity/m/andreaskasper/bloodipfs.svg)
[![Issues](https://img.shields.io/github/issues/andreaskasper/bloodipfs.svg)](https://github.com/andreaskasper/bloodipfs/issues)
![Repo Size](https://img.shields.io/github/repo-size/andreaskasper/bloodipfs.svg)
[![CI](https://github.com/andreaskasper/bloodipfs/actions/workflows/ci.yml/badge.svg)](https://github.com/andreaskasper/bloodipfs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/andreaskasper/bloodipfs.svg)](https://github.com/andreaskasper/bloodipfs/releases)
![Stars](https://img.shields.io/github/stars/andreaskasper/bloodipfs.svg?style=social)

---

> **Experimental.** Blood is pre-alpha and its ownership checker has known gaps.
> The cryptography behind peer connections has not been audited. Keep a second
> copy of everything you put in here.

## What it is

IPFS names data by its hash. Whoever holds the bytes can hand them out, and
whoever gets them can check them, so it does not matter who sent them.

```
 files, folders                                     browsers, other gateways
      │ bipfs add                                          ▲ HTTP
      ▼                                                    │
┌───────────┐   blocks   ┌──────────────┐   ┌──────────────┴─────────────┐
│ chunk and │ ─────────► │  packs on    │ ◄─┤ bipfs serve                │
│   hash    │            │  disk, index │   │ gateway · API · Bitswap    │
└───────────┘            └──────────────┘   └──────────────┬─────────────┘
                                ▲                          ▼ libp2p
                                │ bipfs fetch         Kubo and other nodes
                         providers in the network
```

- **Language:** Blood 0.0.28 with its own `http` and `tls` packages; AWS-LC for TLS
- **Formats:** CIDv0 and v1, UnixFS with sharded folders, dag-cbor, dag-json, CAR v1 and v2
- **Names:** DNSLink and IPNS records, checked against their signature
- **Network:** trustless gateway, delegated routing, Bitswap 1.2 over TCP, Noise and Yamux, IPNI
- **Footprint:** a binary of 6 MB and 6 MB of RAM for an idle node
- **Private by default:** `add` talks to nobody, and `serve` listens on `127.0.0.1` only

## How fast

Compared with Kubo 0.40.1 on a VM with two cores, both with the settings of the
profile `unixfs-v1-2025`, so both produce the same blocks. The data was in the
page cache.

| | bloodipfs | Kubo |
| --- | ---: | ---: |
| Add a 4 GiB file | 3.4 s | 5.3 s |
| Only compute its CID | 1.5 s | 3.4 s |
| Read it into a pipe | 4.7 s | 4.4 s |
| Verify the repository | 2.6 s | 4.0 s |
| Add 50,000 small files | 2.0 s | 3.4 s |
| Write them back to disk | 0.7 s | 3.0 s |
| Memory while doing so | 31 – 38 MB | 79 – 113 MB |

And the gateway, with the load generator on the same two cores:

| | bloodipfs | Kubo |
| --- | ---: | ---: |
| Raw blocks of 4 KiB | 100,000 /s | 10,400 /s |
| Raw blocks of 1 MiB | 5,700 /s | 1,200 /s |
| Files by path, from a folder with 5,000 | 6,900 /s | 510 /s |
| A file of 256 MiB | 3.0 GiB/s | 1.5 GiB/s |
| Memory under load | 6 – 9 MB | 90 – 208 MB |

Over Bitswap, Kubo receives from bloodipfs about as fast as from another Kubo.
Kubo does far more than this program, which explains part of the difference.
Repeat the numbers on your machine with [`test/bench/`](test/bench).

What makes the difference:

- **Blocks lie in packs.** Up to 1 GiB of blocks per file, and a sorted index
  with 52 bytes per block. There is no file per block and no database.
- **The kernel sends the blocks.** The gateway hands `sendfile` a place in a
  pack; the bytes never enter the program.
- **Every step runs on all cores,** reading, hashing and writing, in buffers
  that are used again.

## Quick start

```bash
docker run -d --name bipfs -p 127.0.0.1:8080:8080 -v bipfs:/data ghcr.io/andreaskasper/bloodipfs

echo "hello" | docker exec -i bipfs bipfs add -q -
# bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am
curl http://localhost:8080/ipfs/bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am
```

Or take the program for your machine from the
[releases](https://github.com/andreaskasper/bloodipfs/releases), or
[build it](#build-from-source):

```bash
bipfs add -r photos/            # prints a CID for each file and the folder
bipfs ls bafybei…               # what is in it
bipfs get bafybei… -o copy/     # write it back, every block checked
bipfs fetch bafybei…            # bring something here from the network
bipfs fetch /ipns/docs.ipfs.tech  # or whatever a name points to right now
bipfs car export bafybei… -o photos.car
bipfs mount /mnt/ipfs           # everything you pinned, as a drive
bipfs serve                     # gateway, API and peers
```

The [compose file](docker-compose.yml) has the settings worth knowing.

## Commands

| Command | What it does |
| --- | --- |
| `add [-r] [-w] [-H] [-q] [-n] [--nocopy] [--no-pin] PATH…` | Add files or folders; `-` reads stdin. `-n` only computes the CID. `--nocopy` leaves the data where it is and remembers the place. |
| `cat CID[/PATH]` · `get CID[/PATH] [-o TARGET]` · `ls CID[/PATH]` | Read. Every block is checked against its hash on the way out. |
| `diff CID CID` | What changed between two folders |
| `fetch CID\|NAME [--peer ADDRESS] [--replace]` | Bring a CID, or what a name like `/ipns/example.com` points to, here from the network and pin it. `--replace` releases what the name pointed to before. All sources are asked at once, and interrupted fetches continue where they stopped. |
| `resolve NAME…` | Show what a domain or an IPNS name points to |
| `publish [--key NAME] CID` · `key new NAME` · `key ls` | Point an IPNS name of your own to a CID. Every key is a name. |
| `mount FOLDER [CID\|NAME]` | Show the pins, or one folder, as a read-only drive |
| `serve` | Run the gateway, the API and the peer-to-peer node |
| `announce [--remove] [CID…]` | Tell the network that this node has its pins, or these CIDs |
| `pin add\|rm CID…` · `pin ls` · `gc` | Keep and release; `gc` deletes everything no pin needs. `pin add --name /ipns/example.com CID` gives the content a name. |
| `verify [--reindex]` · `stat` · `id` | Read every block again; sizes; this node's identity |
| `car export CID [-o FILE]` · `car import FILE…` · `block CID` | CAR files and single blocks |

`bloodipfs help` lists all options. The exit code is `0`, `1` for trouble and
`2` for a command that makes no sense.

## Configuration

The repository is in `$BLOODIPFS_PATH`, or in `~/.bloodipfs`. The rest are
environment variables for `serve`, `fetch` and `announce`, all optional.

| Variable | Default | Purpose |
| --- | --- | --- |
| `BIPFS_GATEWAY` | `127.0.0.1:8080` | Address of the gateway, or `off` |
| `BIPFS_TRUSTLESS` | `0` | `1` serves raw blocks and CARs only, nothing a browser would render |
| `BIPFS_API` | `127.0.0.1:5001` | Address of the Kubo-compatible API, or `off`. **Whoever reaches it can write.** |
| `BIPFS_SWARM` | `127.0.0.1:4001` | Address for other IPFS nodes, or `off`. `0.0.0.0:4001` opens it. |
| `BIPFS_PUBLIC_SWARM` | — | How others reach that port, like `/ip4/203.0.113.7/tcp/4001` |
| `BIPFS_PUBLIC_URL` | — | How others reach the gateway, like `https://ipfs.example.com`. `announce` needs it. |
| `BIPFS_MAX_CONNECTIONS`, `BIPFS_MAX_PEERS` | `1000`, `256` | Limits. Keep their sum below `ulimit -n`. |
| `BIPFS_THREADS` | one per core, up to 4 | Event loops of the gateway |
| `BIPFS_ROUTERS` | `https://delegated-ipfs.dev` | Who `fetch` asks where a CID is, and who finds and spreads IPNS records |
| `BIPFS_DNS` | `https://cloudflare-dns.com/dns-query` | DNS over HTTPS for DNSLinks, with JSON answers |
| `BIPFS_GATEWAYS` | `https://trustless-gateway.link` | Gateways `fetch` always tries last |
| `BIPFS_INDEXERS` | `https://cid.contact` | Who `announce` tells |

> **What others can see:** the gateway and the peer port hand out *every* block
> in the repository to anybody who reaches them and knows its CID, announced or
> not. A CID is not a password. Encrypt what must stay secret before adding it.

## bloodfs, the drive

```bash
bipfs mount /mnt/ipfs                      # all pins, by name
bipfs mount /mnt/docs /ipns/docs.ipfs.tech # or one folder
```

Every program can read the files then. Each block is checked against its hash
before anybody sees it, and a damaged one is a read error instead of wrong data.
The drive is read-only and shows what is in the repository; `fetch` brings the
rest. Under the name `bloodfs` the program does only this: `ln -s bloodipfs
bloodfs`. Users other than root need the package `fuse3`.

## Websites

What has a name like `/ipns/example.com` in the repository is served under
`/ipns/example.com/`, and as a whole website to everybody who asks for the host
`example.com`. Point the domain to the node or to a proxy in front of it:

```bash
# A mirror of somebody else's site, renewed by a timer
bipfs fetch --replace /ipns/docs.ipfs.tech && bipfs gc

# A site of your own, with no name service involved
bipfs pin add --name /ipns/example.com --replace "$(bipfs add -r -q site/)"
```

Without a domain, a key is a name too. `serve` renews it twice a day:

```bash
bipfs key new blog                 # prints k51…, the name
bipfs publish --key blog "$(bipfs add -r -q site/)"
```

This makes the CID public. For others to get the content as well, the node has to
be reachable, and `announce` has to tell them where it is.

The gateway never looks up a name for a visitor. It knows what you gave it.

## Metrics

`/metrics` on the gateway, for Prometheus. All names start with `bloodipfs_`.

| Metric | Type | Labels |
| --- | --- | --- |
| `requests_total` | counter | `kind`: `raw`, `car`, `file`, `folder`, `other` |
| `responses_total` | counter | `outcome`: `ok`, `client_error`, `server_error` |
| `responses_aborted_total`, `sent_bytes_total` | counter | |
| `connections_open` | gauge | |
| `connections_accepted_total`, `connections_refused_total` | counter | |
| `peers_connected` | gauge | |
| `peers_accepted_total`, `peers_failed_total` | counter | |
| `bitswap_wants_total`, `bitswap_blocks_sent_total`, `bitswap_sent_bytes_total` | counter | |
| `blocks`, `repository_bytes`, `uptime_seconds` | gauge | |

## Works with

- **Kubo:** `ipfs --api /ip4/127.0.0.1/tcp/5001 add|cat|ls|pin …` talks to this
  node, and CAR files go both ways. Bitswap works in both directions.
- **The gateway specifications:** IPFS' own conformance suite passes for the
  trustless gateway (blocks and CARs) and for raw blocks, ranges and files by
  path. One test is left out, which wants the wording of Kubo's folder page.
- **The public network:** CI fetches a CID through routers and gateways, and a
  second time from a public peer over Bitswap alone.
- **IPNI:** advertisements are read by the official Go library in the tests.

## What it does not do

- **No DHT.** `fetch` asks a delegated router and `announce` an indexer, both
  over HTTPS. You can choose which.
- **No QUIC, WebTransport, relays or hole punching.** Peers connect over TCP, and
  this node has to be reachable to serve them.
- **No HTML previews of dag-cbor, no TAR.**
- **SHA-256 only,** plus tiny inlined blocks. Others are counted and skipped.
- **No writing through the drive.** It shows what is there.

The [roadmap](https://andreaskasper.github.io/bloodipfs/roadmap.html) says what may come.

## Build from source

Needs Linux, Blood 0.0.28, Clang 16 or newer and `lld`.

```bash
cd src
blood test
blood build --release --lto full --opt 2 -o ../build/bloodipfs
sudo install ../build/bloodipfs /usr/local/bin/ && sudo ln -s bloodipfs /usr/local/bin/bipfs
```

The first build downloads AWS-LC, pinned by hash. The binary expects a CPU from
about 2013 on (x86-64-v3) or arm64. For anything older, build with
`BLOOD_CPU=generic`.

The tests need Python, and Kubo or Go for the comparisons:

```bash
python3 test/e2e.py build/bloodipfs                       # commands, gateway, API, peers, broken input
python3 test/kubo.py build/bloodipfs /path/to/ipfs        # same CIDs, CAR files both ways
python3 test/peers.py build/bloodipfs /path/to/ipfs       # Bitswap both ways
python3 test/fetch.py build/bloodipfs                     # many sources, slow and lying ones too
python3 test/mount.py build/bloodipfs                     # the drive
sh test/conformance.sh build/bloodipfs                    # IPFS' gateway suite
```

## Project layout

```
.
├── Dockerfile
├── docker-compose.yml
├── deploy/                   # systemd unit
├── docs/                     # the documentation site, and design.md
├── test/                     # end to end, against Kubo, against IPNI's library
│   └── bench/
└── src/
    ├── main.blood            # environment, exit codes
    ├── cli.blood             # the commands
    ├── cid.blood             # CIDs and their spellings
    ├── node.blood            # dag-pb, UnixFS, sharding
    ├── store.blood           # packs, index, commits
    ├── import.blood          # files and folders into blocks
    ├── dag.blood             # links, paths, reading files
    ├── pins.blood            # pins and clean-up
    ├── car.blood
    ├── node_loop.blood       # event loop for gateway and peers
    ├── gateway.blood         # /ipfs/, metrics
    ├── request.blood         # HTTP parser
    ├── api.blood             # Kubo's RPC API, in part
    ├── noise.blood           # encryption between peers
    ├── peer.blood            # Yamux, identify, Bitswap
    ├── dial.blood            # connections to peers
    ├── fetch.blood           # blocks from the network
    ├── announce.blood        # IPNI advertisements
    ├── names.blood           # DNSLink and IPNS
    ├── publish.blood         # IPNS names of your own
    ├── bloodfs.blood         # the drive: FUSE requests and answers
    ├── mount.blood           # the drive: talking to the kernel
    ├── fuse_mount.c          # the one thing Blood cannot do: mounting
    └── *_tests.blood
```

## Documentation

- Docs site: <https://andreaskasper.github.io/bloodipfs/>
- Design and repository format: [`docs/design.md`](docs/design.md)

## Contributing

Contributions are welcome. Open an issue or submit a pull request.

## License

MIT License, (c) 2026 Andreas Kasper. See `LICENSE`.

## Support the project

If this project saves you time, consider supporting its development:

[![donate via Patreon](https://img.shields.io/badge/Donate-Patreon-green.svg)](https://www.patreon.com/AndreasKasper)
[![donate via PayPal](https://img.shields.io/badge/Donate-PayPal-green.svg)](https://www.paypal.me/AndreasKasper)
[![donate via Ko-fi](https://img.shields.io/badge/Donate-Ko--fi-green.svg)](https://ko-fi.com/andreaskasper)
[![Sponsors](https://img.shields.io/github/sponsors/andreaskasper)](https://github.com/sponsors/andreaskasper)

---

Made by [Andreas Kasper](https://github.com/andreaskasper)
