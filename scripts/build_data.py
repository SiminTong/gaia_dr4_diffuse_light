#!/usr/bin/env python3
"""
Build the data behind the Gaia DR4 diffuse-light atlas.

Steps
  1. Read data/sources.csv (Gaia source_id, ra, dec, parallax, G, RUWE, SIMBAD main_id/otype).
  2. Scan images/ (any sub-folder) for the Gaia quick-look PNGs and match each one to a
     source. File names look like  SrcId<source_id><more digits>.png ; the longest
     source_id from the CSV that starts the digit run is taken as the match.
  3. Cone-search SIMBAD (TAP) around each source's Gaia position, so that sources without
     a main_id in the CSV also get an object type.
  4. Flag protoplanetary-disk (PPD) hosts and, for each, pull the SIMBAD bibliography
     restricted to 2011-2026.
  5. Write data/sources.json, data/images.json and data/papers.json for the web page.

SIMBAD answers are cached in .cache/simbad.json; delete it (or pass --refresh) to query again.

Usage
  python scripts/build_data.py              # images + SIMBAD (needs internet)
  python scripts/build_data.py --offline    # images + CSV classification only
"""
import argparse, csv, json, re, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIMBAD_TAP = "https://simbad.cds.unistra.fr/simbad/sim-tap/sync"
YEAR_MIN, YEAR_MAX = 2011, 2026
CONE_ARCSEC = 5.0          # Gaia DR4 positions vs SIMBAD; generous for proper motion
CACHE = ROOT / ".cache" / "simbad.json"

# SIMBAD object types counted as protoplanetary-disk hosts (young stellar objects)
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
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
UA = "gaia-dr4-diffuse-light-atlas (GitHub Actions)"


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


