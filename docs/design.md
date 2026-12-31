# Design

What is decided, and why. The code is the reference for everything else.

## Goals

1. **The same CIDs as Kubo.** Everything follows the profile `unixfs-v1-2025`
   (IPIP-499): CIDv1, SHA-256, raw leaves of 1 MiB, 1,024 links per node, balanced
   trees, and folders that become a HAMT of 256 slots once their block would exceed
   256 KiB. There are no switches for other parameters, because every switch is a
   way to get a different CID for the same file.
2. **Nothing leaves the machine by accident.** `add` never talks to the network,
   `serve` listens on `127.0.0.1`, and `announce` is a command of its own.
3. **Trust nobody.** Every block from outside is hashed before it is stored.
4. **Fast because of less work,** not because of clever work.

## Repository

```
~/.bloodipfs/
├── state          # what counts, a few lines of text
├── index.N        # sorted entries of 52 bytes: SHA-256, offset, pack, lengths
├── packs/         # blocks, one after the other, up to 1 GiB per file
├── pins           # one line per root: CID and name
├── identity       # the Ed25519 seed of this node, mode 0600
├── keys/          # more keys, each of which is an IPNS name
├── ipns/          # what they point to, sequence number and time
└── ipni/          # advertisements, once something was announced
```

A record in a pack is a header of 48 bytes and the block:

| Offset | Bytes | |
| ---: | ---: | --- |
| 0 | 4 | `BPK1` |
| 4 | 4 | kind: 0 the block itself, 1 a place in a file elsewhere (`--nocopy`) |
| 8 | 4 | length of the block |
| 12 | 4 | length of the body |
| 16 | 32 | SHA-256 of the block |

Numbers are little-endian. Packs hold blocks by hash, not by CID, so a block that
goes by several codecs is stored once.

**Committing.** A writer appends to the last pack, syncs it, and then replaces
`state`, which names every pack and how much of it counts. A crash at any point
leaves the old state in force, and whatever lies behind the committed end is
overwritten next time. Blocks newer than the index are found by reading the
headers of the last pack. From 4,096 such blocks on, or an eighth of the index,
they are merged into a new index file.

**One writer, any number of readers.** Writers take a lock file. Readers never
wait: they look at `state` again and take over what changed. A running node sees
new files within a quarter of a second, without being told.

**Cleaning up** copies what is still needed out of packs with garbage into new
packs and leaves the others alone. The old files are deleted once the new state is
in force; a node that still sends from one keeps its descriptor until it is done.

## Reading and writing files

Adding a file runs in rounds over a fixed set of buffers: read chunks on all
cores, hash them, claim room in a pack, write them there. Small files go through
the same rounds together, so a folder of 50,000 files is not 50,000 round trips.

Whatever the command line reads, it hashes again. The gateway does not: `sendfile`
moves blocks from a pack to the socket without the program ever seeing them.
`verify` checks the whole repository, and clients of a trustless gateway check
blocks anyway.

## The node

One event loop per core, up to four, each with a poller and its own view of the
repository. All of them accept from the same socket, so the one that is free first
takes the next connection. They accept browsers and peers alike. The API has its
own thread, because it waits for slow clients and disks, and so has the renewal of
published names. The protocol code for peers
(`peer.blood`, `noise.blood`) does no I/O: bytes go in and bytes come out, which
keeps it testable without a network.

From the outside in, a peer connection is TCP, Noise XX, Yamux, and then identify,
ping or Bitswap 1.2 per stream.

## The network

**Finding.** `fetch` asks a delegated router (`/routing/v1`) who has a CID. It
prefers providers that speak HTTP, then peers over Bitswap, then the gateways in
`BIPFS_GATEWAYS`. From a stranger's answer it only uses names over HTTPS and
public addresses, so that nobody can point this node at machines in its own
network.

**Sharing the work.** Blocks that are missing hang on a board. Every source has a
worker that takes from it, starting with four at a time and doubling as long as the
source keeps up. So nobody has to measure who is fast: the fast ones come back
sooner. A block that is on its way for more than three seconds is given to a second
source, and at the start, when everything waits for one block, after 0.3. Whoever fails four times in a row, or lies, gets nothing more for a while.

**Being found.** `announce` writes a chain of signed advertisements that indexers
such as cid.contact read from the gateway. This needs no constant renewal: an
advertisement stays valid until it is withdrawn. Nodes that look in the DHT do not
see it, which is what `announce --dht` is for.

## Names

