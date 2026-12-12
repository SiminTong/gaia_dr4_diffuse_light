/* Gaia DR4 diffuse-light atlas — sky map, image viewer and arXiv papers of disk hosts */
(() => {
  "use strict";
  const YEARS = [2011, 2026];
  const W = 1000, H = 500;              // projection box (2:1 Hammer–Aitoff)
  const D2R = Math.PI / 180;

  const S = { sources: [], byId: {}, images: {}, supp: {}, papers: {}, meta: {},
              frame: "gal", onlyPPD: false, query: "", sel: null,
              sortK: "ppd", sortDir: -1, view: { x: -10, y: -10, w: 1020, h: 520 } };

  const $ = (q, el = document) => el.querySelector(q);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (v, d) => (v === null || v === undefined || Number.isNaN(v)) ? "–" : Number(v).toFixed(d);

  // ---------------------------------------------------------------- coordinates
  // ICRS -> Galactic (Hipparcos rotation matrix)
  const R = [[-0.0548755604162154, -0.8734370902348850, -0.4838350155487132],
             [ 0.4941094278755837, -0.4448296299600112,  0.7469822444972189],
             [-0.8676661490190047, -0.1980763734312015,  0.4559837761750669]];
  function equ2gal(ra, dec) {
    const a = ra * D2R, d = dec * D2R;
    const v = [Math.cos(d) * Math.cos(a), Math.cos(d) * Math.sin(a), Math.sin(d)];
    const g = R.map(r => r[0] * v[0] + r[1] * v[1] + r[2] * v[2]);
    let l = Math.atan2(g[1], g[0]) / D2R; if (l < 0) l += 360;
    return [l, Math.asin(Math.max(-1, Math.min(1, g[2]))) / D2R];
  }
  function gal2equ(l, b) { // inverse = transpose
    const a = l * D2R, d = b * D2R;
    const v = [Math.cos(d) * Math.cos(a), Math.cos(d) * Math.sin(a), Math.sin(d)];
    const e = [0, 1, 2].map(i => R[0][i] * v[0] + R[1][i] * v[1] + R[2][i] * v[2]);
    let ra = Math.atan2(e[1], e[0]) / D2R; if (ra < 0) ra += 360;
    return [ra, Math.asin(e[2]) / D2R];
  }
  // Hammer–Aitoff, longitude 0 at centre, increasing to the left (sky convention)
  function proj(lon, lat) {
    let L = ((lon + 180) % 360 + 360) % 360 - 180;
    L = -L * D2R; const B = lat * D2R;
    const z = Math.sqrt(1 + Math.cos(B) * Math.cos(L / 2));
    const x = 2 * Math.SQRT2 * Math.cos(B) * Math.sin(L / 2) / z;
    const y = Math.SQRT2 * Math.sin(B) / z;
    return [W / 2 + x * (W / 2) / (2 * Math.SQRT2), H / 2 - y * (H / 2) / Math.SQRT2];
  }
  const lonlat = s => S.frame === "gal" ? [s.l, s.b] : [s.ra, s.dec];

  // ---------------------------------------------------------------- data
  async function getJSON(url) {
    try { const r = await fetch(url, { cache: "no-cache" }); return r.ok ? await r.json() : null; }
    catch { return null; }
  }
  async function load() {
    const [src, img, pap] = await Promise.all([getJSON("data/sources.json"), getJSON("data/images.json"), getJSON("data/papers.json")]);
    if (!src) { $("#panel-empty").innerHTML = "<h2>Could not load data/sources.json</h2><p>Serve this folder over HTTP (e.g. <code>python -m http.server</code>) rather than opening the file directly.</p>"; return; }
    S.meta = src.meta || {};
    S.sources = src.sources.map(s => {
      const [l, b] = equ2gal(s.ra, s.dec);
      return { ...s, l, b, dist: s.parallax > 0 ? 1000 / s.parallax : null,
               cls: s.yso ? "yso" : s.ppd ? "ppd" : (s.debris ? "debris" : "other"),
               name: s.diskatlas_name || s.main_id || `Gaia DR4 ${s.source_id}` };
    });
    S.sources.forEach(s => S.byId[s.source_id] = s);
    if (img) { S.images = img.images || {}; S.supp = img.supplementary || {}; }
    if (pap) {
      S.papers = pap;
      S.sources.forEach(s => { if (pap[s.source_id]) s.n_papers = pap[s.source_id].n; });
    }
    $("#n-total").textContent = S.sources.length;
    $("#n-ppd").textContent = S.sources.filter(s => s.ppd && !s.yso).length;
    $("#n-yso").textContent = S.sources.filter(s => s.yso).length;
    const nImg = Object.keys(S.images).length, nPap = Object.keys(S.papers).length;
    $("#build-info").innerHTML =
      `Data built ${esc(S.meta.built || "?")}. ` +
      (nImg ? `Gaia images available for ${nImg} sources. ` : `<b>No Gaia images uploaded yet</b> — add the PNGs to the <code>images/</code> folder of the repository. `) +
      (nPap ? `arXiv papers found for ${nPap} disk hosts.` : `arXiv papers for disk hosts appear after the GitHub Action has searched arXiv.`);
    drawMap(); drawTable();
    const h = decodeURIComponent(location.hash.slice(1));
    if (h && S.byId[h]) select(h, false);
  }

  // ---------------------------------------------------------------- map
  const svg = $("#sky"), NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };
  const pathFrom = pts => pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join("");

  function curve(fn, n, tmin, tmax) { // polyline in the current frame, split at the map seam
    const segs = []; let cur = [], prevX = null;
    for (let i = 0; i <= n; i++) {
      const [lon, lat] = fn(tmin + (tmax - tmin) * i / n);
      const p = proj(lon, lat);
      if (prevX !== null && Math.abs(p[0] - prevX) > W * 0.5) { segs.push(cur); cur = []; }
      cur.push(p); prevX = p[0];
    }
    segs.push(cur); return segs.filter(s => s.length > 1).map(pathFrom).join("");
  }

  function drawMap() {
    svg.innerHTML = "";
    const g = el("g", { id: "world" }, svg);
    el("path", { class: "outline", d: curve(t => [179.999, t], 90, -90, 90) + curve(t => [-179.999, -t], 90, -90, 90).replace("M", "L") + "Z" }, g);
    for (let lat = -60; lat <= 60; lat += 30) el("path", { class: "grid", d: curve(t => [t, lat], 180, -179.99, 179.99) }, g);
    for (let lon = -150; lon <= 180; lon += 30) el("path", { class: "grid", d: curve(t => [lon === 180 ? 179.99 : lon, t], 90, -89.9, 89.9) }, g);
    // reference line: Galactic plane (equatorial view) or celestial equator (Galactic view)
    const ref = S.frame === "equ" ? (t => gal2equ(t, 0)) : (t => equ2gal(t, 0));
    el("path", { class: "plane", d: curve(ref, 360, 0, 360) }, g);
    // longitude labels along the equator
    for (let lon = 0; lon < 360; lon += 60) {
      const [x, y] = proj(lon === 180 ? 179.9 : lon, 0);
      const t = el("text", { class: "lbl", x: x + 3, y: y - 4 }, g);
      t.textContent = S.frame === "equ" ? `${lon / 15}h` : `${lon}°`;
    }
    const tf = el("text", { class: "lbl", x: 0, y: H + 2 }, g);
    tf.textContent = S.frame === "equ" ? "ICRS (RA, Dec) · dashed: Galactic plane" : "Galactic (l, b) · dashed: celestial equator";

    // draw "other" first so disks sit on top
    const order = [...S.sources].sort((a, b) => ({ other: 0, debris: 1, yso: 2, ppd: 3 }[a.cls] - { other: 0, debris: 1, yso: 2, ppd: 3 }[b.cls]));
    const pts = el("g", { id: "pts" }, g);
    for (const s of order) {
      const [x, y] = proj(...lonlat(s));
      const r = s.cls === "other" ? 3.2 : 4.6;
      const c = el("circle", { class: `src ${s.cls}`, cx: x.toFixed(2), cy: y.toFixed(2), r, "data-id": s.source_id }, pts);
      s._c = c; s._xy = [x, y];
    }
    el("circle", { id: "selring", class: "sel", r: 0, cx: 0, cy: 0 }, g);
    applyFilter(); setView(); markSel();
  }

  const norm = x => (x || "").replace(/^(V\*|EM\*|\*)\s+/, "").replace(/\s+/g, " ").trim().toLowerCase();
  function matches(s) {
    if (S.onlyPPD && !(s.ppd && !s.yso)) return false;
    if (!S.query) return true;
    const q = S.query.toLowerCase();
    return (s.main_id || "").toLowerCase().includes(q) || (s.diskatlas_name || "").toLowerCase().includes(q) || (s.diskatlas_id || "").includes(q) || s.source_id.includes(q) || (s.otype || "").toLowerCase().includes(q) || (s.ppd_reason || "").toLowerCase().includes(q);
  }
  function applyFilter() {
    let n = 0;
    for (const s of S.sources) { const m = matches(s); if (m) n++; if (s._c) s._c.classList.toggle("dim", !m); }
    return n;
  }

  // zoom / pan via viewBox
  function setView() {
    const v = S.view; svg.setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
    const k = 1020 / v.w; // keep dots a readable size when zoomed
    svg.querySelectorAll("circle.src").forEach(c => c.setAttribute("r", (c.classList.contains("other") ? 3.2 : 4.6) / Math.sqrt(k)));
    svg.querySelectorAll(".grid,.plane,.outline").forEach(p => p.style.strokeWidth = (p.classList.contains("plane") ? 1.4 : .8) / k);
    svg.querySelectorAll("text.lbl").forEach(t => t.style.fontSize = (11 / k) + "px");
    markSel();
  }
  function svgPoint(evt) {
    const r = svg.getBoundingClientRect(), v = S.view;
    const sc = Math.max(v.w / r.width, v.h / r.height);
    const ox = (r.width * sc - v.w) / 2, oy = (r.height * sc - v.h) / 2;
    return [v.x - ox + (evt.clientX - r.left) * sc, v.y - oy + (evt.clientY - r.top) * sc, sc];
  }
  svg.addEventListener("wheel", e => {
    e.preventDefault();
    const [px, py] = svgPoint(e), v = S.view;
    const f = Math.exp(e.deltaY * 0.0015), nw = Math.min(1020, Math.max(60, v.w * f)), k = nw / v.w;
    S.view = { x: px - (px - v.x) * k, y: py - (py - v.y) * k, w: nw, h: v.h * k };
    setView();
  }, { passive: false });
  let drag = null;
  svg.addEventListener("pointerdown", e => { if (e.target.classList.contains("src")) return; drag = { p: svgPoint(e), v: { ...S.view }, moved: false }; svg.classList.add("drag"); svg.setPointerCapture(e.pointerId); });
  svg.addEventListener("pointermove", e => {
    if (drag) { const [px, py] = svgPoint(e); const dx = px - drag.p[0], dy = py - drag.p[1]; S.view.x -= dx; S.view.y -= dy; drag.moved = true; setView(); return; }
    const t = e.target; const tip = $("#tooltip");
    if (t.classList && t.classList.contains("src")) {
      const s = S.byId[t.dataset.id];
      tip.innerHTML = `<b>${esc(s.name)}</b><br>${esc(s.otype || "no SIMBAD type")}${s.yso ? " · young stellar object" : s.ppd ? " · disk host" : ""}<br><span class="muted">G = ${fmt(s.gmag, 2)} · ϖ = ${fmt(s.parallax, 2)} mas</span>`;
      const r = $("#map-wrap").getBoundingClientRect();
      tip.style.left = (e.clientX - r.left + 14) + "px"; tip.style.top = (e.clientY - r.top + 10) + "px"; tip.hidden = false;
    } else tip.hidden = true;
  });
  svg.addEventListener("pointerup", () => { drag = null; svg.classList.remove("drag"); });
  svg.addEventListener("pointerleave", () => { $("#tooltip").hidden = true; });
  svg.addEventListener("dblclick", () => { S.view = { x: -10, y: -10, w: 1020, h: 520 }; setView(); });
  svg.addEventListener("click", e => { if (e.target.classList.contains("src")) select(e.target.dataset.id); });

  function markSel() {
    const ring = $("#selring"); if (!ring) return;
    const s = S.sel && S.byId[S.sel];
    if (!s || !s._xy) { ring.setAttribute("r", 0); return; }
    const k = 1020 / S.view.w;
    ring.setAttribute("cx", s._xy[0]); ring.setAttribute("cy", s._xy[1]); ring.setAttribute("r", 9 / Math.sqrt(k)); ring.style.strokeWidth = 1.6 / Math.sqrt(k);
  }

  // ---------------------------------------------------------------- table
  const cols = ["main_id", "source_id", "otype", "ra", "dec", "parallax", "dist", "gmag", "ruwe", "n_papers"];
  function drawTable() {
    const rows = S.sources.filter(matches);
    const k = S.sortK, d = S.sortDir;
    rows.sort((a, b) => {
      let x = k === "main_id" ? a.name : a[k], y = k === "main_id" ? b.name : b[k];
      if (k === "ppd") { x = (a.yso ? 2 : a.ppd ? 3 : a.debris ? 1 : 0); y = (b.yso ? 2 : b.ppd ? 3 : b.debris ? 1 : 0); if (x === y) return a.name.localeCompare(b.name); }
      if (x === undefined || x === null || x === "") return 1; if (y === undefined || y === null || y === "") return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * d;
    });
    $("#tbl tbody").innerHTML = rows.map(s => `<tr data-id="${s.source_id}" class="${s.cls}${s.source_id === S.sel ? " sel" : ""}">
      <td>${s.diskatlas_name || s.main_id ? esc(s.name) : "—"}${s.diskatlas_name && s.main_id && norm(s.main_id) !== norm(s.diskatlas_name) ? ` <span class="muted">(${esc(s.main_id)})</span>` : ""}</td><td>${s.source_id}</td><td>${esc(s.otype || "")}</td>
      <td class="num">${fmt(s.ra, 4)}</td><td class="num">${fmt(s.dec, 4)}</td><td class="num">${fmt(s.parallax, 3)}</td>
      <td class="num">${s.dist ? fmt(s.dist, 0) : "–"}</td><td class="num">${fmt(s.gmag, 2)}</td><td class="num">${fmt(s.ruwe, 2)}</td>
      <td class="num">${s.ppd ? (s.n_papers ?? "·") : ""}</td></tr>`).join("");
    $("#n-shown").textContent = `${rows.length} shown`;
    document.querySelectorAll("#tbl th").forEach(th => th.classList.toggle("sorted", th.dataset.k === k));
  }
  $("#tbl thead").addEventListener("click", e => {
    const k = e.target.dataset.k; if (!k) return;
    S.sortDir = S.sortK === k ? -S.sortDir : 1; S.sortK = k; drawTable();
  });
  $("#tbl tbody").addEventListener("click", e => { const tr = e.target.closest("tr"); if (tr) select(tr.dataset.id); });
  $("#dl-csv").addEventListener("click", () => {
    const hdr = ["source_id", "diskatlas_name", "main_id", "otype", "ppd", "yso", "ra", "dec", "parallax", "gmag", "ruwe", "n_papers"];
    const lines = [hdr.join(",")].concat(S.sources.filter(matches).map(s => hdr.map(h => { const v = s[h] ?? ""; return /[",]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v; }).join(",")));
    download("gaia_dr4_diffuse_light_sources.csv", lines.join("\n"));
  });
  function download(name, text) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" })); a.download = name; a.click(); }

  // ---------------------------------------------------------------- detail panel
  function select(id, scroll = true) {
    S.sel = id; const s = S.byId[id]; if (!s) return;
    history.replaceState(null, "", "#" + id);
    markSel();
    document.querySelectorAll("#tbl tbody tr").forEach(tr => tr.classList.toggle("sel", tr.dataset.id === id));
    if (scroll) scrollRowIntoTable(id);
    $("#panel-empty").hidden = true;
    const body = $("#panel-body"); body.hidden = false;
    const imgs = S.images[id] || [], supp = S.supp[id] || [];
    const simbadURL = `https://simbad.cds.unistra.fr/simbad/sim-coo?Coord=${s.ra}%20${s.dec >= 0 ? "%2B" : ""}${s.dec}&Radius=5&Radius.unit=arcsec`;
    const gaiaURL = `https://gea.esac.esa.int/archive/`;
    body.innerHTML = `
      <h2>${esc(s.name)}</h2>
      <div>${s.yso ? `<span class="badge yso">Young stellar object</span>` : s.ppd ? `<span class="badge ppd">Protoplanetary-disk host</span>` : ""}${s.debris ? `<span class="badge debris">${esc(s.debris)}</span>` : ""}
        ${s.otype ? `<span class="badge">SIMBAD: ${esc(s.otype)}</span>` : `<span class="badge">no SIMBAD name in CSV</span>`}</div>
      ${s.ppd_reason ? `<div class="muted" style="font-size:12.5px">${esc(s.ppd_reason)}</div>` : ""}
      <dl class="facts">
        ${s.diskatlas_name ? `<dt>diskatlas name</dt><dd>${esc(s.diskatlas_name)} <span class="muted">(${esc(s.diskatlas_id)})</span></dd>` : ""}
        ${s.diskatlas_name && s.main_id ? `<dt>SIMBAD name</dt><dd>${esc(s.main_id)}</dd>` : ""}
        ${s.common_name && s.common_name !== s.main_id ? `<dt>Common name</dt><dd>${esc(s.common_name)}</dd>` : ""}
        <dt>Gaia DR4 source_id</dt><dd>${s.source_id}</dd>
        <dt>RA, Dec (°)</dt><dd>${fmt(s.ra, 4)}, ${fmt(s.dec, 4)}</dd>
        <dt>l, b (°)</dt><dd>${fmt(s.l, 3)}, ${fmt(s.b, 3)}</dd>
        <dt>Parallax</dt><dd>${fmt(s.parallax, 3)} mas${s.dist ? ` (≈ ${fmt(s.dist, 0)} pc)` : ""}</dd>
        <dt>G</dt><dd>${fmt(s.gmag, 3)} mag</dd>
        <dt>RUWE</dt><dd>${fmt(s.ruwe, 3)}</dd>
      </dl>
      <div class="links"><a href="${simbadURL}" target="_blank" rel="noopener">SIMBAD (5″ cone)</a>${s.ppd && s.names && s.names.length ? `<a href="${arxivSearchURL(s.names)}" target="_blank" rel="noopener">arXiv</a>` : ""}<a href="${gaiaURL}" target="_blank" rel="noopener">Gaia archive</a></div>
      ${imgs.length ? `<div class="gallery${imgs.length > 1 ? " multi" : ""}">${imgs.map(p => `<figure><img src="${esc(p)}" alt="Gaia DR4 image of ${esc(s.name)}" loading="lazy"><figcaption>${esc(p.split("/").pop())}</figcaption></figure>`).join("")}</div>`
        : `<div class="noimg">No Gaia image found for this source in <code>data/images.json</code>.${Object.keys(S.images).length ? "" : " Upload the PNGs to the repository&#39;s <code>images/</code> folder; the site rebuilds automatically."}</div>`}
      ${supp.length ? `<details class="supp"><summary>Supplementary files (${supp.length})</summary>${supp.map(p => `<a href="${esc(p)}" download>${esc(p.split("/").pop())}</a>`).join("")}</details>` : ""}
      <div id="papers"></div>`;
    body.querySelectorAll(".gallery img").forEach(im => im.addEventListener("click", () => lightbox(im.src)));
    body.scrollTop = 0; $("#panel").scrollTop = 0;
    if (s.ppd) renderPapers(s);
  }

  // Bring the selected row into view inside the table's own scroll box only;
  // the page itself does not move.
  function scrollRowIntoTable(id) {
    const box = $(".table-scroll"), tr = $(`#tbl tbody tr[data-id="${id}"]`);
    if (!box || !tr) return;
    const head = $("#tbl thead").offsetHeight;
    const rowTop = tr.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
    const target = rowTop - head - (box.clientHeight - head - tr.offsetHeight) / 2;
    box.scrollTo({ top: Math.max(0, target), behavior: "smooth" });
  }

  function lightbox(src) {
    const d = document.createElement("div"); d.id = "lightbox"; d.innerHTML = `<img src="${src}">`;
    d.addEventListener("click", () => d.remove()); document.body.appendChild(d);
  }

  // ---------------------------------------------------------------- papers (arXiv)
  function arxivSearchURL(names) {
    const q = names.map(n => `"${n}"`).join(" OR ");
    return `https://arxiv.org/search/advanced?advanced=&terms-0-operator=AND&terms-0-term=${encodeURIComponent(q)}&terms-0-field=abstract&date-filter_by=date_range&date-from_date=${YEARS[0]}-01-01&date-to_date=${YEARS[1]}-12-31&size=200&order=-announced_date_first`;
  }
  function adsSearchURL(names) {
    const q = `(${names.map(n => `full:"${n}"`).join(" OR ")}) year:${YEARS[0]}-${YEARS[1]}`;
    return `https://ui.adsabs.harvard.edu/search/q=${encodeURIComponent(q)}&sort=date%20desc`;
  }
  function authorStr(p) {
    const a = p.authors || [];
    if (!a.length) return "";
    const last = x => x.split(" ").slice(-1)[0];
    if (p.n_authors > 2) return `${last(a[0])} et al.`;
    return a.map(last).join(" & ");
  }

  function renderPapers(s) {
    const box = $("#papers");
    const names = s.names || (s.common_name ? [s.common_name] : []);
    const links = names.length ? `<div class="muted" style="font-size:12px;margin-top:4px">Searched as ${names.map(n => `“${esc(n)}”`).join(", ")} ·
        <a href="${arxivSearchURL(names)}" target="_blank" rel="noopener">arXiv search</a> ·
        <a href="${adsSearchURL(names)}" target="_blank" rel="noopener">ADS full-text search</a></div>` : "";
    const P = S.papers[s.source_id];
    if (!names.length) {
      box.innerHTML = `<div class="papers-head"><h3>arXiv papers ${YEARS[0]}–${YEARS[1]}</h3></div><p class="muted">No common name to search arXiv with.</p>`;
      return;
    }
    if (!P) {
      box.innerHTML = `<div class="papers-head"><h3>arXiv papers ${YEARS[0]}–${YEARS[1]}</h3></div>${links}
        <p class="muted">Not searched yet — the GitHub Action fills this in on its next run.</p>`;
      return;
    }
    const st = { q: "", disk: false };
    const draw = () => {
      const q = st.q.toLowerCase();
      const list = (P.papers || []).filter(p => (!st.disk || p.disk) && (!q || `${p.title} ${(p.authors || []).join(" ")} ${p.journal_ref || ""} ${p.id}`.toLowerCase().includes(q)));
      let html = "", yr = null;
      for (const p of list) {
        if (p.year !== yr) { if (yr !== null) html += "</ol>"; yr = p.year; html += `<div class="yr">${yr}</div><ol class="refs">`; }
        const abs = `https://arxiv.org/abs/${p.id}`;
        const extra = [
          `<a href="${abs}" target="_blank" rel="noopener">arXiv:${esc(p.id)}</a>`,
          `<a href="https://arxiv.org/pdf/${p.id}" target="_blank" rel="noopener">PDF</a>`,
          p.doi ? `<a href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">DOI</a>` : "",
        ].filter(Boolean).join(" · ");
        html += `<li><a class="t" href="${abs}" target="_blank" rel="noopener">${esc(p.title)}</a>
          <div class="j">${esc(authorStr(p))}${p.journal_ref ? " · " + esc(p.journal_ref) : ""}${p.in_title ? ' · <span class="tag">in title</span>' : ""}${p.disk ? ' · <span class="tag">disk</span>' : ""}</div>
          <div class="j">${extra}</div></li>`;
      }
      if (yr !== null) html += "</ol>";
      $("#plist").innerHTML = html || `<p class="muted">No arXiv paper from ${YEARS[0]}–${YEARS[1]} names this target in its title or abstract.</p>`;
      $("#pn").textContent = `(${list.length})`;
    };
    box.innerHTML = `<div class="papers-head"><h3>arXiv papers ${YEARS[0]}–${YEARS[1]} <span class="muted" id="pn"></span></h3>
        <input id="pq" type="search" placeholder="Filter titles, authors…"><button class="ghost" id="pcsv">CSV</button></div>
      <label class="chk" style="font-size:12.5px;margin-top:6px"><input type="checkbox" id="pdisk"> Only papers whose abstract mentions a disk</label>
      ${links}
      <div id="plist"></div>`;
    draw();
    $("#pq").addEventListener("input", e => { st.q = e.target.value; draw(); });
    $("#pdisk").addEventListener("change", e => { st.disk = e.target.checked; draw(); });
    $("#pcsv").addEventListener("click", () => {
      const lines = ["date,arxiv_id,first_author,n_authors,title,journal_ref,doi,url"].concat((P.papers || []).map(p =>
        [p.date, p.id, (p.authors || [])[0], p.n_authors, p.title, p.journal_ref, p.doi, `https://arxiv.org/abs/${p.id}`]
          .map(v => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")));
      download(`arxiv_${(s.common_name || s.source_id).replace(/[^\w+-]+/g, "_")}.csv`, lines.join("\n"));
    });
  }

  // ---------------------------------------------------------------- controls
  document.querySelectorAll(".seg button").forEach(b => b.addEventListener("click", () => {
    document.querySelectorAll(".seg button").forEach(x => x.classList.toggle("on", x === b));
    S.frame = b.dataset.frame; drawMap();
  }));
  $("#only-ppd").addEventListener("change", e => { S.onlyPPD = e.target.checked; applyFilter(); drawTable(); });
  $("#search").addEventListener("input", e => { S.query = e.target.value.trim(); applyFilter(); drawTable(); });
  window.addEventListener("hashchange", () => { const h = decodeURIComponent(location.hash.slice(1)); if (h !== S.sel && S.byId[h]) select(h); });

  load();
})();
