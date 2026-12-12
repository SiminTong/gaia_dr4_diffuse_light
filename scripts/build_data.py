#!/usr/bin/env python3
"""
Build the data behind the Gaia DR4 diffuse-light atlas.

Steps
  1. Read data/sources.csv (Gaia source_id, ra, dec, parallax, G, RUWE, SIMBAD main_id/otype).
  2. Scan images/ (any sub-folder) for the Gaia quick-look PNGs and match each one to a
     source. File names look like  SrcId<source_id><more digits>.png ; the longest
     source_id from the CSV that starts the digit run is taken as the match.
  3. Flag protoplanetary-disk (PPD) hosts from their SIMBAD object type in the CSV.
  4. For each disk host, turn the SIMBAD main_id into the common name(s) used in papers
     ("V* TW Hya" -> "TW Hya", "TW Hydrae") and search arXiv titles and abstracts,
     2011-2026. Each hit is checked: the name must really appear in its title or abstract.
  5. Attach the diskatlas name (github.com/SiminTong/diskatlas) of each source that is also
     in that atlas, from data/diskatlas_names.csv (display + search only; arXiv names unchanged).
  6. Write data/sources.json, data/images.json and data/papers.json for the web page.

arXiv answers are kept in .cache/arxiv.json and data/papers.json; --refresh searches again.
arXiv asks for at most one request every 3 seconds, so the first full run takes a while.

Usage
  python scripts/build_data.py              # images + arXiv search (needs internet)
  python scripts/build_data.py --offline    # images + classification only
  python scripts/build_data.py --only "TW Hya"   # search just the matching disk host(s)
"""
import argparse, csv, json, re, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARXIV_API = "https://export.arxiv.org/api/query"
YEAR_MIN, YEAR_MAX = 2011, 2026
PAGE = 200                 # results per arXiv request
MAX_RESULTS = 1200         # per target, plenty even for TW Hya or HD 100546
CACHE = ROOT / ".cache" / "arxiv.json"
UA = "gaia-dr4-diffuse-light-atlas/1.0 (https://github.com/SiminTong/gaia_dr4_diffuse_light)"

# SIMBAD object types (CSV column otype) counted as protoplanetary-disk hosts
PPD_OTYPES = {
    "TT*": "T Tauri star",
    "TT?": "T Tauri candidate",
    "Or*": "Young stellar object / Orion variable",
    "Ae*": "Herbig Ae/Be star",
    "Y*O": "Young stellar object",
    "Y*?": "Young stellar object candidate",
}
# Hand overrides by SIMBAD main_id (edit freely)
FORCE_PPD = {
    "HD 100546": "Herbig Be star with a well-studied protoplanetary disk (SIMBAD otype Be*)",
}
FORCE_NOT_PPD = {
    "HD 111520": "Edge-on debris disk (SIMBAD otype Or*)",
}
DEBRIS = {
    "HD 111520": "Edge-on debris disk",
    "HD 32297": "Edge-on debris disk",
    "HD 129590": "Debris disk",
    "HD 146897": "Debris disk",
}
# Extra names papers use for a target (by SIMBAD main_id). Add to these freely.
ALIASES = {
    "HD 135344B": ["SAO 206462"],
    "* tet02 Ori C": ["theta2 Ori C", "theta2 Orionis C"],
    "EM* MWC 349A": ["MWC 349"],
    "EM* SR 21A": ["SR 21"],
    "V* S CrA B": ["S CrA"],
    "V* UX Tau A": ["UX Tau"],
    "[FLG2003] eps Cha 7": ["eps Cha 7"],
}
# Names searched instead of the automatic ones; [] = no usable common name, not searched
OVERRIDE = {
    "[M81] I-497": [],          # "I-497" alone would match unrelated papers (e.g. on M81)
}
# Constellation abbreviations -> genitive, so "TW Hya" is also searched as "TW Hydrae"
GENITIVE = {
    "And": "Andromedae", "Aql": "Aquilae", "Ara": "Arae", "Aur": "Aurigae", "Car": "Carinae",
    "Cas": "Cassiopeiae", "Cen": "Centauri", "Cep": "Cephei", "Cha": "Chamaeleontis",
    "CMa": "Canis Majoris", "CMi": "Canis Minoris", "CrA": "Coronae Australis",
    "Cyg": "Cygni", "Hya": "Hydrae", "Lac": "Lacertae", "Lup": "Lupi", "Mon": "Monocerotis",
    "Mus": "Muscae", "Nor": "Normae", "Oph": "Ophiuchi", "Ori": "Orionis", "Per": "Persei",
    "Pup": "Puppis", "Pyx": "Pyxidis", "Sco": "Scorpii", "Sct": "Scuti", "Ser": "Serpentis",
    "Sge": "Sagittae", "Sgr": "Sagittarii", "Tau": "Tauri", "Tel": "Telescopii", "Vel": "Velorum",
    "Vul": "Vulpeculae",
}
GREEK = {"tet": "theta", "eps": "epsilon", "alf": "alpha", "bet": "beta", "gam": "gamma",
         "del": "delta", "zet": "zeta", "eta": "eta", "iot": "iota", "kap": "kappa",
         "lam": "lambda", "sig": "sigma", "rho": "rho", "ome": "omega", "mu.": "mu", "nu.": "nu"}
