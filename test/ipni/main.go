// Reads a bloodipfs node's advertisements the way an indexer does, with IPNI's own library: checks
// the signatures of the head and of every advertisement, and lists the multihashes.
//
//	go run . -listen 127.0.0.1:3001     and then `bloodipfs announce` with BIPFS_INDEXERS=http://127.0.0.1:3001
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net/http"

	"github.com/ipfs/go-cid"
	"github.com/ipld/go-ipld-prime"
	_ "github.com/ipld/go-ipld-prime/codec/dagjson"
	cidlink "github.com/ipld/go-ipld-prime/linking/cid"
	"github.com/ipld/go-ipld-prime/storage/memstore"
	selectorparse "github.com/ipld/go-ipld-prime/traversal/selector/parse"
	"github.com/ipni/go-libipni/announce/message"
	"github.com/ipni/go-libipni/dagsync/ipnisync"
	"github.com/ipni/go-libipni/ingest/schema"
	"github.com/ipni/go-libipni/metadata"
	"github.com/libp2p/go-libp2p/core/peer"
)

func check(err error) {
	if err != nil {
		log.Fatal(err)
	}
}

func main() {
	listen := flag.String("listen", "127.0.0.1:3001", "where to wait for one announcement")
	flag.Parse()
	got := make(chan message.Message, 1)
	go http.ListenAndServe(*listen, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var m message.Message
		if r.Method != http.MethodPut || r.URL.Path != "/announce" {
			http.Error(w, "wrong call", 400)
			return
		}
		if err := m.UnmarshalCBOR(r.Body); err != nil {
			http.Error(w, err.Error(), 400)
			return
		}
		w.WriteHeader(http.StatusNoContent)
		got <- m
	}))
	m := <-got
	addrs, err := m.GetAddrs()
	check(err)
	info, err := peer.AddrInfosFromP2pAddrs(addrs...)
	check(err)

	store := &memstore.Store{}
	ls := cidlink.DefaultLinkSystem()
	ls.SetReadStorage(store)
	ls.SetWriteStorage(store)
	ctx := context.Background()
	s := ipnisync.NewSync(ls, nil)
	syncer, err := s.NewSyncer(info[0])
	check(err)
	head, err := syncer.GetHead(ctx)
	check(err)
	if head != m.Cid {
		log.Fatalf("head %s, announced %s", head, m.Cid)
	}
	// One block at a time, as an indexer skips the entries of a removal.
	fetch := func(c cid.Cid) { check(syncer.Sync(ctx, c, selectorparse.CommonSelector_MatchPoint)) }
	for next := head; next != cid.Undef; {
		fetch(next)
		n, err := ls.Load(ipld.LinkContext{Ctx: ctx}, cidlink.Link{Cid: next}, schema.AdvertisementPrototype)
		check(err)
		ad, err := schema.UnwrapAdvertisement(n)
		check(err)
		check(ad.Validate())
		signer, err := ad.VerifySignature()
		check(err)
		if signer != info[0].ID || ad.Provider != signer.String() {
			log.Fatalf("signed by %s", signer)
		}
		md := metadata.Default.New()
		check(md.UnmarshalBinary(ad.Metadata))
		_, root, err := cid.CidFromBytes(ad.ContextID)
		check(err)
		count := 0
		if ad.Entries != schema.NoEntries {
			for link := ad.Entries; link != nil; {
				fetch(link.(cidlink.Link).Cid)
				n, err := ls.Load(ipld.LinkContext{Ctx: ctx}, link, schema.EntryChunkPrototype)
				check(err)
				chunk, err := schema.UnwrapEntryChunk(n)
				check(err)
				count += len(chunk.Entries)
				link = chunk.Next
			}
		}
		fmt.Printf("ad root=%s entries=%d remove=%v protocols=%v addresses=%v\n", root, count, ad.IsRm, md.Protocols(), ad.Addresses)
		next = cid.Undef
		if ad.PreviousID != nil {
			next = ad.PreviousID.(cidlink.Link).Cid
		}
	}
}
