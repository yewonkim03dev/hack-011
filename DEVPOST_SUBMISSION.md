# Devpost submission draft — CycleRoute AI

**Hackathon:** Arbiter Hacks V1
**Track:** Theme Track — Rethinking Waste
**Repository:** https://github.com/yewonkim03dev/hack-011
**Video:** https://youtu.be/7yl3dcgq9k8 (2:22, 1920×1080)
**Built with:** Python, Flask, OpenCV, NumPy, Pillow, NetworkX, SQLite, HTML/CSS/JavaScript

---

## Inspiration

Recycling does not fail at the bin. It fails at the two moments nobody is watching: when a
food-soiled bottle is dropped into a clean stream, and when a diesel truck drives a full
fixed loop to collect six half-empty bins.

We kept meeting the same pair of numbers. GAO's 2021 recycling review puts national
contamination — material collected for recycling that cannot actually be recycled — at
roughly 15–25 % (GAO-21-87). The Recycling Partnership's 2020 State of Curbside report gives
a 16.9 % average inbound contamination rate. At the same time, collection logistics are still
mostly static: same bins, same order, every week, regardless of what the sensors say.

So we built the loop that connects the two ends: a camera decides whether an item is worth
recycling and what to do with it, and a router decides whether a bin is worth a stop today.

## What it does

**CycleRoute AI** is one Flask application with two engines and a live dashboard.

**1. Waste contamination and polymer triage.** Upload a photo (or use one of six bundled
samples). The pipeline recovers the item's silhouette, measures transparency from the alpha
channel or from background-coloured holes inside the shape, measures gloss from local
brightness spikes, and runs Lab k-means inside the item so the largest colour cluster is the
body and the others are labelled as sleeve/print or residue/soil. From those measurements it
returns a resin class (PET, HDPE, aluminium, paper/carton, mixed) with softmax probabilities,
a 0–100 contamination risk, an operator action plan (rinse, de-label, flatten, separate, or
send to general waste), an avoided-CO₂e estimate discounted by recoverability, and an
annotated overlay marking exactly which pixels are sleeve and which are residue.

On the bundled sample of a bottle with its sleeve still on, it reports PET at 86.8 %
confidence, 72.7 % contamination (high), the sleeve at 24 % of the item and residue at 7 %,
and tells the operator to rinse and de-label. The same bottle rinsed and de-labelled scores
0 % contamination — the difference is measured, not asserted.

**2. Smart reverse-logistics optimisation.** A 7 × 9 street network with diagonal arterials
is built in NetworkX; every smart bin is snapped to an intersection and bin-to-bin distances
are shortest paths over the streets. The legacy fixed tour visits all 14 bins in id order.
The optimiser services only the bins that are due — fill above the trigger, contamination
alarm, or near overflow — and orders them with an exact Held-Karp dynamic programme. The
dashboard shows both tours on the same map with the delta table, a fill-trigger slider, and a
"sensor hour" simulator so the plan visibly reacts to new telemetry.

At the default 62 % trigger: **14 stops → 8 stops, 19.45 km → 6.60 km (−66.1 %),
98 min → 41 min, 2.56 L → 0.87 L diesel, 6.86 kg → 2.33 kg CO₂e, and bale purity 80.4 % →
91.7 % (+11.4 points)** because alerted bins are diverted out of the recycling bale instead
of being co-collected into it. Three runs a week: 38.6 km and 13.6 kg CO₂e avoided.

**3. API + audit trail.** `POST /api/analyze`, `GET /api/network`, `POST /api/network/tick`,
`GET /api/history` — every value in the UI comes from these endpoints, and each analysis is
persisted in SQLite.

## How we built it

* **Vision:** pure OpenCV + NumPy + Pillow. Silhouette by alpha or by median-border
  background distance, largest connected component, flood-fill hole closing. Transparency
  from alpha, gloss from `V − GaussianBlur(V)`, foreign regions from deterministic Lab
  k-means (seeded RNG) with cluster typing by chroma and lightness. Resin decision is a
  weighted cue model (transparency, gloss, body saturation/brightness, dominant-hue
  concentration, edge density, aspect, neck taper, foreign-cluster count) passed through a
  softmax, with material-specific handling such as "printed ink on fibre is not the same
  problem as label glue on PET".
* **Samples:** six waste items drawn procedurally with Pillow into RGBA images, so the
  alpha channel carries real transparency and a judge can run everything without a photo set.
* **Routing:** NetworkX graph, Dijkstra distance matrix, exact Held-Karp (2-opt fallback),
  polyline expansion for the map, diesel/CO₂e model, purity model that separates diverted
  contaminated mass from the bale.
* **App:** Flask app factory, blueprint-free single module, SQLite without an ORM, vanilla
  JS dashboard with an SVG map — no build step, no CDN, works offline.