DISK_WORDS = re.compile(r"\b(proto-?planetary|disk|disc|transition(al)? disk|accretion|"
                        r"circumstellar|dust (ring|gap)|spiral)", re.I)
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


def norm(s):
    return re.sub(r"\s+", " ", (s or "").strip())


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- images
def match_source(name, ids_by_len):
    """Return the source_id that starts a digit run in `name` (longest match wins)."""
    for run in re.findall(r"\d+", name):
        for n in ids_by_len:                     # lengths, longest first
            if len(run) >= n and run[:n] in ids_by_len[n]:
                return run[:n]
    return None


def scan_images(ids):
    ids_by_len = {}
    for i in ids:
        ids_by_len.setdefault(len(i), set()).add(i)
    ids_by_len = dict(sorted(ids_by_len.items(), reverse=True))
    images, unmatched = {}, []
    img_root = ROOT / "images"
    if not img_root.exists():
        return images, unmatched
    for p in sorted(img_root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMG_EXT:
            continue
        sid = match_source(p.name, ids_by_len)
        rel = p.relative_to(ROOT).as_posix()
        if sid:
            images.setdefault(sid, []).append(rel)
        else:
            unmatched.append(rel)
    return images, unmatched


# ----------------------------------------------------------------------------- names
def common_names(main_id):
    """SIMBAD main_id -> list of names as written in papers (first = display name)."""
    mid = norm(main_id)
    if mid in OVERRIDE:
        return list(OVERRIDE[mid])
    n = re.sub(r"^(V\*|EM\*|\*|Cl\*|NAME)\s+", "", mid)
    n = re.sub(r"^\[[^\]]+\]\s+", "", n)                 # "[FLG2003] eps Cha 7" -> "eps Cha 7"
    n = n.replace("LkHA", "LkHa")
    m = re.match(r"^([a-z]{2,3}\.?)(\d*)\s+(.*)$", n)    # Greek-letter names
    if m and m.group(1) in GREEK:
        n = f"{GREEK[m.group(1)]}{m.group(2).lstrip('0')} {m.group(3)}"
    names = [n]
    # component letter: "UX Tau A" -> "UX Tau", "SR 21A" -> "SR 21" (not for HD/BD/... stars)
    if not re.match(r"^(HD|HIP|BD|CD|CPD|TYC|HR|SAO)\b", n):
        base = re.sub(r"(?<=\d)[AB]$|(?<=[a-z]) [AB]$", "", n)
        if base != n:
            names.append(base)
    for x in list(names):
        m = re.match(r"^(.*\S)\s+([A-Z][A-Za-z]{2})((\s+\S+)?)$", x)   # "TW Hya" -> "TW Hydrae"
        if m and m.group(2) in GENITIVE and not re.match(r"^\d", m.group(1)):
            names.append(f"{m.group(1)} {GENITIVE[m.group(2)]}{m.group(3)}")
        m = re.match(r"^(HD|HIP)\s+(\d+\w*)$", x)                       # "HD 100546" -> "HD100546"
        if m:
            names.append(m.group(1) + m.group(2))
    names += ALIASES.get(mid, [])
    out = []
    for x in names:
        if x and x not in out:
            out.append(x)
    return out


def name_regex(names):
    """Regex that finds any of the names in a title/abstract, tolerant to spacing."""
    pats = []
    for x in names:
        toks = re.split(r"\s+", x)
        body = r"[\s~]*".join(re.escape(t) for t in toks)
        pats.append(r"(?<![\w-])" + body + r"(?:[AB])?(?![\w])(?!\s+[Aa]ssociation)")
    return re.compile("|".join(pats))   # case-sensitive: "AS 441" is not "as 441"


# ----------------------------------------------------------------------------- arXiv
class ArxivDown(Exception):
    pass


_last = [0.0]
_fails = [0]
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
        "os": "http://a9.com/-/spec/opensearch/1.1/"}


