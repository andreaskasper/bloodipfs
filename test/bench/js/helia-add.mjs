// Imports a file or a folder into a Helia repository on disk, with the same settings as
// `bloodipfs add` and Kubo's unixfs-v1-2025 profile, so that the CIDs can be compared.
//   npm install helia @helia/unixfs blockstore-fs && node helia-add.mjs REPO PATH
import { createReadStream } from 'node:fs'
import { unixfs, globSource } from '@helia/unixfs'
import { FsBlockstore } from 'blockstore-fs'
import { fixedSize } from 'ipfs-unixfs-importer/chunker'
import { balanced } from 'ipfs-unixfs-importer/layout'
import { stat } from 'node:fs/promises'

const [repo, path] = process.argv.slice(2)
const blockstore = new FsBlockstore(repo)
await blockstore.open()
const fs = unixfs({ blockstore })
const options = { cidVersion: 1, rawLeaves: true, chunker: fixedSize({ chunkSize: 1048576 }), layout: balanced({ maxChildrenPerNode: 1024 }) }
let last
if ((await stat(path)).isDirectory()) {
  for await (const e of fs.addAll(globSource(path, '**/*'), { ...options, wrapWithDirectory: true })) last = e.cid
} else last = await fs.addByteStream(createReadStream(path, { highWaterMark: 1 << 20 }), options)
console.log(String(last))
await blockstore.close()