A CID never changes what it stands for, so something has to. `names.blood` reads
two kinds of pointers: a TXT record of a domain (DNSLink), looked up over HTTPS,
and an IPNS record from a delegated router. The second one is signed by the key it
is named after, and signature, key and date are checked here. Only version 2
signatures count. The first one is as trustworthy as the resolver.

Names are looked up when somebody types `resolve` or `fetch`. The result is a pin
that carries the name, and the gateway only knows these. That way no visitor can
make the node ask or load anything, a site keeps working while its name service is
down, and it changes when its owner says so.

Publishing is the same thing backwards: `publish` signs a record and hands it to a
delegated router, which passes it on. Records count for seven days and are renewed
every twelve hours, because the network itself forgets them after two days. Before
the first one the router is asked for the last sequence number, so that a key that
came from a backup does not start below what the network knows.

A host with a name has its address for itself: no `/metrics`, no `/ipfs/`. Foreign
content on the same origin could read what a site stores in the browser.

## The drive

`bloodfs.blood` speaks the kernel's FUSE protocol without a library. Like the peers'
half of the node it does no I/O with the kernel itself: a request goes in as bytes,
the answer comes out, and a test can feed it noise. Inodes belong to a parent and a
name, not to a CID, because a kernel does not like a folder with two parents. What
a CID stands for never changes, so the kernel may cache it for a day. The root with
the pins is the exception and counts for a second.

The last 32 blocks that were read stay in memory, checked. Reads arrive in pieces
of 128 KiB, and hashing 1 MiB for each of them would be a waste.

Mounting needs a system call that only root may make, or `fusermount3`, which hands
over a descriptor through a socket. That part is C.

## The DHT, as a guest

A full member of the DHT keeps hundreds of connections open and answers strangers
all day. That is most of the traffic, the memory and the code of a full node. The
other half, asking and writing, needs none of it, and that half is in `dht.blood`.

A search is one thread with one poller. It asks up to 24 nodes at the same time,
always those closest to the key, and stops when the 20 closest have answered. Many
addresses in the DHT are dead, so nobody waits: a node that has not answered after
1.5 seconds counts as absent as long as others stand in, and its answer still
counts if it comes. A search for providers ends earlier, 1.5 seconds after the
first one was found. IPNS records are collected from several nodes, and the one
with the highest sequence number and a valid signature wins.

Up to 300 of the nodes it met are written to `dht/nodes` in the repository. The next
command starts from them, which saves a few steps and the bootstrap nodes.

What `announce --dht` wrote is listed in `dht/announced`. A running node repeats it
every 20 hours, as the network forgets after 48. Only what was named is announced,
not the blocks below it: whoever fetches the root asks the same peer for the rest.

By default the DHT is the second choice. One HTTPS request is quicker and tells
fewer strangers what somebody is looking for.

## Cryptography

TLS is AWS-LC. Between peers, X25519, ChaCha20-Poly1305, Ed25519 and SHA-256 come
from Blood's standard library, which calls them unaudited. The Noise handshake on
top is part of this repository and was tested against go-libp2p. What travels
there is public by design: blocks for anybody who knows their CID. The worst case
is an observer who sees which ones.

## The drive that waits

`mount --fetch` answers the kernel from one thread and gets blocks in another. A
request that lacks a block is parked, and the block goes on a list. Everything else
is answered in the meantime, so one slow file does not stop the drive. When the
block arrives, the parked request is tried again, and may find that it lacks the
next one. An interrupted program takes its request back.

The size of a raw file stands in its folder, so `ls -l` needs none of the files.
Whoever reads a file in order gets the next 16 MiB in advance; a jump gets only the
blocks it lands on.

Whoever has the root of a site often lacks what lies deeper. Of the English
Wikipedia, dozens of nodes have the start page, but a single article may be with two
others. So the drive asks the providers of the root first. If a block does not come
within a second, or all of them say no, the routers are asked who has that very
block, and then the DHT. New sources join the ones that are connected. After two
refusals, a block counts as rare, and everybody else is asked at the same time.
`fetch` does the same. If nothing at all arrives for 30 seconds after that, the program that
waits gets a read error.

The workers are those of `fetch`. They hang up ten seconds after
the last wish, and an idle drive has no connections.

## Sending without moving

`Bytes.consume` in Blood's standard library moves what is left to the front of the
buffer. With a megabyte waiting for a socket that takes 64 KiB at a time, that was
most of the work in 0.4.0. `queue.blood` remembers a position instead. Large blocks
are read from their pack into the stream's queue and encrypted from there into the
socket's queue, and nothing else touches them.
