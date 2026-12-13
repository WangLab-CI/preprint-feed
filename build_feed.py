"""Build a keyword-filtered preprint feed (Atom + a phone-friendly HTML page).

Sources: bioRxiv and medRxiv (their own API) and, optionally, the other preprint
servers indexed by Europe PMC. Settings live in config.toml. Standard library only.

    python build_feed.py            # writes docs/feed.xml, docs/<topic>.xml, docs/index.html
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs"
STATE = OUT / "items.json"
UA = {"User-Agent": "preprint-keyword-feed/1.0 (personal RSS)"}


# ---------- HTTP ----------

def get_json(url: str, tries: int = 4) -> dict:
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.load(r)
        except Exception as e:  # network blips and 5xx are common on both APIs
            if i == tries - 1:
                raise
            print(f"  retry {i + 1} after {e!r}", file=sys.stderr)
            time.sleep(5 * (i + 1))
    raise RuntimeError("unreachable")


# ---------- Sources ----------

def fetch_rxiv(server: str, start: dt.date, end: dt.date) -> list[dict]:
    items, cursor = [], 0
    while True:
        d = get_json(f"https://api.biorxiv.org/details/{server}/{start}/{end}/{cursor}")
        msg = d["messages"][0]
        batch = d.get("collection", [])
        for p in batch:
            items.append({
                "doi": p["doi"],
                "title": p["title"].strip(),
                "authors": p.get("authors", ""),
                "abstract": p.get("abstract", ""),
                "date": p["date"],
                "version": int(p.get("version") or 1),
                "source": "bioRxiv" if server == "biorxiv" else "medRxiv",
                "category": p.get("category", ""),
                "url": f"https://www.{server}.org/content/{p['doi']}v{p.get('version', 1)}",
            })
        total = int(msg.get("total", 0) or 0)
        cursor += len(batch)
        if not batch or cursor >= total:
            break
    print(f"{server}: {len(items)} papers {start}..{end}")
    return items


def fetch_europepmc(start: dt.date, end: dt.date) -> list[dict]:
    q = (f"SRC:PPR AND FIRST_PDATE:[{start} TO {end}] "
         'NOT PUBLISHER:"bioRxiv" NOT PUBLISHER:"medRxiv" NOT PUBLISHER:"arXiv"')
    items, mark = [], "*"
    while True:
        qs = urllib.parse.urlencode({"query": q, "format": "json", "resultType": "core",
                                     "pageSize": 1000, "cursorMark": mark})
        d = get_json(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?{qs}")
        batch = d.get("resultList", {}).get("result", [])
        for p in batch:
            doi = p.get("doi") or ""
            m = re.search(r"[.\-_/]v(\d+)$", doi)
            items.append({
                "doi": doi or p.get("id", ""),
                "title": re.sub(r"<[^>]+>", "", p.get("title", "")).strip(),
                "authors": p.get("authorString", ""),
                "abstract": re.sub(r"<[^>]+>", " ", p.get("abstractText", "")),
                "date": p.get("firstPublicationDate", str(end)),
                "version": int(m.group(1)) if m else 1,
                "source": (p.get("bookOrReportDetails") or {}).get("publisher", "Preprint"),
                "category": "",
                "url": f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/PPR/{p.get('id', '')}",
            })
        nxt = d.get("nextCursorMark")
        if not batch or not nxt or nxt == mark:
            break
        mark = nxt
    print(f"europepmc (other servers): {len(items)} papers {start}..{end}")
    return items


# ---------- Matching ----------

def term_regex(term: str) -> re.Pattern:
    s = re.escape(term.strip())
    s = s.replace(r"\*", r"\w*")
    s = re.sub(r"(\\ |\\-|-)+", r"[\\s\\-]+", s)  # space and hyphen are interchangeable
    return re.compile(r"(?<!\w)" + s + r"(?!\w)", re.I)


class Topic:
    def __init__(self, cfg: dict):
        self.name = cfg["name"]
        self.short = cfg.get("short", self.name)
        self.slug = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")
        self.kw = [(t, term_regex(t)) for t in cfg.get("keywords", [])]
        self.req = [term_regex(t) for t in cfg.get("require_any", [])]
        self.auth = [(t, term_regex(t)) for t in cfg.get("authors", [])]

    def score(self, p: dict) -> tuple[int, list[str]]:
        title, text = p["title"], p["title"] + " " + p["abstract"]
        hits, score = [], 0
        for t, rx in self.kw:
            n = len(rx.findall(p["abstract"]))
            in_title = bool(rx.search(title))
            if n or in_title:
                hits.append(t)
                # a title hit is strong; repeated mentions in the abstract mean it's the topic
                score += (3 if in_title else 0) + min(n, 3)
        for t, rx in self.auth:
            if rx.search(p["authors"]):
                hits.append(t)
                score += 5
        if hits and self.req and not self.auth and not any(rx.search(text) for rx in self.req):
            return 0, []
        return score, hits


# ---------- Output ----------

def esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def short_authors(a: str) -> str:
    sep = ";" if ";" in a else ","  # bioRxiv: "Smith, J.; Doe, A."  Europe PMC: "Smith J, Doe A"
    names = [n.strip().rstrip(".") for n in a.split(sep) if n.strip()]
    return f"{sep} ".join(names[:4]) + (" et al." if len(names) > 4 else "")


def atom(title: str, self_url: str, items: list[dict], cfg: dict) -> str:
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = ['<?xml version="1.0" encoding="utf-8"?>',
           '<feed xmlns="http://www.w3.org/2005/Atom">',
           f"<title>{esc(title)}</title>", f"<id>urn:preprint-feed:{esc(self_url)}</id>",
           f"<updated>{now}</updated>", f'<link rel="self" href="{esc(self_url)}"/>']
    for p in items:
        tag = f"[{p['topics_short'][0]}] " if cfg.get("tag_titles", True) else ""
        src = p["source"] + (f" · {p['category']}" if p["category"] else "")
        summary = (f"<p><b>{esc(' · '.join(p['topics']))}</b> — {esc(src)}</p>"
                   f"<p>{esc(short_authors(p['authors']))}</p>"
                   f"<p><i>Matched: {esc(', '.join(p['hits']))}</i></p>"
                   f"<p>{esc(p['abstract'])}</p>")
        out += ["<entry>",
                f"<title>{esc(tag + p['title'])}</title>",
                f"<id>{esc('https://doi.org/' + p['doi'])}</id>",
                f'<link href="{esc(p["url"])}"/>',
                f"<updated>{esc(p['date'])}T00:00:00Z</updated>",
                f"<published>{esc(p['date'])}T00:00:00Z</published>",
                f"<author><name>{esc(short_authors(p['authors']) or p['source'])}</name></author>",
                *[f'<category term="{esc(t)}"/>' for t in p["topics"]],
                f'<summary type="html">{esc(summary)}</summary>',
                "</entry>"]
    out.append("</feed>")
    return "\n".join(out) + "\n"


def page(title: str, items: list[dict], topics: list[Topic]) -> str:
    rows, last = [], None
    for p in items:
        if p["date"] != last:
            last = p["date"]
            rows.append(f"<h2>{esc(dt.date.fromisoformat(last[:10]).strftime('%A %d %B'))}</h2>")
        chips = "".join(f'<span class="chip">{esc(t)}</span>' for t in p["topics_short"])
        rows.append(
            f'<article data-t="{esc(" ".join(p["slugs"]))}"><a href="{esc(p["url"])}">{esc(p["title"])}</a>'
            f'<div class="meta">{chips} {esc(p["source"])} · {esc(short_authors(p["authors"]))}</div>'
            f"<details><summary>Abstract</summary><p>{esc(p['abstract'])}</p></details></article>")
    feeds = "".join(f'<a class="f" href="{t.slug}.xml">{esc(t.name)}</a>' for t in topics)
    filt = "".join(f'<button data-s="{t.slug}">{esc(t.short)}</button>' for t in topics)
    built = dt.datetime.now(dt.timezone.utc).strftime("%d %b %Y %H:%M UTC")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#111);--ink:light-dark(#1a1a1a,#eee);--mute:light-dark(#666,#aaa);--acc:#c8371e;--line:light-dark(#e5e5e5,#2a2a2a)}}
*{{box-sizing:border-box}}body{{margin:0 auto;max-width:760px;padding:16px;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}}
h1{{font-size:28px;margin:8px 0 4px}}h2{{font-size:15px;color:var(--acc);margin:28px 0 4px}}
article{{padding:12px 0;border-bottom:1px solid var(--line)}}article a{{color:inherit;font-weight:600;text-decoration:none}}
.meta{{color:var(--mute);font-size:13px;margin-top:4px}}.chip{{background:var(--acc);color:#fff;border-radius:4px;padding:1px 6px;margin-right:4px;font-size:12px}}
details{{font-size:14px;color:var(--mute)}}summary{{cursor:pointer;padding:6px 0}}
nav{{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}}button{{font:inherit;font-size:14px;min-height:40px;padding:0 12px;border:1px solid var(--line);background:none;color:inherit;border-radius:20px}}
button.on{{background:var(--acc);border-color:var(--acc);color:#fff}}.f{{color:var(--mute);font-size:13px;margin-right:10px}}footer{{margin:32px 0;color:var(--mute);font-size:13px}}
</style></head><body>
<h1>{esc(title)}</h1><div class="meta">{len(items)} preprints · updated {built}</div>
<nav><button data-s="" class="on">All</button>{filt}</nav>
{''.join(rows) or '<p>No matching preprints yet.</p>'}
<footer>Feeds: <a class="f" href="feed.xml">All topics</a>{feeds}</footer>
<script>{{const b=document.querySelectorAll('nav button');b.forEach(x=>x.onclick=()=>{{b.forEach(y=>y.classList.toggle('on',y===x));const s=x.dataset.s;document.querySelectorAll('article').forEach(a=>a.hidden=!!s&&!a.dataset.t.split(' ').includes(s))}})}}</script>
</body></html>
"""