* **Tests:** 42 `unittest` cases across vision, optimiser and API.
* **Assets:** screenshots rendered from live API responses with Pillow (`tools/render_shots.py`)
  and a 2:22 demo video assembled with ffmpeg from code-drawn frames
  (`tools/make_demo_video.py`), because the build container has no browser.

## Challenges we ran into

* **Telling "white" from "shiny".** Our first gloss metric counted every bright pixel, so a
  milky HDPE jug looked like an aluminium can. Measuring brightness *relative to a blurred
  version of itself* fixed it: a highlight is a local spike, a white body is not.
* **Segmenting contamination without a segmentation model.** A global hue threshold flagged
  the shading of a gradient body as "foreign". Seeded Lab k-means plus a body tolerance
  distance, a minimum cluster area, and a soil-versus-print rule (dark clusters = residue,
  saturated bright clusters = sleeve) made the type split usable.
* **JPEG killed our best signal.** Alpha-based transparency disappears when a PNG is
  re-encoded, and clear bottles then read as metal. We kept the fallback cues, lowered the
  reported confidence, documented the limitation, and wrote a test that asserts the honest
  behaviour rather than hiding it.
* **An empty truck is not a win.** With a high trigger the optimiser can legally return "no
  stops", which produces a suspicious 100 % saving. We force at least the fullest bin into
  the plan and test that.
* **No headless browser in the build container.** Screenshots are a hard requirement for a
  submission, so we rendered the dashboard from the API's own JSON with Pillow and shipped
  the renderer as part of the repo.
* **Video within 3 minutes.** Cutting the story to problem → triage → route → architecture →
  roadmap took more passes than the code did.

## Accomplishments that we're proud of

* A full loop that is **measurable end to end**: the same app proves a bottle is too dirty to
  bale and proves six bins did not need a truck, with numbers a plant manager could check.
* **No black boxes.** Every percentage on screen traces back to a pixel statistic; the code
  paths are short enough to read in a sitting.
* An exact optimiser (Held-Karp) rather than a hand-waved heuristic, verified never to be
  longer than the baseline at any of six trigger settings.
* 42 tests, all green, including the uncomfortable cases (corrupt bytes, blank images, JPEG
  without alpha, empty route).
* Reproducible assets: samples, screenshots and the demo video are all generated by code in
  the repository — no binary artefacts of unknown origin.

## What we learned

* Physical cues beat clever thresholds: transparency and gloss explained more of the waste
  stream than any single colour rule.
* Contamination is a *cost model*, not a badge. The moment risk discounts recoverable CO₂e,
  the triage output becomes a number an operator can act on.
* Logistics and material quality are the same problem. Skipping a bin saves diesel; skipping
  the *wrong* bin contaminates a bale. Routing on fill **and** contamination alerts is what
  turns both into a win.
* Honest limitations ("no alpha, no exact transparency") earn more trust than a confident
  wrong answer — and they make better tests.

## What's next

1. Measured mass: a bin scale or camera volume estimate instead of assumed item weights.
2. Per-bin contamination trend so the plan pre-empts an alert instead of reacting to it.
3. A small on-device CNN for resin classification, keeping the current measurements as
   explainable features beside it.
4. Multi-vehicle, capacity- and shift-constrained routing (OR-Tools), plus a driver view.
5. Resident feedback through a QR sticker: scan, get the triage verdict, see your rinsing
   actually change the number.

## Theme Track — the waste problem and how we would measure success

CycleRoute AI targets **recycling stream contamination and the collection logistics that make
it worse**: dirty or mixed material that downgrades or condemns a bale, and fixed collection
tours that burn diesel hauling half-empty bins while contaminated ones overflow. We would
measure success with four numbers that the app already computes, tracked per site over time:
(1) **bale purity delivered to the buyer**, in percentage points — we model 80.4 % → 91.7 %
(+11.4 pts) by diverting alerted bins and refusing high-risk items before baling;
(2) **rejected or downgraded loads per month**, the field counterpart of the risk score,
expected to fall as pre-baling triage removes residue-heavy items;
(3) **diesel litres and CO₂e per tonne collected** — modelled at 2.56 L → 0.87 L and
6.86 kg → 2.33 kg CO₂e per tour (−66 % distance) — which is directly measurable from odometer
and fuel records; and
(4) **stops per serviced tonne**, i.e. collection productivity. In production each of these
would be logged per route with the same SQLite history the prototype already keeps, so a
pilot can be judged after four to six weeks against the pre-installation baseline rather than
against a screenshot.

---

### Submission checklist

- [x] Public code repository (code, tests, docs, samples, video pipeline)
- [x] Demo video 2:22 with English captions (`docs/demo.mp4`)
- [x] Video uploaded to YouTube (unlisted) → https://youtu.be/7yl3dcgq9k8
- [x] Repository visibility switched to **public**
- [x] Devpost form filled with the sections above and track = Theme Track
- [x] Submitted to Arbiter Hacks V1 — project page: https://devpost.com/software/cycleroute-ai