def arxiv_get(params):
    url = ARXIV_API + "?" + urllib.parse.urlencode(params)
    wait = 30
    for attempt in range(6):
        dt = time.time() - _last[0]
        if dt < 3.2:
            time.sleep(3.2 - dt)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                body = r.read()
            _fails[0] = 0
            return ET.fromstring(body)
        except urllib.error.HTTPError as e:
            ra = e.headers.get("Retry-After") if e.headers else None
            print(f"  arXiv HTTP {e.code}; retry in {ra or wait}s", file=sys.stderr)
            if e.code not in (429, 500, 502, 503, 504):
                break
            time.sleep(int(ra) if ra and ra.isdigit() else wait)
            wait = min(wait * 2, 240)
        except Exception as e:  # noqa: BLE001
            print(f"  arXiv error: {e}; retry in {wait}s", file=sys.stderr)
            time.sleep(wait)
            wait = min(wait * 2, 240)
    _fails[0] += 1
    if _fails[0] >= 3:
        raise ArxivDown("arXiv refused three targets in a row")
    return None


def search_arxiv(names):
    """All arXiv papers 2011-2026 whose title or abstract contains one of the names."""
    terms = " OR ".join(f'ti:"{x}" OR abs:"{x}"' for x in names)
    q = f"({terms}) AND submittedDate:[{YEAR_MIN}01010000 TO {YEAR_MAX}12312359]"
    rx = name_regex(names)
    papers, start, total = [], 0, None
    while start < MAX_RESULTS and (total is None or start < total):
        root = arxiv_get({"search_query": q, "start": start, "max_results": PAGE,
                          "sortBy": "submittedDate", "sortOrder": "descending"})
        if root is None:
            return None
        total = int(root.findtext("os:totalResults", "0", ATOM))
        entries = root.findall("a:entry", ATOM)
        for e in entries:
            title = norm(e.findtext("a:title", "", ATOM))
            abstract = norm(e.findtext("a:summary", "", ATOM))
            text = f"{title} {abstract}"
            if not rx.search(text):          # arXiv's phrase search is loose: check it
                continue
            aid = re.sub(r"^https?://arxiv.org/abs/", "", e.findtext("a:id", "", ATOM))
            aid_nov = re.sub(r"v\d+$", "", aid)
            authors = [norm(a.findtext("a:name", "", ATOM)) for a in e.findall("a:author", ATOM)]
            pub = e.findtext("a:published", "", ATOM)[:10]
            rec = {"id": aid_nov, "title": title, "authors": authors[:3], "n_authors": len(authors),
                   "date": pub, "year": int(pub[:4]) if pub else None,
                   "in_title": bool(rx.search(title)), "disk": bool(DISK_WORDS.search(text))}
            jr = e.findtext("arxiv:journal_ref", None, ATOM)
            doi = e.findtext("arxiv:doi", None, ATOM)
            cat = e.find("arxiv:primary_category", ATOM)
            if jr:
                rec["journal_ref"] = norm(jr)
            if doi:
                rec["doi"] = doi.strip()
            if cat is not None:
                rec["cat"] = cat.get("term")
            papers.append(rec)
        if not entries:
            break
        start += PAGE
    return papers


