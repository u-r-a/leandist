#!/usr/bin/env python3
"""PhysLean premise search (BM25). Usage: python3 retrieve.py "query text" [k]
Prints top-k matching library declarations, one per line: name : signature
"""
import hashlib
import sys, pickle
from pathlib import Path
import bm25s

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "benchmark" / "physlean_corpus.tsv"
cache_dir = ROOT / "work"
cache_dir.mkdir(exist_ok=True)
corpus_digest = hashlib.sha256(CORPUS.read_bytes()).hexdigest()[:16]
CACHE = cache_dir / f"physlean_bm25_{corpus_digest}.pkl"

AUTOGEN = (".noConfusion", ".noConfusionType", ".sizeOf_spec", ".congr_simp", ".inj", ".injEq",
           ".casesOn", ".rec", ".recOn", ".brecOn", ".below", ".ndrec", ".ibelow",
           ".eq_def", ".eq_1", ".match_1", ".proof_1")
names, docs = [], []
for l in CORPUS.open():
    p = l.rstrip("\n").split("\t")
    if len(p) < 4:
        continue
    if any(p[0].endswith(s) or (s + "_") in p[0] for s in AUTOGEN):
        continue
    names.append(p[0])
    docs.append(f"{p[0]} : {p[3]}")

if CACHE.exists():
    R = pickle.load(open(CACHE, "rb"))
else:
    R = bm25s.BM25()
    R.index(bm25s.tokenize(docs, show_progress=False), show_progress=False)
    pickle.dump(R, open(CACHE, "wb"))

import base64
argv = list(sys.argv[1:])
exclude = None
if "--exclude-b64" in argv:
    j = argv.index("--exclude-b64")
    exclude = base64.b64decode(argv[j + 1]).decode()
    del argv[j:j + 2]
query = argv[0]
k = int(argv[1]) if len(argv) > 1 else 10
res, _ = R.retrieve(bm25s.tokenize([query], show_progress=False), k=min(k + 5, len(docs)), show_progress=False)
shown = 0
for i in res[0]:
    if exclude and names[i] == exclude:
        continue
    print(docs[i][:400])
    shown += 1
    if shown >= k:
        break