# ---------- Main ----------

def main() -> None:
    cfg_all = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    cfg = cfg_all.get("feed", {})
    topics = [Topic(t) for t in cfg_all.get("topic", [])]
    exclude = [term_regex(t) for t in cfg.get("exclude", cfg_all.get("exclude", []))]
    min_score = int(cfg.get("min_score", 2))
    base = (sys.argv[1] if len(sys.argv) > 1 else cfg.get("base_url", "")).rstrip("/")

    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=int(cfg.get("fetch_days", 3)))
    papers: list[dict] = []
    for server in ("biorxiv", "medrxiv"):
        if cfg.get(server, True):
            try:
                papers += fetch_rxiv(server, start, today)
            except Exception as e:
                print(f"WARNING {server} failed: {e!r}", file=sys.stderr)
    if cfg.get("europepmc", True):
        try:
            papers += fetch_europepmc(start, today)
        except Exception as e:
            print(f"WARNING europepmc failed: {e!r}", file=sys.stderr)

    # Previously matched papers stay for keep_days; they are re-scored every run,
    # so editing config.toml takes effect on the whole feed straight away.
    old = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else []
    scanned = len(papers)
    seen = {p["doi"].lower() for p in papers}
    papers += [p for p in old if p["doi"].lower() not in seen]
    found: dict[str, dict] = {}

    for p in papers:
        if not cfg.get("include_revisions", False) and p["version"] > 1:
            continue
        text = p["title"] + " " + p["abstract"]
        if any(rx.search(text) for rx in exclude):
            continue
        scored = [(t, *t.score(p)) for t in topics]
        scored = [(t, s, h) for t, s, h in scored if s >= min_score]
        if not scored:
            continue
        scored.sort(key=lambda x: -x[1])
        p = {**p, "topics": [t.name for t, _, _ in scored], "topics_short": [t.short for t, _, _ in scored],
             "slugs": [t.slug for t, _, _ in scored], "score": sum(s for _, s, _ in scored),
             "hits": sorted({h for _, _, hs in scored for h in hs})}
        found[p["doi"].lower()] = p

    cutoff = str(today - dt.timedelta(days=int(cfg.get("keep_days", 7))))
    items = [p for p in found.values() if p["date"][:10] >= cutoff]
    items.sort(key=lambda p: (p["date"][:10], p["score"]), reverse=True)
    items = items[: int(cfg.get("max_items", 400))]

    OUT.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(items, ensure_ascii=False, indent=0), encoding="utf-8")
    title = cfg.get("title", "Daily preprints")
    (OUT / "feed.xml").write_text(atom(title, f"{base}/feed.xml", items, cfg), encoding="utf-8")
    for t in topics:
        sub = [p for p in items if t.slug in p["slugs"]]
        (OUT / f"{t.slug}.xml").write_text(atom(f"{title}: {t.name}", f"{base}/{t.slug}.xml", sub, cfg),
                                           encoding="utf-8")
        print(f"  {t.name}: {len(sub)}")
    (OUT / "index.html").write_text(page(title, items, topics), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"feed: {len(items)} matching preprints (scanned {scanned} new + {len(papers) - scanned} kept)")


if __name__ == "__main__":
    main()
