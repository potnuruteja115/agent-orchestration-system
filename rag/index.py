"""Local document ingestion and retrieval. The evaluation never reads runtime files."""

import json
import re
import threading
from collections import Counter
from hashlib import sha256

import numpy as np
from pypdf import PdfReader
from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize
from threadpoolctl import threadpool_limits

from settings import DOCS, ROOT

STOP = set(
    """a an and are as at be by can could did do does for from give has have
how i if in into is it its may me my of on or our please should tell that the their
there these this to us use using was we what when where which who why will with
would you your explain find about many describe python function module method""".split()
)
ALIASES = {
    "due": "deadline",
    "submission": "submit",
    "duration": "long",
    "lasts": "long",
    "timing": "time",
    "timings": "time",
    "maximum": "max",
    "biggest": "largest",
    "pupils": "students",
    "people": "students",
    "turn": "transform",
    "lends": "borrow",
    "days": "day",
    "marks": "mark",
    "members": "students",
    "member": "student",
    "registration": "register",
    "assessment": "evaluation",
    "grading": "marking",
    "length": "long",
}


def terms(text):
    words = re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
    out = []
    for w in words:
        if w in STOP:
            continue
        w = ALIASES.get(w, w)
        if (
            len(w) > 4
            and w.endswith("s")
            and not w.endswith(("ss", "is", "us", "ics", "ous"))
        ):
            w = w[:-1]
        out.append(w)
    return out


def documents(include_user):
    for filename in ("handbook", "python_docs"):
        for d in json.loads(
            (ROOT / "data" / (filename + ".json")).read_text(encoding="utf8")
        ):
            yield {"source": "Fictional campus handbook", "url": "", **d}
    if not include_user:
        return
    for path in sorted(DOCS.iterdir()):
        if path.is_symlink() or not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in {".md", ".txt", ".pdf"}:
            continue
        if path.stat().st_size > 10_000_000:
            raise ValueError("Files must be under 10 MB each.")
        if suffix == ".pdf":
            pages = [
                (p.extract_text() or "").strip() for p in PdfReader(str(path)).pages
            ]
            text = "\n".join(
                f"# Page {i}\n{page}" for i, page in enumerate(pages, 1) if page
            )
        else:
            text = path.read_text(encoding="utf-8-sig")
        if not text.strip():
            raise ValueError(
                "An input file has no readable text. Scans need OCR first."
            )
        if len(text) > 500_000:
            raise ValueError("Use shorter input files, up to 500,000 characters each.")
        yield dict(title=path.name, source="Local document", url="", text=text)


def chunks(doc, size=115, overlap=22):
    """Keep section boundaries. Each ID depends on the text as well as the source."""
    parts = re.split(r"(?m)^#{1,6}[ \t]+([^\n]+)\n?", doc["text"])
    heading = "Overview"
    for n, body in enumerate(parts):
        if n % 2:
            heading = body.strip()
            continue
        words = body.split()
        for start in range(0, len(words), size - overlap):
            text = " ".join(words[start : start + size])
            key = "|".join(
                [doc["source"], doc["title"], heading, str(n), str(start), text]
            )
            yield {
                **doc,
                "section": heading,
                "offset": start,
                "text": text,
                "id": sha256(key.encode()).hexdigest()[:16],
            }
            if start + size >= len(words):
                break


def lines(text):
    return [s for s in re.split(r"(?<=[.!?])\s+|(?=>>> )", text) if s.strip()]


