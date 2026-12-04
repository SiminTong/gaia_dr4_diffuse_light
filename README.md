# Gaia DR4 diffuse-light candidates — sky atlas

An interactive GitHub Pages site for the 373 visually inspected Gaia DR4 sources with
significant diffuse emission.

* **Sky map** (Galactic or equatorial Hammer–Aitoff projection) of all 373 sources; protoplanetary-disk
  hosts are highlighted in orange, known debris disks in teal. Scroll to zoom, drag to pan.
* **Click a source** (on the map or in the table) to see its Gaia DR4 quick-look image(s), basic astrometry
  and links to SIMBAD.
* **Protoplanetary-disk hosts** also list the **arXiv papers from 2011–2026** that name the target in their
  title or abstract, with links to the arXiv abstract, PDF and DOI, a filter, a "disk-related only" switch,
  CSV export, and one-click arXiv and ADS full-text searches for the same names.
* Every source has a shareable URL: `…/#<gaia_source_id>`.

## Adding the Gaia images

Upload the quick-look PNGs to the `images/` folder (sub-folders are fine). Each file name must
contain the Gaia DR4 `source_id`, e.g. `SrcId40063115637279744.png`; extra trailing digits
(`SrcId40063115637279744_0012.png`) are fine, and a source may have several images.
Every push rebuilds the site, and the workflow log reports how many images matched a source and
lists any that did not.

* **On github.com:** open `images/` → *Add file* → *Upload files*. The browser takes about
  100 files per upload, so do it in a few batches.
* **With git:** `git clone`, copy the PNGs into `images/`, then `git add images && git commit -m "Add Gaia images" && git push`.

## How the data are built

`scripts/build_data.py` runs in the GitHub Action on every push, and monthly:

1. Reads `data/sources.csv` (source_id, ra, dec, parallax, G, RUWE, SIMBAD main_id / otype).
2. Scans `images/` and matches each PNG to a source: the longest `source_id` that starts a
   run of digits in the file name.
3. Flags disk hosts (below) and turns each SIMBAD name into the common name(s) used in papers:
   `V* TW Hya` → "TW Hya", "TW Hydrae"; `EM* LkHA 25` → "LkHa 25"; `HD 100546` → "HD 100546",
   "HD100546". Extra names (e.g. HD 135344B = SAO 206462) are in `ALIASES`; `OVERRIDE` replaces or
   switches off the search for a target.
4. Searches the arXiv API for those names in titles and abstracts, submitted 2011–2026, and keeps
   only papers whose title or abstract really contains one of the names (arXiv's phrase search is
   loose; "TW Hya association" alone does not count).
5. Writes `data/sources.json`, `data/images.json`, `data/papers.json`.

The arXiv search respects arXiv's limit of one request every 3 s. Results are kept in
`data/papers.json` and the Actions cache; a push only searches targets not yet searched, and the
monthly run searches everything again (keeping the old list for any target whose search fails).
To search again by hand: `python scripts/build_data.py --refresh`.

**Limitation:** arXiv indexes titles and abstracts only, so a target studied inside a survey paper
without being named in the abstract is missed. Each disk host's panel links to an ADS full-text
search for the same names, which finds those too.

### Which sources count as protoplanetary-disk hosts

A source is flagged if its SIMBAD object type is one of
`TT*` (T Tauri), `TT?`, `Or*` (YSO / Orion variable), `Ae*` (Herbig Ae/Be), `Y*O` (YSO) or `Y*?`,
with hand overrides at the top of `scripts/build_data.py`:

* forced **in**: HD 100546 (SIMBAD `Be*`, a Herbig Be star with a well-known disk)
* forced **out**: HD 111520 (SIMBAD `Or*`, but an edge-on debris disk)

This gives 106 disk hosts (105 searched on arXiv; [M81] I-497 has no usable common name). 
## Setup

1. In **Settings → Pages**, set *Source* to **GitHub Actions**.
2. The *Build data and deploy to GitHub Pages* workflow runs on every push to `main` (or run it
   by hand from the Actions tab).

### Local preview

```bash
python scripts/build_data.py            # needs internet for arXiv; --offline skips it
python -m http.server 8000              # then open http://localhost:8000
```


## Credits

Gaia DR4 quick-look images: ESA/Gaia/DPAC.
Object names and types: SIMBAD, CDS, Strasbourg. Papers: arXiv (thank you to arXiv for use of its open access interoperability).
