This is a Blood package; the code is in `src/`. Run `blood guide` for the language and `blood guide std` for signatures.
After edits run `blood check`, `blood lint` and `blood test` in `src/`, then `python3 test/e2e.py build/bloodipfs` from the root.
CIDs must stay identical to Kubo's: run `python3 test/kubo.py build/bloodipfs /path/to/ipfs` after touching `import.blood`, `node.blood` or `car.blood`, and `test/fetch.py` after `fetch.blood`, `test/mount.py` and `test/mount_fetch.py` after `bloodfs.blood`, `mount.blood` or `supply.blood`, `test/follow.py` after `follow.blood`, and `test/peers.py` after `noise.blood`, `peer.blood` or `dial.blood`, and `test/dht.py` after `dht.blood` or `dht_use.blood`.
`sh test/conformance.sh build/bloodipfs` runs IPFS' own gateway suite. `docs/design.md` explains the repository format and why things are the way they are.
Nothing may reach the network unless the user asks for it: `add` stays local without `--announce`, `serve` listens on 127.0.0.1, `announce`, `publish`, `follow` and `mount --fetch` have to be asked for.
A release is a tag `vX.Y.Z` that matches `VERSION` in `main.blood` and `package.blood`, with notes in `docs/releases/X.Y.Z.md`.