# ----------------------------------------------------------------------------- main
def classify(main_id, otype):
    mid = norm(main_id)
    if mid in FORCE_NOT_PPD:
        return False, FORCE_NOT_PPD[mid]
    if mid in FORCE_PPD:
        return True, FORCE_PPD[mid]
    if otype in PPD_OTYPES:
        return True, PPD_OTYPES[otype]
    return False, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="no arXiv search")
    ap.add_argument("--refresh", action="store_true",
                    help="search every disk host again (old results kept where a search fails)")
    ap.add_argument("--only", help="search only disk hosts whose name contains this text")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(ROOT / "data" / "sources.csv", newline="")))
    src = []
    for r in rows:
        mid = norm(r.get("main_id"))
        src.append({
            "source_id": r["source_id"].strip(),
            "ra": fnum(r["ra"]), "dec": fnum(r["dec"]),
            "parallax": fnum(r["parallax"]), "gmag": fnum(r["phot_g_mean_mag"]),
            "ruwe": fnum(r["ruwe"]),
            "main_id": mid, "otype": (r.get("otype") or "").strip(),
        })
    ids = {s["source_id"] for s in src}

    # ---- diskatlas names (positional cross-match, see data/diskatlas_names.csv)
    da_csv = ROOT / "data" / "diskatlas_names.csv"
    if da_csv.exists():
        da = {r["source_id"].strip(): r for r in csv.DictReader(open(da_csv, newline=""))}
        for s in src:
            if s["source_id"] in da:
                s["diskatlas_name"] = da[s["source_id"]]["diskatlas_name"].strip()
                s["diskatlas_id"] = da[s["source_id"]]["diskatlas_id"].strip()
        print(f"diskatlas names: {sum('diskatlas_name' in s for s in src)} of {len(da)} matched")

    # ---- images
    images, unmatched = scan_images(ids)
    n_files = sum(len(v) for v in images.values())
    print(f"Images: {n_files} files matched to {len(images)} of {len(src)} sources")
    if unmatched:
        print(f"  {len(unmatched)} image files matched no source_id, e.g. {unmatched[:5]}")

    # ---- classification and common names
    for s in src:
        s["ppd"], s["ppd_reason"] = classify(s["main_id"], s["otype"])
        s["debris"] = DEBRIS.get(s["main_id"], "")
        # disk hosts not (yet) in diskatlas are labelled young stellar objects on the page;
        # they stay in the arXiv search (ppd flag unchanged)
        s["yso"] = bool(s["ppd"] and not s.get("diskatlas_name"))
        s["n_images"] = len(images.get(s["source_id"], []))
        if s["main_id"]:
            s["names"] = common_names(s["main_id"])
            if s["names"]:
                s["common_name"] = s["names"][0]
    ppd = [s for s in src if s["ppd"] and s.get("names")]

    # ---- arXiv
    # earlier results: the committed data/papers.json, then the run cache (newer wins)
    cache = {}
    prev = out_papers = ROOT / "data" / "papers.json"
    if prev.exists():
        for v in json.load(open(prev)).values():
            if v.get("names") and isinstance(v.get("papers"), list):
                cache["|".join(v["names"])] = v["papers"]
    if CACHE.exists():
        cache.update(json.load(open(CACHE)))
    if not args.offline:
        # --refresh searches everything again; a target whose search fails keeps its old list
        todo = [s for s in ppd if args.refresh or "|".join(s["names"]) not in cache]
        n_cached = len(ppd) - len(todo)
        if args.only:
            todo = [s for s in todo if args.only.lower() in s["main_id"].lower()]
        print(f"arXiv searches: {len(todo)} disk hosts to search now, {n_cached} already cached")
        CACHE.parent.mkdir(exist_ok=True)
        try:
            for i, s in enumerate(todo, 1):
                res = search_arxiv(s["names"])
                if res is not None:
                    cache["|".join(s["names"])] = res
                    json.dump(cache, open(CACHE, "w"))      # keep progress if the run stops
                print(f"  [{i}/{len(todo)}] {s['main_id']}: {s['names']} -> "
                      f"{'failed' if res is None else len(res)}")
        except ArxivDown as e:
            print(f"::warning::{e}; the rest will be searched on the next run.")

    papers = {}
    for s in ppd:
        res = cache.get("|".join(s["names"]))
        if res is None:
            continue
        papers[s["source_id"]] = {"names": s["names"], "n": len(res), "papers": res}
        s["n_papers"] = len(res)

    out = ROOT / "data"
    meta = {"built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
            "years": [YEAR_MIN, YEAR_MAX], "papers_source": "arXiv",
            "ppd_otypes": PPD_OTYPES, "force_ppd": FORCE_PPD, "force_not_ppd": FORCE_NOT_PPD}
    json.dump({"meta": meta, "sources": src}, open(out / "sources.json", "w"), indent=1)
    json.dump({"images": images, "supplementary": {}}, open(out / "images.json", "w"))
    json.dump(papers, open(out / "papers.json", "w"), separators=(",", ":"))
    print(f"{len(src)} sources, {len(ppd)} disk hosts, {len(papers)} with arXiv results "
          f"({sum(p['n'] for p in papers.values())} papers)")


if __name__ == "__main__":
    main()
