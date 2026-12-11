/* CycleRoute AI dashboard - vanilla JS, no build step. */
const CFG = window.CYCLEROUTE || { samples: [], materials: {} };
const $ = (sel) => document.querySelector(sel);

const state = { threshold: Number($('#thr').value), busy: false };

/* ------------------------------------------------------------------ utils */
async function api(path, opts) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: 'bad json' }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

const pct = (x) => `${Math.round(x * 100)}%`;
const num = (x, d = 1) => Number(x).toFixed(d);

/* --------------------------------------------------------------- triage UI */
function renderSamples() {
  const box = $('#samples');
  box.innerHTML = '';
  CFG.samples.forEach((s) => {
    const b = document.createElement('button');
    b.className = 'sample';
    b.dataset.id = s.id;
    b.innerHTML = `<img src="${s.url}" alt="${s.note}" /><span>${s.note}</span>`;
    b.onclick = () => analyseSample(s.id, b);
    box.appendChild(b);
  });
}

async function analyseSample(id, el) {
  document.querySelectorAll('.sample').forEach((n) => n.classList.remove('active'));
  el.classList.add('active');
  $('#result').className = 'result';
  $('#result').innerHTML = '<p class="spinner">analysing…</p>';
  try {
    const data = await api('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sample: id }),
    });
    renderReport(data);
    loadHistory();
  } catch (err) {
    $('#result').innerHTML = `<p class="notes">${err.message}</p>`;
  }
}

async function analyseFile(file) {
  $('#result').className = 'result';
  $('#result').innerHTML = '<p class="spinner">analysing…</p>';
  const fd = new FormData();
  fd.append('image', file);
  try {
    const data = await api('/api/analyze', { method: 'POST', body: fd });
    renderReport(data);
    loadHistory();
  } catch (err) {
    $('#result').innerHTML = `<p class="notes">${err.message}</p>`;
  }
}

function gauge(risk, band) {
  const colour = band === 'low' ? '#2fd4b0' : band === 'moderate' ? '#ffb64d' : '#ff5c5c';
  const r = 34, cx = 39, cy = 40;
  const a = Math.PI * (1 - risk / 100);
  const x = cx + r * Math.cos(a), y = cy - r * Math.sin(a);
  return `<svg class="gauge" viewBox="0 0 78 46">
    <path d="M5 40 A34 34 0 0 1 73 40" fill="none" stroke="#1a2433" stroke-width="8" stroke-linecap="round"/>
    <path d="M5 40 A34 34 0 0 1 ${x.toFixed(1)} ${y.toFixed(1)}" fill="none" stroke="${colour}" stroke-width="8" stroke-linecap="round"/>
    <text x="39" y="38" text-anchor="middle" fill="${colour}" font-size="13" font-weight="600">${Math.round(risk)}</text>
  </svg>`;
}

function renderReport(d) {
  const mats = Object.entries(d.probabilities).sort((a, b) => b[1] - a[1]);
  const label = CFG.materials[d.material]?.label || d.material;
  const bars = mats
    .map(
      ([k, v], i) => `<div class="bar ${i === 0 ? 'top' : ''}">
        <span>${CFG.materials[k]?.label?.split(' (')[0] || k}</span>
        <span class="track"><span class="fill" style="width:${(v * 100).toFixed(1)}%"></span></span>
        <span class="val">${(v * 100).toFixed(1)}%</span>
      </div>`
    )
    .join('');
  const actions = d.actions
    .map((a) => `<li><span class="ic">✓</span><span><b>${a.title}</b><small>${a.text}</small></span></li>`)
    .join('');
  const notes = d.notes.length ? `<p class="notes">${d.notes.join(' ')}</p>` : '';
  $('#result').className = 'result';
  $('#result').innerHTML = `
    <div class="report">
      <div>
        <img class="overlay" src="data:image/png;base64,${d.overlay_png_b64}" alt="analysis overlay" />
        <p class="co2" style="margin-top:8px">overlay: silhouette, sleeve/print, residue</p>
      </div>
      <div>
        <div class="verdict">
          <strong>${label}</strong>
          <span class="conf">confidence ${pct(d.confidence)}</span>
        </div>
        <div class="bars">${bars}</div>
        <div class="risk">
          ${gauge(d.contamination_pct, d.risk_band)}
          <div class="risk-text">
            <strong>Contamination ${num(d.contamination_pct)}%</strong>
            <span>${d.risk_band.toUpperCase()} · label ${pct(d.features.label_ratio)} · residue ${pct(d.features.residue_ratio)}</span>
          </div>
        </div>
        <ul class="actions">${actions}</ul>
        <p class="co2">Avoided <b>${num(d.co2e_saved_g)} g CO₂e</b> · assumed mass ${num(d.weight_kg * 1000, 0)} g · risk-discounted recoverability</p>
        ${notes}
      </div>
    </div>`;
}