# ----------------------------------------------------------------------------- SIMBAD
def tap(query, retries=4):
    data = urllib.parse.urlencode({"request": "doQuery", "lang": "adql", "format": "json",
                                   "query": query}).encode()
    for k in range(retries):
        try:
            req = urllib.request.Request(SIMBAD_TAP, data=data, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                js = json.load(r)
            cols = [c["name"] for c in js["metadata"]]
            return [dict(zip(cols, row)) for row in js["data"]]
        except Exception as e:  # noqa: BLE001
            print(f"  SIMBAD retry {k+1}: {e}", file=sys.stderr)
            time.sleep(2 * (k + 1))
    return None


def simbad_cone(ra, dec):
    r = CONE_ARCSEC / 3600.0
    q = (f"SELECT TOP 5 b.oid, b.main_id, b.otype, b.ra, b.dec, "
         f"DISTANCE(POINT('ICRS', b.ra, b.dec), POINT('ICRS', {ra}, {dec})) AS dist "
         f"FROM basic AS b WHERE CONTAINS(POINT('ICRS', b.ra, b.dec), "
         f"CIRCLE('ICRS', {ra}, {dec}, {r})) = 1 ORDER BY dist")
    return tap(q)


def simbad_refs(oid):
    q = (f"SELECT r.bibcode, r.year, r.title, r.journal, r.volume, r.page, r.doi "
         f"FROM has_ref AS h JOIN ref AS r ON r.oidbib = h.oidbibref "
         f"WHERE h.oidref = {int(oid)} AND r.year >= {YEAR_MIN} AND r.year <= {YEAR_MAX} "
         f"ORDER BY r.year DESC, r.bibcode DESC")
    rows = tap(q)
    if rows is None:  # schema without doi
        rows = tap(q.replace(", r.doi", ""))
    return rows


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
    ap.add_argument("--offline", action="store_true", help="no SIMBAD queries")
    ap.add_argument("--refresh", action="store_true", help="ignore the SIMBAD cache")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(ROOT / "data" / "sources.csv", newline="")))
    src = []
    for r in rows:
        ot = (r.get("otype") or "").strip()
        src.append({
            "source_id": r["source_id"].strip(),
            "ra": fnum(r["ra"]), "dec": fnum(r["dec"]),
            "parallax": fnum(r["parallax"]), "gmag": fnum(r["phot_g_mean_mag"]),
            "ruwe": fnum(r["ruwe"]),
            "main_id": norm(r.get("main_id")), "otype": ot,
            "otype_source": "csv" if ot else "",
        })
    ids = {s["source_id"] for s in src}

    # ---- images
    images, unmatched = scan_images(ids)
    n_files = sum(len(v) for v in images.values())
    print(f"Images: {n_files} files matched to {len(images)} of {len(src)} sources")
    if unmatched:
        print(f"  {len(unmatched)} image files matched no source_id, e.g. {unmatched[:5]}")

    # ---- SIMBAD
    cache = {"cone": {}, "refs": {}}
    if CACHE.exists() and not args.refresh:
        cache = json.load(open(CACHE))
    online = not args.offline
    if online:
        todo = [s for s in src if s["source_id"] not in cache["cone"] and s["ra"] is not None]
        print(f"SIMBAD cone searches: {len(todo)} to run, {len(src) - len(todo)} cached")
        for i, s in enumerate(todo):
            hits = simbad_cone(s["ra"], s["dec"])
            if hits is not None:
                cache["cone"][s["source_id"]] = hits[0] if hits else None
            time.sleep(0.2)
            if (i + 1) % 50 == 0:
                print(f"  {i+1}/{len(todo)}")

    for s in src:
        h = cache["cone"].get(s["source_id"])
        if h:
            s["simbad_oid"] = h["oid"]
            s["simbad_main_id"] = norm(h["main_id"])
            s["simbad_sep_arcsec"] = round(h["dist"] * 3600, 2)
            if not s["otype"]:
                s["otype"], s["otype_source"] = (h["otype"] or "").strip(), "simbad-cone"
            if not s["main_id"]:
                s["main_id"] = s["simbad_main_id"]
        s["ppd"], s["ppd_reason"] = classify(s["main_id"], s["otype"])
        s["debris"] = DEBRIS.get(s["main_id"], "")
        s["n_images"] = len(images.get(s["source_id"], []))

    papers = {}
    ppd = [s for s in src if s["ppd"] and s.get("simbad_oid") is not None]
    if online:
        todo = [s for s in ppd if str(s["simbad_oid"]) not in cache["refs"]]
        print(f"Bibliographies {YEAR_MIN}-{YEAR_MAX}: {len(todo)} to fetch, {len(ppd) - len(todo)} cached")
        for s in todo:
            refs = simbad_refs(s["simbad_oid"])
            if refs is not None:
                cache["refs"][str(s["simbad_oid"])] = refs
            time.sleep(0.2)
        CACHE.parent.mkdir(exist_ok=True)
        json.dump(cache, open(CACHE, "w"))
    for s in ppd:
        refs = cache["refs"].get(str(s["simbad_oid"]))
        if refs is None:
            continue
        papers[s["source_id"]] = {
            "simbad_main_id": s.get("simbad_main_id"), "n": len(refs),
            "refs": [{k: v for k, v in r.items() if v not in (None, "")} for r in refs],
        }
        s["n_papers"] = len(refs)

    out = ROOT / "data"
    meta = {"built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
            "simbad": bool(cache["cone"]), "years": [YEAR_MIN, YEAR_MAX],
            "ppd_otypes": PPD_OTYPES, "force_ppd": FORCE_PPD, "force_not_ppd": FORCE_NOT_PPD}
    json.dump({"meta": meta, "sources": src}, open(out / "sources.json", "w"), indent=1)
    json.dump({"images": images, "supplementary": {}}, open(out / "images.json", "w"))
    if papers:
        json.dump(papers, open(out / "papers.json", "w"))
    print(f"{len(src)} sources, {sum(s['ppd'] for s in src)} flagged as protoplanetary-disk hosts, "
          f"{len(papers)} with cached bibliographies")


if __name__ == "__main__":
    main()
