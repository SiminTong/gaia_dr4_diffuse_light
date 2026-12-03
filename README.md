# Gaia DR4 diffuse-light candidates — sky atlas

An interactive GitHub Pages site for the 373 visually inspected Gaia DR4 sources with
significant diffuse emission.

* **Sky map** (Galactic or equatorial Hammer–Aitoff projection) of all 373 sources; protoplanetary-disk
  hosts are highlighted in orange, known debris disks in teal. Scroll to zoom, drag to pan.
* **Click a source** (on the map or in the table) to see its Gaia DR4 quick-look image(s), basic astrometry
  and links to SIMBAD.
* **Protoplanetary-disk hosts** also list every paper in their SIMBAD bibliography from **2011–2026**,
  with links to NASA ADS, a title filter and CSV export.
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
3. Cone-searches SIMBAD (TAP, 5″) around each Gaia position. This gives object types to the
   58 sources without a `main_id` in the CSV.
4. Flags disk hosts and downloads their SIMBAD bibliographies (`ref.year` 2011–2026).
5. Writes `data/sources.json`, `data/images.json`, `data/papers.json`.

SIMBAD answers are cached for a month, so pushing new images does not re-query SIMBAD.

### Which sources count as protoplanetary-disk hosts

A source is flagged if its SIMBAD object type is one of
`TT*` (T Tauri), `TT?`, `Or*` (YSO / Orion variable), `Ae*` (Herbig Ae/Be), `Y*O` (YSO) or `Y*?`,
with hand overrides at the top of `scripts/build_data.py`:

* forced **in**: HD 100546 (SIMBAD `Be*`, a Herbig Be star with a well-known disk)
* forced **out**: HD 111520 (SIMBAD `Or*`, but an edge-on debris disk)

With the CSV types alone this gives 106 hosts; the SIMBAD cone search can add more among the
unnamed sources. Edit `PPD_OTYPES`, `FORCE_PPD` and `FORCE_NOT_PPD` to change the selection.

## Setup

1. In **Settings → Pages**, set *Source* to **GitHub Actions**.
2. The *Build data and deploy to GitHub Pages* workflow runs on every push to `main` (or run it
   by hand from the Actions tab).

### Local preview

```bash
python scripts/build_data.py            # needs internet for SIMBAD; --offline skips it
python -m http.server 8000              # then open http://localhost:8000
```

If `data/papers.json` is missing, the page queries SIMBAD live from the browser when you open a disk host.

## Credits

Gaia DR4 quick-look images: ESA/Gaia/DPAC.
Object types and bibliographies: SIMBAD, CDS, Strasbourg. Paper links: NASA ADS.