/* --------------------------------------------------------------- routing UI */
function renderMap(net) {
  const svg = $('#map');
  const S = 520, pad = 22;
  const W = net.network.width_km || 1;
  const H = net.network.height_km || 1;
  const sx = (S - pad * 2) / W;
  const sy = (S * 0.72 - pad * 2) / H;
  const px = (x) => pad + x * sx;
  const py = (y) => S * 0.72 - pad - y * sy;
  const path = (poly) => poly.map((p, i) => `${i ? 'L' : 'M'}${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(' ');

  let out = `<rect x="0" y="0" width="${S}" height="${S * 0.72}" fill="#0a1018" rx="10"/>`;
  net.network.edges.forEach(([a, b]) => {
    out += `<line x1="${px(a[0])}" y1="${py(a[1])}" x2="${px(b[0])}" y2="${py(b[1])}" stroke="#17222f" stroke-width="3" stroke-linecap="round"/>`;
  });
  out += `<path d="${path(net.baseline.route.polyline)}" fill="none" stroke="#5b6d86" stroke-width="2" stroke-dasharray="5 5" opacity="0.85"/>`;
  out += `<path d="${path(net.optimised.route.polyline)}" fill="none" stroke="#2fd4b0" stroke-width="3.2" stroke-linejoin="round" stroke-linecap="round"/>`;

  const stops = new Set(net.optimised.route.stops);
  net.bins.forEach((b) => {
    const served = stops.has(b.id);
    const colour = b.alert ? '#ff5c5c' : served ? '#2fd4b0' : '#3d4f66';
    const r = 4 + (b.fill / 100) * 4.5;
    out += `<circle cx="${px(b.x)}" cy="${py(b.y)}" r="${r}" fill="${colour}" opacity="${served || b.alert ? 1 : 0.55}" stroke="#0a1018" stroke-width="1.5"/>`;
    if (b.fill >= 85) out += `<text x="${px(b.x)}" y="${py(b.y) - 9}" text-anchor="middle" font-size="8.5" fill="#9fb2c8">${b.fill}%</text>`;
  });
  out += `<rect x="${px(net.depot.x) - 6}" y="${py(net.depot.y) - 6}" width="12" height="12" rx="3" fill="#ffffff"/>`;
  out += `<text x="${px(net.depot.x) + 10}" y="${py(net.depot.y) + 4}" font-size="8.5" fill="#8ea0b8">depot</text>`;
  svg.innerHTML = out;
}

function renderCompare(net) {
  const b = net.baseline, o = net.optimised;
  const row = (name, x, y, delta, good = 'down', fmt = num) => {
    const d = delta === null ? '—' : `${delta > 0 ? '+' : ''}${fmt(delta)}`;
    const cls = delta === null || Math.abs(delta) < 1e-9 ? '' : (good === 'down' ? (delta < 0 ? 'pos' : 'neg') : (delta > 0 ? 'pos' : 'neg'));
    return `<tr><td>${name}</td><td>${fmt(x)}</td><td>${fmt(y)}</td><td class="${cls}">${d}</td></tr>`;
  };
  $('#compare').innerHTML = [
    row('Stops', b.stops, o.stops, o.stops - b.stops, 'down', (v) => v),
    row('Distance (km)', b.distance_km, o.distance_km, o.distance_km - b.distance_km, 'down'),
    row('Drive time (min)', b.drive_min, o.drive_min, o.drive_min - b.drive_min, 'down'),
    row('Diesel (L)', b.fuel_l, o.fuel_l, o.fuel_l - b.fuel_l, 'down', (v) => num(v, 2)),
    row('CO₂e (kg)', b.co2_kg, o.co2_kg, o.co2_kg - b.co2_kg, 'down', (v) => num(v, 2)),
    row('Bale purity (%)', b.purity_pct, o.purity_pct, o.purity_pct - b.purity_pct, 'up'),
    row('Collected (kg)', b.collected_kg, o.collected_kg, o.collected_kg - b.collected_kg, 'up'),
  ].join('');
}

function renderKpis(net) {
  const s = net.savings;
  $('#kpi-distance').textContent = `${num(s.distance_pct)}%`;
  $('#kpi-distance-sub').textContent = `${num(s.distance_km)} km per run · ${num(s.weekly_km)} km/week`;
  $('#kpi-co2').textContent = `${num(s.weekly_co2_kg)} kg`;
  $('#kpi-purity').textContent = `+${num(s.purity_pts)} pt`;
  $('#kpi-stops').textContent = `${s.stops}`;
  $('#kpi-stops-sub').textContent = `${net.skipped.length} bins not due · ${net.serviced.length} serviced`;
}

async function loadNetwork(threshold = state.threshold) {
  const data = await api(`/api/network?threshold=${encodeURIComponent(threshold)}`);
  renderMap(data);
  renderCompare(data);
  renderKpis(data);
}

/* ---------------------------------------------------------------- history */
async function loadHistory() {
  const data = await api('/api/history?limit=8');
  const rows = data.items
    .map(
      (it) => `<tr>
        <td>${it.id}</td>
        <td>${it.filename || it.source}</td>
        <td>${CFG.materials[it.material]?.label || it.material}</td>
        <td>${pct(it.confidence)}</td>
        <td><span class="pill ${it.risk_band}">${num(it.contamination_pct)}%</span></td>
        <td>${num(it.co2e_saved_g)} g</td>
        <td>${it.action_codes.join(' · ')}</td>
      </tr>`
    )
    .join('');
  $('#history').innerHTML = rows || '<tr><td colspan="7">no analyses yet</td></tr>';
  $('#logsum').textContent = `${data.summary.analyses} runs · ${num(data.summary.co2e_saved_g_total / 1000, 2)} kg CO₂e`;
}

/* ------------------------------------------------------------------ wiring */
$('#thr').addEventListener('input', (e) => {
  state.threshold = Number(e.target.value);
  $('#thrval').textContent = `${state.threshold}%`;
});
$('#thr').addEventListener('change', () => loadNetwork());

$('#tick').onclick = async () => {
  const data = await api('/api/network/tick', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ threshold: state.threshold }),
  });
  renderMap(data); renderCompare(data); renderKpis(data);
};
$('#reset').onclick = async () => {
  const data = await api('/api/network/reset', { method: 'POST' });
  renderMap(data); renderCompare(data); renderKpis(data);
};

$('#pick').onclick = () => $('#file').click();
$('#file').onchange = (e) => e.target.files[0] && analyseFile(e.target.files[0]);
const dz = $('#dropzone');
['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('hot'); }));
['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('hot'); }));
dz.addEventListener('drop', (e) => {
  const f = e.dataTransfer.files[0];
  if (f) analyseFile(f);
});

/* ------------------------------------------------------------------- boot */
renderSamples();
loadNetwork();
loadHistory();
api('/api/health').then((h) => {
  $('#health').textContent = `engine: ${h.engine.vision} · ${h.engine.routing}`;
}).catch(() => {});