class Index:
    def __init__(self, include_user=True):
        docs = list(documents(include_user))
        self.count = len(docs)
        self.rows = [c for d in docs for c in chunks(d)]
        self.by_id = {r["id"]: r for r in self.rows}
        self.headers = [r["title"] + " " + r["section"] for r in self.rows]
        texts = [h + " " + h + " " + r["text"] for h, r in zip(self.headers, self.rows)]
        self.tokens = [set(terms(t)) for t in texts]
        self.freq = Counter(w for row in self.tokens for w in row)
        self.bm25 = BM25Okapi([terms(t) for t in texts])
        # Latent semantic analysis learns dense vectors from this collection without a model download.
        self.tfidf = TfidfVectorizer(
            tokenizer=terms, token_pattern=None, lowercase=False, sublinear_tf=True
        )
        self.svd = TruncatedSVD(n_components=96, random_state=7)
        with threadpool_limits(limits=1):
            vecs = normalize(self.svd.fit_transform(self.tfidf.fit_transform(texts)))
        self.db = QdrantClient(":memory:", force_disable_check_same_thread=True)
        self.db.create_collection(
            "docs",
            vectors_config=models.VectorParams(
                size=vecs.shape[1], distance=models.Distance.COSINE
            ),
        )
        self.db.upload_collection(
            "docs", vectors=vecs, ids=list(range(len(vecs))), wait=True
        )
        self.lock = threading.Lock()

    def search(self, query, mode="hybrid", k=3):
        q = terms(query)
        if not q:
            return []
        vec = self.svd.transform(self.tfidf.transform([query]))[0]
        dense = []
        if np.linalg.norm(vec) > 1e-10:
            with self.lock:
                result = self.db.query_points(
                    "docs", query=vec.tolist(), limit=45
                ).points
            dense = [p.id for p in result if p.score > 0]
        scores = self.bm25.get_scores(q)
        sparse = [
            int(i) for i in np.argsort(-scores, kind="stable")[:45] if scores[i] > 0
        ]
        # RRF combines ranks, so scores on different scales do not have to match.
        lists = {"dense": [dense], "keyword": [sparse], "hybrid": [sparse, dense]}[mode]
        fusion = Counter()
        for ordering in lists:
            for n, i in enumerate(ordering, 1):
                fusion[i] += 1 / (60 + n)
        ids = [i for i, _ in fusion.most_common(32)]
        unique = set(q)

        def coverage(words):
            return len(unique & set(words)) / len(unique)

        def rerank(i):
            r = self.rows[i]
            title = set(terms(r["title"]))
            exact = bool(
                re.search(r"(?<!\w)" + re.escape(r["title"]) + r"(?!\w)", query, re.I)
            ) and ("." in r["title"] or r["title"].lower() == query.lower().strip())
            best = max((coverage(terms(s)) for s in lines(r["text"])), default=0)
            return (
                0.20 * fusion[i] * 30
                + 0.32 * coverage(self.tokens[i])
                + 0.22 * coverage(terms(self.headers[i]))
                + 0.18 * best
                + 0.08 * len(title & unique) / max(1, len(title))
                + (0.37 if r["offset"] == 0 else 0.12) * exact
            )

        if mode == "hybrid":
            ids.sort(key=rerank, reverse=True)
        hits = []
        for i in ids[:k]:
            r = self.rows[i]
            found = unique & self.tokens[i]
            matched = coverage(found)
            # Refuse weak lexical support even when a vector neighbour exists.
            strong = matched >= 0.50 and (
                len(found) >= 2
                or any(w in terms(self.headers[i]) or self.freq[w] <= 12 for w in found)
            )
            hits.append(
                {
                    **r,
                    "score": round(
                        float(rerank(i) if mode == "hybrid" else fusion[i]), 5
                    ),
                    "coverage": round(matched, 3),
                    "supported": strong,
                    "dense_rank": dense.index(i) + 1 if i in dense else None,
                    "keyword_rank": sparse.index(i) + 1 if i in sparse else None,
                }
            )
        return hits

    def evidence(self, query, mode="hybrid"):
        hits = self.search(query, mode, 5)
        if not hits or not hits[0]["supported"]:
            return [], hits
        row = hits[0]
        q = set(terms(query))
        sentences = lines(row["text"])

        def score(i):
            return (
                len(q & set(terms(sentences[i]))) / max(1, len(q))
                + 0.15 / (i + 1)
                - 0.6 * sentences[i].startswith(">>>")
            )

        best = max(range(len(sentences)), key=score)
        # A short neighbouring sentence retains context for follow-up details.
        start = best - 1 if best and len(sentences[best]) < 110 else best
        end = best + 1
        if (
            best == 0
            and len(sentences) > 1
            and len(sentences[0]) < 150
            and not sentences[1].startswith(">>>")
        ):
            end = 2
        quote = " ".join(sentences[start:end])
        if len(quote) > 600:
            quote = quote[:600].rsplit(" ", 1)[0]
        return self.verify([{"id": row["id"], "quote": quote}], hits), hits

    def verify(self, claims, hits):
        allowed = {r["id"] for r in hits if r.get("supported")}
        valid = []
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            cid = claim.get("id")
            quote = claim.get("quote")
            if (
                not isinstance(cid, str)
                or cid not in allowed
                or not isinstance(quote, str)
            ):
                continue
            if len(quote.strip()) >= 5 and quote in self.by_id[cid]["text"]:
                valid.append(
                    {"id": cid, "quote": quote, "title": self.by_id[cid]["title"]}
                )
        return valid
