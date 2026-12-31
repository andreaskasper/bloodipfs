# bloodipfs

**An IPFS node that needs 6 MB of memory.** One program of 6 MB adds files,
finds and fetches them in the network, serves them over HTTP and libp2p, and
shows them as a drive. It produces the same CIDs as Kubo.

```bash
curl -fsSL https://raw.githubusercontent.com/andreaskasper/bloodipfs/main/install.sh | sh
```

![A terminal: adding a folder, looking up a name, fetching over the DHT in two seconds, mounting everything as a drive](docs/demo.svg)

![As a gateway: 154,000 blocks per second against 12,600 for Rainbow and 10,600 for Kubo, with 6 MB of memory against 72 and 87](docs/compare.svg)

[Measured](#how-fast) on two cores, with scripts you can run yourself. Written in
[Blood](https://blood-lang.org/).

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
- **Network:** the DHT, trustless gateway, delegated routing, Bitswap 1.2 over TCP, Noise and Yamux, IPNI
- **Footprint:** a binary of 6 MB and 6 MB of RAM for an idle node
- **Private by default:** `add` talks to nobody, and `serve` listens on `127.0.0.1` only

## How fast

Next to Kubo 0.40.1 on a VM with two cores. Both use the settings of the profile
`unixfs-v1-2025`, so both produce the same blocks. The data was in the page cache.

| | bloodipfs | Kubo |
| --- | ---: | ---: |
| Add a 4 GiB file | 4.2 s | 6.1 s |
| Only compute its CID | 1.9 s | 3.8 s |
| Read it into a pipe | 4.2 s | 4.9 s |
| Verify the repository | 2.9 s | 4.9 s |
| Add 50,000 small files | 2.4 s | 4.8 s |
| Write them back to disk | 0.9 s | 3.9 s |
| Memory while doing so | 7 – 38 MB | 87 – 114 MB |

The gateway, with the load generator on the same two cores:

| | bloodipfs | Kubo |
| --- | ---: | ---: |
| Raw blocks of 4 KiB | 95,000 /s | 9,800 /s |
| Raw blocks of 1 MiB | 3,800 /s | 1,200 /s |
| Files by path, from a folder with 5,000 | 6,400 /s | 560 /s |
| A file of 256 MiB | 3.5 GiB/s | 1.6 GiB/s |
| Memory under load | 6 – 9 MB | 89 – 184 MB |

And next to more programs, in a shorter run:

| | bloodipfs | Kubo 0.40.1 | Rainbow 1.25 | Helia 7.2 | ipfs-car 3.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Program | 5.7 MB | 119 MB | 53 MB | Node.js | Node.js |
| Idle node | 6 MB | 68 MB | 61 MB | — | — |
| Add 1 GiB | 1.1 s | 1.3 s | — | 1.7 s | 2.9 s |
| Add 10,000 files of 4 kB | 0.14 s | 1.0 s | — | 4.5 s | 3.5 s |
| 4 kB blocks from the gateway | 154,000 /s | 10,600 /s | 12,600 /s | — | — |

From node to node over Bitswap, both on the same machine:

| From → to | 1 GiB | 5,000 small files | Memory of the sender |
| --- | ---: | ---: | ---: |
| bloodipfs → bloodipfs | 2.8 s | 0.15 s | 11 MB |
| bloodipfs → Kubo | 3.4 s | 3.3 s | 11 MB |
| Kubo → bloodipfs | 4.1 s | 0.28 s | 92 MB |
| Kubo → Kubo | 4.4 s | 3.3 s | 92 MB |

Asking the public DHT for the first provider of a CID, from a GitHub runner,
medians of five in two runs:

| | bloodipfs | Kubo |
| --- | ---: | ---: |
| New repository, everything included | 0.3 – 0.6 s | 1.1 – 1.2 s |
| Second time | 0.12 s, no daemon | 0.05 – 0.10 s, with its daemon running |

Kubo's running daemon wins the last line: it keeps connections open, and this
program starts from nothing each time. Kubo also does far more in general, which
explains part of the other differences. Repeat all of it on your machine with
[`test/bench/`](test/bench).

What makes the difference:

- **Blocks lie in packs.** Up to 1 GiB of blocks per file, and a sorted index
  with 52 bytes per block. There is no file per block and no database.
- **The kernel sends the blocks.** The gateway hands `sendfile` a place in a
  pack; the bytes never enter the program.
- **Every step runs on all cores,** reading, hashing and writing, in buffers
  that are used again.

## Quick start

The line at the top puts the program into `~/.local/bin`, after checking its
hash. [`install.sh`](install.sh) is short enough to read first. It needs Linux on
x86-64 or arm64 with glibc 2.34 or newer. Everywhere else there is Docker:

```bash
docker run -d --name bipfs -p 127.0.0.1:8080:8080 -v bipfs:/data ghcr.io/andreaskasper/bloodipfs

echo "hello" | docker exec -i bipfs bipfs add -q -
# bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am
curl http://localhost:8080/ipfs/bafkreicysg23kiwv34eg2d7qweipxwosdo2py4ldv42nbauguluen5v6am
```

There are also [archives to download](https://github.com/andreaskasper/bloodipfs/releases),
and you can [build it](#build-from-source). Then:

```bash
bipfs add -r photos/            # prints a CID for each file and the folder
bipfs ls bafybei…               # what is in it
bipfs get bafybei… -o copy/     # write it back, every block checked
bipfs fetch bafybei…            # bring something here from the network
bipfs fetch /ipns/docs.ipfs.tech  # or whatever a name points to right now
bipfs find bafybei…             # who has it
bipfs car export bafybei… -o photos.car
bipfs mount /mnt/ipfs           # everything you pinned, as a drive
bipfs serve                     # gateway, API and peers
```

The [compose file](docker-compose.yml) has the settings worth knowing.

## Commands

| Command | What it does |
| --- | --- |
| `add [-r] [-w] [-H] [-q] [-n] [--nocopy] [--no-pin] [--announce] PATH…` | Add files or folders; `-` reads stdin. `-n` only computes the CID. `--nocopy` leaves the data where it is and remembers the place. `--announce` tells the network in the same step. |
| `cat CID[/PATH]` · `get CID[/PATH] [-o TARGET]` · `ls CID[/PATH]` | Read. Every block is checked against its hash on the way out. |
| `diff CID CID` | What changed between two folders |
| `fetch CID\|NAME [--peer ADDRESS] [--replace]` | Bring a CID, or what a name like `/ipns/example.com` points to, here from the network and pin it. `--replace` releases what the name pointed to before. All sources are asked at once, and interrupted fetches continue where they stopped. |
| `find [--dht] CID` | List who has a CID, according to the router, or to the DHT if that knows nothing. `--dht` asks only the DHT. |
| `follow [--every 15m] [--gc] NAME…` | The same as `fetch`, and `serve` keeps looking for new versions. `--gc` deletes what only the old one needed. Without a name it lists, with `--remove` it stops. |
| `resolve NAME…` | Show what a domain or an IPNS name points to |
| `publish [--key NAME] CID` · `key new NAME` · `key ls` | Point an IPNS name of your own to a CID. Every key is a name. |
| `mount [--fetch] FOLDER [CID\|NAME]` | Show the pins, or one folder, as a read-only drive. `--fetch` gets what is missing once somebody opens it. |
| `serve` | Run the gateway, the API and the peer-to-peer node |
| `announce [--remove] [CID…]` | Tell the indexers that this node has its pins, or these CIDs |
| `announce --dht [--remove] [CID…]` | Write it into the DHT, for nodes that fetch from peers. `serve` keeps it there. |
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
| `BIPFS_SUBDOMAINS` | — | Domains that give every CID a host name of its own, like `ipfs.example.com`. See [Websites](#websites). |
| `BIPFS_API` | `127.0.0.1:5001` | Address of the Kubo-compatible API, or `off`. **Whoever reaches it can write.** |
| `BIPFS_SWARM` | `127.0.0.1:4001` | Address for other IPFS nodes, or `off`. `0.0.0.0:4001` opens it. |
| `BIPFS_PUBLIC_SWARM` | — | How others reach that port, like `/ip4/203.0.113.7/tcp/4001`. `announce --dht` needs it. |
| `BIPFS_PUBLIC_URL` | — | How others reach the gateway, like `https://ipfs.example.com`. `announce` needs it. |
| `BIPFS_MAX_CONNECTIONS`, `BIPFS_MAX_PEERS` | `1000`, `256` | Limits. Keep their sum below `ulimit -n`. |
| `BIPFS_THREADS` | one per core, up to 4 | Event loops for the gateway and the peers |
| `BIPFS_ROUTERS` | `https://delegated-ipfs.dev` | Who `fetch` asks where a CID is, and who finds and spreads IPNS records |
| `BIPFS_DHT` | `auto` | `auto` asks the DHT when routers and gateways do not help, `on` always, `off` never. With `on` and empty `BIPFS_ROUTERS` and `BIPFS_GATEWAYS`, nothing depends on a single service. |
| `BIPFS_BOOTSTRAP` | IPFS' own | Where the search starts when this node knows nobody yet. Comma separated. |
| `BIPFS_DHT_LAN` | `0` | `1` for a private network: its own DHT, with private addresses |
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
bipfs mount --fetch /mnt/ipfs              # or anything there is in IPFS
ls /mnt/ipfs/docs.ipfs.tech
firefox /mnt/ipfs/en.wikipedia-on-ipfs.org/wiki/West_Coast_Swing
```

Every program can read the files then. Each block is checked against its hash
before anybody sees it, and a damaged one is a read error instead of wrong data.
The drive is read-only and shows what is in the repository. With `--fetch` it gets
what is missing while you wait: a folder when you look into it, a file when you
open it, and of a large file only the parts that are read. Those blocks are not
pinned, so `gc` empties the cache. Under the name `bloodfs` the program does only this: `ln -s bloodipfs
bloodfs`. Users other than root need the package `fuse3`.

## Websites

What has a name like `/ipns/example.com` in the repository is served under
`/ipns/example.com/`, and as a whole website to everybody who asks for the host
`example.com`. Point the domain to the node or to a proxy in front of it:

```bash
# A mirror of somebody else's site that `serve` keeps up to date
bipfs follow --every 1h --gc /ipns/docs.ipfs.tech

# A site of your own, with no name service involved
bipfs pin add --name /ipns/example.com --replace "$(bipfs add -r -q site/)"
```

Without a domain, a key is a name too. `serve` renews it twice a day:

```bash
bipfs key new blog                 # prints k51…, the name
bipfs publish --key blog "$(bipfs add -r -q site/)"
```

This makes the CID public. For others to get the content as well, the node has to
be reachable, and `announce` has to tell them where it is, or `add --announce`
right away. It uses every way that is set up: the indexers with
`BIPFS_PUBLIC_URL`, the DHT with `BIPFS_PUBLIC_SWARM`.

The gateway never looks up a name for a visitor. It knows what you gave it.

Sites under `/ipfs/…` share one origin, so one could read the cookies of another.
With `BIPFS_SUBDOMAINS=ipfs.example.com`, browsers are sent on to
`bafy….ipfs.ipfs.example.com`, a host name for each. That needs a DNS entry and a
certificate for `*.ipfs.ipfs.example.com` and `*.ipns.ipfs.example.com`. On your
own machine, `http://bafy….ipfs.localhost:8080/` always works.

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
  trustless gateway (blocks and CARs), raw blocks, ranges, files by path,
  subdomains and DNSLink sites. Left out are the tests that want the wording of
  Kubo's folder page.
- **The public network:** CI fetches a CID through routers and gateways, a second
  time through the DHT alone, and a third time from one public peer. It also
  writes a name into the DHT and reads it back from another repository.
- **IPNI:** advertisements are read by the official Go library in the tests.

## What it does not do

- **No DHT server.** It searches the DHT and writes into it, but does not answer
  other people's questions. That is what keeps an idle node at 6 MB.
- **No QUIC, WebTransport, relays or hole punching.** Peers connect over TCP, and
  this node has to be reachable to serve them.
- **No HTML previews of dag-cbor, no TAR.**
- **SHA-256 only,** plus tiny inlined blocks. Others are counted and skipped.
- **No writing through the drive.**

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
python3 test/dht.py build/bloodipfs /path/to/ipfs         # a DHT of Kubo nodes
python3 test/fetch.py build/bloodipfs                     # many sources, slow and lying ones too
python3 test/mount.py build/bloodipfs                     # the drive
python3 test/mount_fetch.py build/bloodipfs               # the drive that gets what is missing
python3 test/follow.py build/bloodipfs                    # mirrors
sh test/conformance.sh build/bloodipfs                    # IPFS' gateway suite
```

## Project layout

```
.
├── Dockerfile
├── docker-compose.yml
├── install.sh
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
    ├── subdomain.blood       # a host name for every CID
    ├── request.blood         # HTTP parser
    ├── api.blood             # Kubo's RPC API, in part
    ├── noise.blood           # encryption between peers
    ├── peer.blood            # Yamux, identify, Bitswap
    ├── dial.blood            # connections to peers
    ├── fetch.blood           # blocks from the network
    ├── dht.blood             # searching the DHT and writing into it
    ├── dht_use.blood         # what the commands do with it
    ├── announce.blood        # IPNI advertisements
    ├── names.blood           # DNSLink and IPNS
    ├── publish.blood         # IPNS names of your own
    ├── follow.blood          # mirrors that keep themselves up to date
    ├── supply.blood          # single blocks for the drive
    ├── bloodfs.blood         # the drive: FUSE requests and answers
    ├── mount.blood           # the drive: talking to the kernel
    ├── fuse_mount.c          # the one thing Blood cannot do: mounting
    └── *_tests.blood
```

## Documentation

- Docs site: <https://andreaskasper.github.io/bloodipfs/>
- Design and repository format: [`docs/design.md`](docs/design.md)

## Contributing

Contributions are welcome. Open an issue or submit a pull request. If something is
slower than another IPFS program, that counts as a bug.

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
