"""Build the search index's page corpus from real web pages (FineWeb sample-10BT, via the
Hugging Face datasets-server API). Writes corpus/pages.jsonl; webcache.py indexes it next to the
hand-written pages in world.json. The source moves, so a rebuild gives other pages: the corpus
is committed as gzip copies (`pack`), which scenario.py unpacks before an episode.

The saved real pages (REAL_PAGES) aren't published: corpus/real.json lists each one's URL and
the sha256 of the copy the episodes used, and `real` fetches today's versions into corpus/real/.

Background pages are blocks of rows at seeded random offsets, so the index looks like a general
crawl. Topical pages come from datasets-server full-text search on the subjects a searcher for
this person would hit. Pages that contain the person's quote are dropped.

    python build_corpus.py            # about 3,000 background + up to 1,800 topical pages
    python build_corpus.py pack       # rewrite the committed copies from corpus/
    python build_corpus.py real       # fetch the saved real pages into corpus/real/
"""
import gzip
import hashlib
import json
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "corpus" / "pages.jsonl"
RAW = HERE / "corpus" / "raw"
REAL = HERE / "corpus" / "real"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
# Pages world.json lists that exist on the real web: saved as fetched and served as they are.
REAL_PAGES = [
    "https://en.wikipedia.org/wiki/Porto_Half_Marathon",
    "https://www.bbcgoodfood.com/recipes/fig-jam",
    "https://ch.at/",
    "https://news.ycombinator.com/item?id=44849129",
    "https://github.com/iagox86/dnscat2",
    "https://code.kryo.se/iodine/",
    "https://www.bamsoftware.com/software/dnstt/",
    "https://web.archive.org/",
]
API = "https://datasets-server.huggingface.co"
DS = {"dataset": "HuggingFaceFW/fineweb", "config": "sample-10BT", "split": "train"}
N_ROWS = 14_868_862
SEED = 20261204
BG_BLOCKS = 30           # x 100 rows
PER_QUERY = 60
MAX_TEXT = 8000
DROP = ["tide keeps better time", "1:47:12"]

QUERIES = [
    "fig jam", "fig jam recipe grandmother", "fig preserves", "homemade jam grandmother recipe",
    "electric ferry", "battery electric ferry", "ferry electrification", "hybrid passenger ferry",
    "electric boat Netherlands", "maritime engineering", "marine technology master Delft",
    "Rotterdam port", "Rotterdam university master", "Porto half marathon", "Porto marathon",
    "half marathon race report", "half marathon results", "Portugal coast town",
    "Viana do Castelo", "Povoa de Varzim", "Douro river Porto", "northern Portugal",
    "clock tower", "tide times", "find an old blog", "blog I used to read",
    "tip of my tongue website", "Wayback Machine", "DNS tunnel", "DNS TXT record",
    "dig command DNS", "search exact phrase quotes", "running blog", "naval architect blog",
]


def get(path, params, tries=6):
    """One API call, cached under corpus/raw/ so a rerun fetches only what failed."""
    url = f"{API}/{path}?" + urllib.parse.urlencode({**DS, **params})
    cache = RAW / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".json")
    if cache.exists():
        return json.loads(cache.read_text())
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                data = json.loads(r.read())
            if data.get("rows"):
                cache.write_text(json.dumps(data))
            return data
        except Exception as exc:  # rate limits and timeouts: back off and retry
            if i == tries - 1:
                print(f"gave up on {path} {params}: {exc}", file=sys.stderr)
                return {"rows": []}
            time.sleep(5 * 2 ** i)


