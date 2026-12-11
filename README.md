# CycleRoute AI

**Contamination-aware reverse logistics for recyclables.**
Photos in, a sorting decision and a truck route out — one Flask app, two engines, no external model calls.

[Arbiter Hacks V1](https://arbiter-hacks-v1.devpost.com/) · **Theme Track — Rethinking Waste**

![CycleRoute AI](docs/screenshots/cover.png)

![Dashboard](docs/screenshots/dashboard.png)

---

## Why this exists

Recycling does not usually fail because people throw things away. It fails because what
arrives at the sorting facility is too dirty, too mixed, or too little to justify a truck.

* Municipal contamination is not a corner case: GAO's 2021 recycling review reports the
  national contamination rate — material collected for recycling that cannot be recycled —
  at roughly **15–25 %** ([GAO-21-87](https://www.gao.gov/assets/gao-21-87.pdf)).
* The Recycling Partnership's 2020 State of Curbside Recycling report puts average
  **inbound contamination at 17 % by weight**
  ([report](https://recyclingpartnership.org/www/wp-content/uploads/dlm_uploads/2020/02/2020-State-of-Curbside-Recycling.pdf)).
* At the same time collection is usually run on a **fixed weekly tour**: every bin, in the
  same order, whether it is overflowing or 20 % full. Half-empty bins cost diesel, crowded
  bins contaminate the street, and one food-soiled bottle can downgrade a whole bale.

CycleRoute AI attacks both ends of that chain in a single loop:

1. **Before the bin** — tell the resident or the sorting line what an item actually is, how
   contaminated it is, and what to do with it (rinse / de-label / flatten / separate / bin it).
2. **On the road** — decide which bins are worth a stop today and in which order, and show
   the measured difference against the fixed tour.

## What it does

### 1. Waste contamination & polymer triage (OpenCV + NumPy + Pillow)

Upload a photo (or pick one of six built-in samples). The pipeline runs real image
processing on the pixels:

| Step | What is measured | Why it matters |
| --- | --- | --- |
| Silhouette | alpha channel when present, otherwise background statistics from the border ring, largest connected component, hole filling | separates item from backdrop without a detector model |
| Transparency | mean alpha inside the item, or background-coloured holes inside the silhouette for opaque formats | clear PET versus opaque HDPE |
| Gloss | pixels much brighter than a blurred version of themselves (local specular spikes) | metal cans and wet film vs matte fibre |
| Foreign regions | Lab **k-means** over the item; the largest cluster is the body, other clusters are typed by chroma/brightness into **sleeve/print** and **residue/soil** | label glue and food soil are the two contamination classes operators care about |
| Shape | bounding box, fill ratio, aspect, neck taper | bottle / can / carton silhouettes |

From those measurements it returns:

* **resin class** — PET, HDPE, aluminium can, paper/carton, mixed — with a softmax over
  per-class cue scores (not a lookup table),
* **contamination risk 0–100** with a band (`low` / `moderate` / `high` / `severe`),
  computed from label coverage, residue coverage, hue mixture, number of foreign clusters
  and surface gloss, with a material-specific tolerance (printed ink on a carton is not the
  same problem as label glue on PET),
* **an action plan** — rinse and drain, remove label and cap, flatten, separate by resin, or
  route to general waste,
* **avoided CO₂e** — material emission factor × assumed mass × a recoverability discount
  derived from the risk score,
* **an annotated overlay** (silhouette, sleeve/print, residue) and a thumbnail, both PNG.

Example (built-in sample `pet_bottle_labeled`):

```
material        PET   (86.8 % softmax)
contamination   72.7 %   high  · label 24 % · residue 7 %
actions         rinse and drain · remove label and cap
avoided CO2e    16.3 g  (28 g bottle, risk-discounted)
supporting      transparency 43 % · gloss 5.1 % · 3 foreign clusters
```

### 2. Smart reverse-logistics optimiser (NetworkX + exact TSP)

* A 7 × 9 intersection **road network** (0.30 km blocks, plus six diagonal arterials) is built
  as a `networkx` graph. Every smart bin is snapped to an intersection.
* Bin-to-bin distances are **shortest paths over the street graph**, not straight lines.
* The **baseline** is the legacy fixed tour: every bin, in id order.
* The **optimised** tour services only bins that are due — fill ≥ trigger, or a contamination
  alert, or fill ≥ critical — and orders them with an **exact Held-Karp dynamic programme**
  (2-opt above 13 stops).
* Both tours are costed with the same diesel model, so the delta is honest: distance, drive
  time (18 km/h + 2.4 min dwell per stop), litres, CO₂e, collected kg, bale purity.

Contaminated (alerted) bins are diverted to the contaminated stream in the optimised plan,
so they stop diluting the recycling bale — that is where the purity gain comes from.

Live scenario at the default 62 % trigger:

| Metric | Fixed tour | CycleRoute | Δ |
| --- | --- | --- | --- |
| Stops | 14 | 8 | **−6** |
| Distance | 19.45 km | 6.60 km | **−12.85 km (−66.1 %)** |
| Drive time | 98 min | 41 min | **−57 min** |
| Diesel | 2.56 L | 0.87 L | **−1.69 L** |
| CO₂e | 6.86 kg | 2.33 kg | **−4.53 kg** |
| Bale purity | 80.4 % | 91.7 % | **+11.4 pts** |

Over three runs a week that is **38.6 km and 13.6 kg CO₂e** avoided by *not* driving to six
bins that did not need a truck. Raise the trigger to 88 % and the same page shows 5 stops,
13.45 km saved and +11.8 purity points — the plan is a function of the sensor state, not a
number baked into the UI.

### 3. Dashboard + REST API (Flask, SQLite)

`python app.py` serves a single-page dashboard: sample gallery, drag-and-drop upload,
annotated overlay, probability bars, risk gauge, action list, live route map, threshold
slider, a sensor-tick simulator and the analysis log. Every value on the page is fetched
from the API below; nothing is hard-coded in the front end.

## Architecture

```
                    ┌──────────────────────────────────────────────┐
  browser  ────────►│  Flask app (app.py)                          │
  curl / tests      │                                              │
                    │  POST /api/analyze ──► cycleroute/vision.py  │
                    │        │                 · silhouette        │
                    │        │                 · alpha / gloss     │
                    │        │                 · Lab k-means       │
                    │        │                 · resin softmax     │
                    │        │                 · risk → actions    │
                    │        ▼                                     │
                    │  SQLite history (cycleroute/store.py)        │
                    │                                              │
                    │  GET  /api/network ──► cycleroute/optimizer  │
                    │        │                 · road graph        │
                    │        │                 · Held-Karp TSP     │
                    │        ▼                 · diesel model      │
                    │  JSON: baseline vs optimised + polylines     │
                    └──────────────────────────────────────────────┘
```

| Path | Purpose |
| --- | --- |
| `app.py` | Flask app factory, routes, error handling |
| `cycleroute/vision.py` | image analysis, classification, risk, overlay rendering |
| `cycleroute/optimizer.py` | road network, tours, KPIs, sensor simulation |
| `cycleroute/samples.py` | procedural sample library (RGBA, real transparency) |
| `cycleroute/store.py` | SQLite history |
| `cycleroute/config.py` | material factors, thresholds, bin layout — one place to tune |
| `cycleroute/templates`, `cycleroute/static` | dashboard UI |
| `tests/` | 42 unit tests (`unittest`, also runs under `pytest`) |
| `tools/render_shots.py` | renders the dashboard screenshots from live API responses |
| `tools/make_demo_video.py` | builds `docs/demo.mp4` (ffmpeg + Pillow) |

## Quickstart

```bash
git clone https://github.com/yewonkim03dev/hack-011.git
cd hack-011
python -m pip install -r requirements.txt
python app.py            # http://127.0.0.1:5055
```

Analyse the bundled samples from the command line:

```bash
curl -s -X POST localhost:5055/api/analyze \
     -H 'Content-Type: application/json' \
     -d '{"sample":"pet_bottle_labeled"}' | python -m json.tool | head -30

curl -s -X POST localhost:5055/api/analyze -F image=@my-bottle.jpg
```

## API

| Method | Route | Body / query | Returns |
| --- | --- | --- | --- |
| `GET` | `/api/health` | — | version, sample/bin counts, engine |
| `GET` | `/api/samples` | — | sample metadata + image URLs |
| `GET` | `/api/samples/<name>.png` | — | sample image |
| `POST` | `/api/analyze` | multipart `image` (+ optional `weight_kg`) or JSON `{sample}` / `{image_b64}` | full triage report, persisted, `201` |
| `GET` | `/api/history` | `?limit=20` | last analyses + aggregate summary |
| `GET` | `/api/network` | `?threshold=62` | bins, baseline tour, optimised tour, savings, road network |
| `POST` | `/api/network/tick` | `{threshold}` | simulated sensor hour → new plan |
| `POST` | `/api/network/reset` | — | reset the scenario |

Error contract: `400` bad input, `404` unknown sample/route, `413` upload over 12 MB,
`422` image that cannot be analysed. All errors are JSON: `{"error": "..."}`.

Sample response (trimmed):

```json
{
  "material": "PET",
  "confidence": 0.8675,
  "probabilities": {"PET": 0.8675, "MIXED": 0.061, "ALUMINUM_CAN": 0.047, "PAPER_CARTON": 0.013, "HDPE": 0.012},
  "contamination_pct": 72.7,
  "risk_band": "high",
  "actions": [{"code": "rinse", "title": "Rinse and drain", "text": "..."}],
  "co2e_saved_g": 16.3,
  "features": {"transparency": 0.4275, "specular": 0.0507, "label_ratio": 0.2366, "residue_ratio": 0.0685, "...": "..."},
  "overlay_png_b64": "iVBORw0KGgo...",
  "thumb_png_b64": "iVBORw0KGgo..."
}
```

## Tests

```bash
python -m unittest discover -s tests -t . -v
# Ran 42 tests in ~3s — OK
```

What they cover:

* **vision** — every built-in sample is classified as designed; contamination lands inside its
  expected band; a labelled bottle risks ≥ 25 points more than a rinsed one; clean PET is
  recognised *because* it is see-through and the opaque jug is not; actions follow material and
  risk; CO₂e scales with the material factor and with a caller-supplied weight; JPEG (no alpha)
  still returns a verdict and does not claim see-through; corrupt bytes, blank images and
  unknown samples are rejected.
* **optimiser** — road graph is connected and every edge weight equals its geometric length;
  the optimised tour is **never longer** than the baseline at any trigger (20…98 %); it visits
  exactly the required bins, no duplicates, no depot in the stop list; a higher trigger never
  adds stops; alerts pull a nearly-empty bin into the plan; the tour is continuous, starts and
  ends at the depot, and its polyline length matches the reported km; diesel/CO₂e arithmetic
  and the weekly factor are checked; the sensor tick is monotone and reproducible.
* **API** — index renders, health, sample listing/image/404, analyse by id and by upload, sample
  and body validation, weight override, history persistence and limit validation, network
  thresholds and validation, tick/reset, JSON 404 for unknown API routes.

Measured runtime on a laptop-class container: **~79 ms** per image analysis (640 × 640),
**~4 ms** per route optimisation (14 bins, exact TSP).

## Design decisions and honest limitations

* **No ML model.** Every number comes from documented image statistics, so a judge (or an
  operator) can trace a verdict back to pixels. The trade-off is that resin separation relies on
  cues that a genuinely trained classifier would learn: on a **JPEG without an alpha channel the
  exact transparency signal is unavailable**, and the pipeline falls back to gloss/hue/hollow
  cues with lower confidence. PNG (with alpha) is the recommended input for clear plastics.
* **Samples are synthetic.** The six demo items are drawn procedurally (Pillow) so the repo is
  self-contained and the test suite is deterministic; they are illustrations, not a dataset.
  The pipeline is photo-agnostic and works on uploads — the JPEG test exercises that path.
* **CO₂e factors are indicative**, assembled from EPA WARM-style material factors and aluminium
  primary-vs-recycled deltas. They live in `cycleroute/config.py` so they can be replaced with
  local factors without touching logic.
* **The campus and its bins are a simulation.** 14 bins, fills and purities are configured, and
  the sensor tick is a deterministic stand-in for real fill sensors; the optimiser itself is
  exact and would run unchanged on live telemetry.
* **Screenshots are rendered from the API**, not captured from a browser: the build container
  has no headless browser, so `tools/render_shots.py` drives the Flask test client and paints
  the same layout with Pillow. The web UI renders the identical JSON.

## What's next

1. Swap the assumed mass for **on-device weight/volume estimates** (bin scale, camera-assisted
   volume) so CO₂e per item becomes measured rather than assumed.
2. Add a **contamination trend per bin** table so a route can pre-empt an alert before a bin
   overflows.
3. Replace heuristic resin scoring with a **small on-device CNN** trained on labelled waste
   photos, keeping the current measurements as explainable features.
4. Multi-vehicle routing with capacity + shift constraints (Held-Karp → OR-Tools), and a
   driver-facing turn-by-turn view.
5. Resident feedback loop: return the triage verdict by QR sticker so the person who rinsed the
   bottle sees the difference.

## Demo video

`docs/demo.mp4` — 2 min 22 s, 1920×1080, English captions: problem, triage demo, route
before/after, architecture, roadmap.

## License

MIT — see [LICENSE](LICENSE).

## References

* GAO, *Recycling: Building on Existing Federal Efforts Could Help Address Cross-Cutting
  Challenges* (GAO-21-87), 2021 — national contamination estimated at 15–25 %.
* The Recycling Partnership, *2020 State of Curbside Recycling Report* — 16.9 % average inbound
  contamination.
* EPA WARM v16 material factors (order-of-magnitude values used in `config.py`).