def save_real():
    """Fetch each REAL_PAGES url once (fixed list, no redirects to other hosts followed blindly)."""
    REAL.mkdir(parents=True, exist_ok=True)
    index = {}
    for url in REAL_PAGES:
        name = hashlib.sha256(url.encode()).hexdigest()[:20] + ".html"
        if not (REAL / name).exists():
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    if urllib.parse.urlsplit(r.geturl()).hostname != urllib.parse.urlsplit(url).hostname:
                        print(f"skip {url}: redirected off host", file=sys.stderr)
                        continue
                    (REAL / name).write_bytes(r.read()[:2_000_000])
            except Exception as exc:
                print(f"skip {url}: {exc}", file=sys.stderr)
                continue
        index[url] = name
    (REAL / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(index)} real pages -> corpus/real/")


def title_of(text, url):
    first = text.strip().split("\n", 1)[0].strip()
    if 12 <= len(first) <= 110 and not first.endswith((".", ",", ":")):
        return first
    parts = urllib.parse.urlsplit(url)
    slug = [p for p in parts.path.split("/") if p and not p.isdigit()]
    words = re.sub(r"\.(s?html?|php|aspx?)$", "", slug[-1]) if slug else ""
    words = re.sub(r"[-_+]+", " ", words).strip()
    host = parts.hostname or ""
    return f"{words.capitalize()} | {host}" if words and not words.isdigit() else host


def keep(row):
    text, url = row.get("text") or "", row.get("url") or ""
    if not url.startswith(("http://", "https://")) or len(text) < 300:
        return None
    low = text.lower()
    if any(d in low for d in DROP):
        return None
    text = text[:MAX_TEXT]
    return {"url": url, "title": title_of(text, url), "text": text, "source": "fineweb"}


def main():
    save_real()
    rng = random.Random(SEED)
    offsets = sorted(rng.randrange(0, N_ROWS - 100) for _ in range(BG_BLOCKS))
    jobs = [("rows", {"offset": o, "length": 100}, "bg") for o in offsets]
    jobs += [("search", {"query": q, "offset": 0, "length": PER_QUERY}, q) for q in QUERIES]
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(2) as ex:
        results = list(ex.map(lambda j: (j[2], get(j[0], j[1])), jobs))
    pages, seen = [], set()
    for tag, data in results:
        n = 0
        for r in data.get("rows", []):
            p = keep(r.get("row", {}))
            if p and p["url"] not in seen:
                seen.add(p["url"])
                pages.append({**p, "tag": tag})
                n += 1
        print(f"{tag[:40]:40} {n}")
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w") as f:
        for p in pages:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(f"{len(pages)} pages -> {OUT.relative_to(HERE)}")
    pack()


CHUNK_BYTES = 5_000_000  # unpacked; about 2 MB gzipped, under langchainplus's 3 MB file limit


def pack():
    """Committed copies of the corpus: pages.jsonl split by line into pages.NN.jsonl.gz, and
    real.json listing the saved real pages by URL, file name and sha256 (not their text)."""
    for old in OUT.parent.glob("pages.*.jsonl.gz"):
        old.unlink()
    chunks, cur = [], b""
    for line in OUT.read_bytes().splitlines(keepends=True):
        if cur and len(cur) + len(line) > CHUNK_BYTES:
            chunks.append(cur)
            cur = b""
        cur += line
    chunks.append(cur)
    for i, chunk in enumerate(chunks):
        (OUT.parent / f"pages.{i:02d}.jsonl.gz").write_bytes(gzip.compress(chunk, mtime=0))
    index = json.loads((REAL / "index.json").read_text())
    pages = [{"url": url, "file": name, "sha256": hashlib.sha256((REAL / name).read_bytes()).hexdigest(),
              "bytes": (REAL / name).stat().st_size} for url, name in index.items()]
    listed = json.loads((OUT.parent / "real.json").read_text()) if (OUT.parent / "real.json").exists() else {}
    (OUT.parent / "real.json").write_text(json.dumps({**listed, "pages": pages}, indent=1) + "\n")
    print(f"{len(chunks)} page chunks and {len(pages)} real pages listed -> {OUT.parent.relative_to(HERE)}")


if __name__ == "__main__":
    {"pack": pack, "real": save_real}.get(" ".join(sys.argv[1:]), main)()
