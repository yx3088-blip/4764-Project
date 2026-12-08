'use strict';
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (n) => n == null ? 'Unknown' : new Intl.NumberFormat('en-US', {maximumFractionDigits: 1}).format(n);
const sourceNumber = new Intl.NumberFormat('en-US', {maximumFractionDigits: 2});
const time = (s) => new Date(s).toLocaleString('en-US', {timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
const timeSec = (s) => new Date(s).toLocaleString('en-US', {timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit'});

let state, currentView = 'overview', token = sessionStorage.getItem('pantry-token') || '', lastSignature = '', activeAction = null, loading = false;
let noticeTimer, coachResult = null, coachSignature = '', coachLoading = false;
let nutriMode = 'today', trendMetric = 'caffeine_mg';
let tlStatus = 'all', tlSlot = 'all';
let calView = 'week', calAnchorDay = '', calData = null;
let qlState = {cat: 'sodas', itemId: 'coca_cola', variantId: 'classic', amount: 355, portionLabel: 'US Can · 12 oz / 355 ml', shelfLane: 1, shelfUnits: 1};

const ui = new PantryUI.Session();

const ICON_CATALOG = {
  coffee: {emoji: '☕', label: 'Coffee'},
  tea: {emoji: '🍵', label: 'Tea'},
  soda: {emoji: '🥤', label: 'Soda'},
  snack: {emoji: '🍪', label: 'Snack'},
  protein: {emoji: '💪', label: 'Protein'},
  water: {emoji: '💧', label: 'Water'},
  fruit: {emoji: '🍎', label: 'Fruit'},
  energy: {emoji: '⚡', label: 'Energy'},
  milk: {emoji: '🥛', label: 'Dairy'},
  pantry: {emoji: '🥫', label: 'Pantry'},
  meal: {emoji: '🍱', label: 'Meal'},
  boba: {emoji: '🧋', label: 'Boba'},
  juice: {emoji: '🧃', label: 'Juice'},
};
const PICKER_KEYS = ['coffee', 'tea', 'soda', 'snack', 'protein', 'water', 'fruit', 'energy', 'milk', 'pantry'];

// [key, label, unit, decimals, polarity, icon, domainClass, gaugeSpan]
const BIO_METRICS = [
  ['resting_hr_bpm', 'Resting HR', 'bpm', 1, 'lower_good', '❤️', 'heart', 14],
  ['hrv_ms', 'HRV (SDNN)', 'ms', 1, 'higher_good', '〰️', 'hrv', 24],
  ['spo2_pct', 'Blood Oxygen', '%', 1, 'higher_good', '🫁', 'spo2', 3],
  ['wrist_temp_delta_c', 'Wrist Temp Δ', '°C', 2, 'abs_warn', '🌡️', 'temp', 0.6],
  ['steps', 'Steps', '', 0, 'higher_good', '👟', 'activity', 6000],
  ['active_kcal', 'Active Burn', 'kcal', 0, 'higher_good', '🔥', 'activity', 450],
  ['weight_kg', 'Body Weight', 'kg', 1, 'neutral', '⚖️', 'weight', 2],
  ['sleep_hours', 'Sleep', 'h', 1, 'higher_good', '🌙', 'sleep', 2.5],
];

function greetingText() {
  const hour = Number(new Date().toLocaleString('en-US', {timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23'}));
  if (hour < 12) return 'Good morning.';
  if (hour < 17) return 'Good afternoon.';
  return 'Good evening.';
}

function nyNowParts() {
  const d = new Date();
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/New_York',
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(d);
  const map = Object.fromEntries(parts.map(p => [p.type, p.value]));
  return {day: `${map.year}-${map.month}-${map.day}`, hour: map.hour, minute: map.minute};
}

function nyOffsetForDay(dayStr) {
  const [y, m, d] = dayStr.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  const tzName = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', timeZoneName: 'shortOffset'}).formatToParts(dt)
    .find(p => p.type === 'timeZoneName')?.value || 'GMT-5';
  const match = tzName.match(/GMT([+-]\d+)/);
  const hrs = match ? Number(match[1]) : -5;
  const sign = hrs >= 0 ? '+' : '-';
  return `${sign}${String(Math.abs(hrs)).padStart(2, '0')}:00`;
}

function addDays(dayStr, delta) {
  const [y, m, d] = dayStr.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + delta));
  return dt.toISOString().slice(0, 10);
}

function formatDayShort(dayStr) {
  const [y, m, d] = dayStr.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d, 12));
  return dt.toLocaleDateString('en-US', {timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric'});
}

function iconEmoji(key) {
  return (ICON_CATALOG[key] || ICON_CATALOG.pantry).emoji;
}

function iconClass(key) {
  return ICON_CATALOG[key] ? 'icon-' + key : 'icon-pantry';
}

function themeClass(key) {
  return ICON_CATALOG[key] ? 'theme-' + key : 'theme-pantry';
}

function findProductIcon(name) {
  if (!state) return 'pantry';
  const lane = state.lanes.find(l => l.product && l.product.name === name);
  if (lane?.product?.icon) return lane.product.icon;
  const item = state.intake?.find(i => i.product?.name === name && i.product?.icon);
  return item?.product?.icon || 'pantry';
}

function renderIconPicker() {
  const picker = $('#icon-picker');
  if (!picker) return;
  picker.innerHTML = PICKER_KEYS.map(key => {
    const item = ICON_CATALOG[key];
    return `<button type="button" class="icon-option icon-${key}" role="radio" aria-checked="false" data-icon-choice="${key}"><span>${item.emoji}</span><span>${item.label}</span></button>`;
  }).join('');
}

function selectIcon(key) {
  const chosen = PICKER_KEYS.includes(key) ? key : 'pantry';
  $('#product-icon').value = chosen;
  document.querySelectorAll('#icon-picker .icon-option').forEach(btn => {
    btn.setAttribute('aria-checked', String(btn.dataset.iconChoice === chosen));
  });
  renderProductPreview();
}

function syncLaneTabs(laneId) {
  const id = String(laneId);
  $('#product-lane').value = id;
  document.querySelectorAll('#lane-tabs .lane-tab').forEach(btn => {
    const active = btn.dataset.lanePick === id;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', String(active));
  });
}

function notice(message, error = false) {
  const banner = $('#banner');
  banner.textContent = message;
  banner.hidden = false;
  banner.classList.toggle('error', error);
  clearTimeout(noticeTimer);
  if (!error) noticeTimer = setTimeout(() => { banner.hidden = true; }, 5500);
}

async function api(path, body, signal) {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: {'Content-Type': 'application/json', ...(token ? {Authorization: 'Bearer ' + token} : {})},
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  const value = await response.json();
  if (response.status === 401) {
    $('#auth').hidden = false;
    $('#content').hidden = true;
    throw new Error(value.error);
  }
  if (!response.ok) throw new Error(value.error || 'Request failed');
  return value;
}

function updateHeading() {
  const titles = {
    overview: [greetingText(), state?.settings?.auto_log
      ? 'Passive sensing is ON — shelf grabs update your nutrition & AI pulse automatically.'
      : 'Your shelf tracks stock passively. Confirm items below or toggle Passive Auto-Log.'],
    calendar: ['Intake & Biometric Calendar.', 'Click any time slot to quick-log a drink, snack, or meal alongside your Apple Watch data.'],
    products: ['My Pantry.', 'Snap a nutrition label once, pick an icon, and restock anytime.'],
    activity: ['Shelf timeline.', 'Every grab, restock, and auto-logged intake recorded by your rack.'],
    settings: ['Preferences & goals.', 'Tune zero-friction tracking, caffeine cutoffs, and daily targets.'],
  };
  $('#page-title').textContent = titles[currentView][0];
  $('#page-subtitle').textContent = titles[currentView][1];
}

function view(name) {
  currentView = name;
  document.querySelectorAll('.view').forEach(el => { el.hidden = el.id !== 'view-' + name; });
  document.querySelectorAll('.nav').forEach(el => {
    el.classList.toggle('active', el.dataset.view === name);
    if (el.dataset.view === name) el.setAttribute('aria-current', 'page');
    else el.removeAttribute('aria-current');
  });
  updateHeading();
  window.scrollTo(0, 0);
  if (name === 'products') fillProduct();
  if (name === 'settings') fillSettings();
  if (name === 'calendar') loadCalendar();
}

function actionButton(e, action, text, secondary = false) {
  return `<button type="button" data-event="${esc(e.id)}" data-action="${action}" class="${secondary ? 'secondary' : ''}">${text}</button>`;
}

function renderNutritionRings() {
  const s = state.settings || {};
  const t = state.totals || {};
  const rings = [
    {key: 'calories', label: 'Energy', unit: 'kcal', goal: s.calorie_limit_kcal ?? 2000, isGoal: s.calorie_limit_kcal != null, missing: 'unknown_calories_items', cls: 'energy'},
    {key: 'caffeine_mg', label: 'Caffeine', unit: 'mg', goal: s.caffeine_limit_mg ?? 400, isGoal: s.caffeine_limit_mg != null, missing: 'unknown_caffeine_items', cls: 'caffeine'},
    {key: 'sugar_g', label: 'Sugar', unit: 'g', goal: s.sugar_limit_g ?? 36, isGoal: s.sugar_limit_g != null, missing: 'unknown_sugar_items', cls: 'sugar'},
  ];
  const r = 34;
  const circ = 2 * Math.PI * r;
  $('#totals').innerHTML = rings.map(ring => {
    const val = Number(t[ring.key] || 0);
    const goal = Math.max(1, Number(ring.goal || 1));
    const ratio = Math.min(1, Math.max(0, val / goal));
    const offset = circ * (1 - ratio);
    const over = val > ring.goal && ring.goal > 0;
    const unknown = Number(t[ring.missing] || 0);
    return `<div class="ring-card">
      <div class="ring-wrap">
        <svg class="ring-svg" viewBox="0 0 84 84" aria-hidden="true">
          <circle class="ring-track" cx="42" cy="42" r="${r}"/>
          <circle class="ring-fill ${over ? 'over' : ring.cls}" cx="42" cy="42" r="${r}" stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"/>
        </svg>
        <div class="ring-center"><strong>${fmt(val)}</strong><span>${ring.unit}</span></div>
      </div>
      <span class="ring-label">${ring.label}</span>
      <span class="ring-sub">${ring.isGoal ? 'Goal' : 'Ref'} ${fmt(ring.goal)} ${ring.unit}</span>
      ${unknown ? `<span class="ring-unknown">+ ${fmt(unknown)} item unlisted</span>` : ''}
    </div>`;
  }).join('');
}

function renderTrendChart() {
  const days = state.trend_7d || [];
  const cfg = {
    caffeine_mg: {label: 'Caffeine', unit: 'mg', ref: state.settings?.caffeine_limit_mg ?? 400},
    calories: {label: 'Energy', unit: 'kcal', ref: state.settings?.calorie_limit_kcal ?? 2000},
    sugar_g: {label: 'Sugar', unit: 'g', ref: state.settings?.sugar_limit_g ?? 36},
  }[trendMetric];
  const vals = days.map(d => Number(d[trendMetric] || 0));
  const avg = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
  const peak = Math.max(1, cfg.ref * 0.6, ...vals, avg);
  const h = 135;
  const avgY = h - (avg / peak) * 105;
  const refY = Math.max(12, h - (cfg.ref / peak) * 105);

  const bars = days.map((d, i) => {
    const v = vals[i];
    const barH = Math.max(3, (v / peak) * 105);
    const x = i * 48 + 18;
    const y = h - barH;
    const isToday = i === days.length - 1;
    const cls = v > cfg.ref ? 'trend-bar over' : isToday ? 'trend-bar today' : 'trend-bar';
    return `<rect class="${cls}" x="${x}" y="${y.toFixed(1)}" width="24" height="${barH.toFixed(1)}" rx="5"/>
      <text class="trend-val" x="${x + 12}" y="${Math.max(11, y - 4).toFixed(1)}" text-anchor="middle">${v > 0 ? fmt(v) : ''}</text>
      <text class="trend-label" x="${x + 12}" y="${h + 18}" text-anchor="middle">${esc(d.label)}</text>`;
  }).join('');

  $('#trend-chart').innerHTML = `
    <svg class="trend-svg" viewBox="0 0 360 165" role="img" aria-label="7-day ${cfg.label} trend">
      <line x1="10" y1="${h}" x2="352" y2="${h}" stroke="#e4e2d8"/>
      <line class="trend-avg-line" x1="10" y1="${avgY.toFixed(1)}" x2="352" y2="${avgY.toFixed(1)}"/>
      ${cfg.ref <= peak ? `<line class="trend-ref-line" x1="10" y1="${refY.toFixed(1)}" x2="352" y2="${refY.toFixed(1)}"/>` : ''}
      ${bars}
    </svg>
    <div class="trend-legend">
      <span>7-day avg: <strong>${fmt(avg)} ${cfg.unit}</strong></span>
      <span>Threshold: <strong>${fmt(cfg.ref)} ${cfg.unit}</strong></span>
    </div>`;
}

function renderIntakeChips(sources) {
  $('#intake-source-empty').hidden = Boolean(sources.length);
  $('#intake-source-chips').hidden = !sources.length;
  $('#intake-source-chips').innerHTML = sources.map(source => {
    const key = findProductIcon(source.name);
    const macros = [
      source.totals.unknown_calories_items >= source.units
        ? '<span class="macro-tag unlisted">kcal unlisted</span>'
        : `<span class="macro-tag">${sourceNumber.format(source.totals.calories)} kcal</span>`,
      source.totals.unknown_sugar_items >= source.units
        ? '<span class="macro-tag unlisted">sugar unlisted</span>'
        : `<span class="macro-tag">${sourceNumber.format(source.totals.sugar_g)} g sugar</span>`,
      source.totals.unknown_caffeine_items >= source.units
        ? '<span class="macro-tag unlisted">caffeine unlisted</span>'
        : `<span class="macro-tag">${sourceNumber.format(source.totals.caffeine_mg)} mg caff</span>`,
    ].join('');
    return `<div class="source-chip">
      <div class="source-chip-main">
        <span class="slot-medallion small-icon ${esc(iconClass(key))}" aria-hidden="true">${iconEmoji(key)}</span>
        <div>
          <strong>${esc(source.name)}</strong>
          <small>${sourceNumber.format(source.units)} item${source.units === 1 ? '' : 's'}</small>
        </div>
      </div>
      <div class="source-chip-macros">${macros}</div>
    </div>`;
  }).join('');
}

function renderShelfDots(count, maxShown = 6) {
  if (count == null) return '<span class="small">Weight mismatch — tap Action required above</span>';
  const totalSlots = Math.max(maxShown, Math.min(count, 8));
  const shownFilled = Math.min(count, totalSlots);
  const dots = [];
  for (let i = 0; i < totalSlots; i++) {
    dots.push(`<span class="item-dot ${i < shownFilled ? 'filled' : ''}" aria-hidden="true"></span>`);
  }
  if (count > totalSlots) dots.push(`<span class="dot-more">+${count - totalSlots}</span>`);
  return dots.join('');
}

function renderShelf() {
  $('#lanes').innerHTML = state.lanes.map(l => {
    if (!l.product) {
      return `<article class="shelf-slot empty-slot">
        <span class="slot-medallion" aria-hidden="true">＋</span>
        <div class="slot-info">
          <div class="slot-meta"><span class="slot-tag">Slot 0${l.id}</span><span>Empty</span></div>
          <h3>Add a pantry staple</h3>
          <div class="slot-weight">Snap a label once to start tracking</div>
        </div>
        <div class="slot-right">
          <button type="button" class="secondary slot-edit" data-setup="${l.id}">Set up</button>
        </div>
      </article>`;
    }
    const low = l.count != null && l.count <= state.settings.low_stock;
    const statusText = l.count == null ? 'Check weight' : low ? '<span class="low-badge">Low stock</span>' : 'In stock';
    const key = l.product.icon || 'pantry';
    return `<article class="shelf-slot ${esc(themeClass(key))}${low ? ' low' : ''}">
      <span class="slot-medallion ${esc(iconClass(key))}" aria-hidden="true">${iconEmoji(key)}</span>
      <div class="slot-info">
        <div class="slot-meta"><span class="slot-tag">Slot 0${l.id}</span><span>${statusText}</span></div>
        <h3>${esc(l.product.name)}</h3>
        <div class="dot-stack">${renderShelfDots(l.count)}</div>
        <div class="slot-weight">${fmt(l.weight_g)} g on shelf · ${fmt(l.product.unit_g)} g each</div>
      </div>
      <div class="slot-right">
        <div class="slot-count-badge">${l.count ?? '—'}<span>${l.count == null ? 'review' : 'left'}</span></div>
        <button type="button" class="secondary slot-edit" data-setup="${l.id}">Edit</button>
      </div>
    </article>`;
  }).join('');
}

function currentCoachSig() {
  if (!state) return '';
  return JSON.stringify({
    day: state.day,
    totals: state.totals,
    hc: state.health_context?.updated_at,
    preset: state.health_context?.preset,
    autoLog: state.settings?.auto_log,
    cutoff: state.settings?.caffeine_cutoff,
    limits: [state.settings?.caffeine_limit_mg, state.settings?.calorie_limit_kcal, state.settings?.sugar_limit_g],
  });
}

function renderWearable() {
  const hc = state.health_context;
  if (!hc) return;
  const ahAvail = Boolean(state.apple_health?.available);
  $('#preset-apple-btn').hidden = !ahAvail;
  $('#wearable-preset-label').textContent = hc.label || 'Custom';

  const burnBadge = $('#wearable-burn-badge');
  if (hc.today.basal_kcal != null) {
    burnBadge.hidden = false;
    burnBadge.textContent = `Total burn ~${Math.round(hc.today.active_kcal + hc.today.basal_kcal).toLocaleString('en-US')} kcal`;
  } else {
    burnBadge.hidden = true;
  }

  document.querySelectorAll('.wearable-card .segmented-control button').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.preset === hc.preset);
  });

  const numFmt = (v, d) => new Intl.NumberFormat('en-US', {maximumFractionDigits: d}).format(v);
  $('#wearable-metrics').innerHTML = BIO_METRICS.map(([key, label, unit, decimals, polarity, icon, domainCls, span]) => {
    const val = hc.today[key];
    const base = hc.baseline_7d[key];
    const delta = val - base;
    const sign = delta > 0 ? '+' : '';
    let stateCls = '';
    if (polarity === 'abs_warn') {
      if (Math.abs(delta) >= 0.25) stateCls = 'warn';
    } else if (Math.abs(delta) > 0.01) {
      if (polarity === 'lower_good') stateCls = delta > 0 ? 'warn' : 'good';
      else if (polarity === 'higher_good') stateCls = delta > 0 ? 'good' : 'warn';
    }
    const deltaStr = Math.abs(delta) < 0.01 ? 'on 7d avg' : `${sign}${numFmt(delta, decimals)} vs 7d`;
    const norm = Math.max(-1, Math.min(1, delta / span));
    const cx = (70 + norm * 56).toFixed(1);
    return `<div class="bio-tile ${domainCls} ${stateCls}">
      <div class="bio-head"><span>${label}</span><span class="bio-icon-badge" aria-hidden="true">${icon}</span></div>
      <strong class="bio-val">${numFmt(val, decimals)}${unit ? ' ' + unit : ''}</strong>
      <svg class="gauge-svg" viewBox="0 0 140 22" aria-hidden="true">
        <line class="gauge-track" x1="10" y1="11" x2="130" y2="11"/>
        <line class="gauge-mid" x1="70" y1="3" x2="70" y2="19"/>
        <line class="gauge-bar" x1="70" y1="11" x2="${cx}" y2="11"/>
        <circle class="gauge-dot" cx="${cx}" cy="11" r="6"/>
      </svg>
      <span class="bio-pill ${stateCls}">${deltaStr}</span>
    </div>`;
  }).join('');
  const wf = $('#wearable-form');
  if (wf && !wf.contains(document.activeElement)) {
    for (const [key] of BIO_METRICS) {
      if (wf.elements[key]) wf.elements[key].value = hc.today[key];
    }
  }
}

function renderCoachResult() {
  const out = $('#coach-output');
  const card = $('#coach-card');
  if (!coachResult) return;
  const r = coachResult;
  const status = ['optimal', 'watch', 'alert'].includes(r.status) ? r.status : 'optimal';
  card.dataset.status = status;

  const labels = {optimal: 'Optimal', watch: 'Watch', alert: 'Alert'};
  const engineLabel = r.engine === 'gemini' ? 'Gemini LLM' : 'Local rule engine';
  const baseLabel = r.baseline_source === 'historical_pantry_avg' ? 'real intake history' : '7-day baseline';

  const score = Number(r.evidence?.score ?? (status === 'optimal' ? 90 : status === 'watch' ? 72 : 54));
  const sr = 38;
  const scirc = 2 * Math.PI * sr;
  const soffset = scirc * (1 - Math.max(0, Math.min(1, score / 100)));

  const bridge = r.evidence?.bridge;
  const bridgeHtml = bridge ? `
    <div class="bridge-grid">
      <div class="bridge-card">
        <span class="bridge-tag">${esc(bridge.shelf.tag)}</span>
        <strong class="bridge-val">${esc(bridge.shelf.value)}</strong>
        <span class="bridge-detail">${esc(bridge.shelf.detail)}</span>
      </div>
      <div class="bridge-arrow" aria-hidden="true">→</div>
      <div class="bridge-card">
        <span class="bridge-tag">${esc(bridge.body.tag)}</span>
        <strong class="bridge-val">${esc(bridge.body.value)}</strong>
        <span class="bridge-detail">${esc(bridge.body.detail)}</span>
      </div>
      <div class="bridge-arrow" aria-hidden="true">→</div>
      <div class="bridge-card verdict">
        <span class="bridge-tag">${esc(bridge.verdict.tag)}</span>
        <strong class="bridge-val">${esc(bridge.verdict.value)}</strong>
        <span class="bridge-detail">${esc(bridge.verdict.detail)}</span>
      </div>
    </div>` : '';

  out.innerHTML = `
    <div class="hero-top-grid">
      <div class="score-ring-box" aria-label="Daily alignment score ${score} out of 100">
        <svg class="score-svg" viewBox="0 0 96 96" aria-hidden="true">
          <circle class="score-track" cx="48" cy="48" r="${sr}"/>
          <circle class="score-fill" cx="48" cy="48" r="${sr}" stroke-dasharray="${scirc.toFixed(2)}" stroke-dashoffset="${soffset.toFixed(2)}"/>
        </svg>
        <div class="score-center"><strong>${score}</strong><span>Score</span></div>
      </div>
      <div>
        <div class="coach-badges">
          <span class="status-badge ${esc(status)}">${labels[status]}</span>
          <span class="signal-tag">${esc(r.metabolism_signal)}</span>
        </div>
        <p class="coach-headline">${esc(r.headline)}</p>
        <p class="coach-summary">${esc(r.trend_summary)}</p>
      </div>
    </div>
    ${bridgeHtml}
    <div class="coach-columns">
      <div class="coach-block">
        <h3>Why this happened</h3>
        <ul>${(r.key_drivers || []).map(item => `<li>${esc(item)}</li>`).join('')}</ul>
      </div>
      <div class="coach-block">
        <h3>What to do next</h3>
        <ul>${(r.recommendations || []).map(item => `<li>${esc(item)}</li>`).join('')}</ul>
      </div>
    </div>
    <p class="coach-meta">Analyzed by ${engineLabel} · compared against your ${baseLabel}</p>`;
}

function renderCoachState() {
  const geminiOn = Boolean(state.ai_coach?.gemini_enabled);
  $('#coach-engine').textContent = geminiOn ? `Gemini · ${state.ai_coach.model}` : 'Local rule engine';
  const sig = currentCoachSig();
  if (!coachResult && !coachLoading) {
    runCoachAnalysis(true);
    return;
  }
  const stale = Boolean(coachSignature && sig !== coachSignature);
  if (stale && !geminiOn && !coachLoading) {
    runCoachAnalysis(true);
    return;
  }
  $('#coach-stale').hidden = !stale;
}

async function runCoachAnalysis(quiet = false) {
  if (coachLoading || !state) return;
  coachLoading = true;
  const btn = $('#analyze-btn');
  btn.disabled = true;
  if (!quiet) btn.textContent = 'Analyzing…';
  try {
    const result = await api('/api/insights/analyze', {day: state.day});
    coachResult = result;
    coachSignature = currentCoachSig();
    $('#coach-stale').hidden = true;
    renderCoachResult();
  } catch (error) {
    if (!quiet) notice(error.message, true);
  } finally {
    coachLoading = false;
    btn.disabled = false;
    btn.textContent = '↻ Refresh Insight';
  }
}

async function askShelf(question) {
  if (!state) return;
  const btn = $('#ask-btn');
  const box = $('#ask-answer');
  btn.disabled = true;
  btn.textContent = '…';
  try {
    const res = await api('/api/insights/ask', {question, day: state.day});
    box.hidden = false;
    box.dataset.tone = res.tone || 'info';
    box.innerHTML = `<div>${esc(res.answer)}</div>
      <div class="ask-answer-meta">
        ${res.recommended_slot ? `<span class="ask-rec-pill">Suggested: ${esc(res.recommended_slot)}</span>` : ''}
        <span>Answered by ${res.engine === 'gemini' ? 'Gemini LLM' : 'Shelf Decision Engine'}</span>
      </div>`;
  } catch (e) {
    notice(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Ask';
  }
}

function renderTimeline() {
  if (!state) return;
  const filtered = state.events.filter(e => {
    if (tlStatus !== 'all' && e.status !== tlStatus) return false;
    if (tlSlot !== 'all' && String(e.lane_id) !== tlSlot) return false;
    return true;
  });
  $('#history').innerHTML = filtered.length
    ? filtered.map(e => {
        const deltaG = fmt(Math.abs(e.payload.after_g - e.payload.before_g));
        const deltaCls = e.kind === 'removal' ? 'delta-neg' : 'delta-pos';
        return `<div class="history-row">
          <div><strong>${iconEmoji(e.product.icon)} ${esc(e.product.name)}</strong><small>Slot ${e.lane_id} · ${esc(e.payload.source)}</small></div>
          <div><span class="${deltaCls}">${e.kind === 'removal' ? '−' : '+'}${deltaG} g</span><small>${timeSec(e.payload.captured_at)}</small></div>
          <div class="history-status"><span class="tl-badge ${esc(e.status)}">${esc(e.status)}</span>${e.related ? '<small>Linked return</small>' : ''}${e.status === 'consumed' ? ` <button type="button" class="secondary undo-btn" data-undo="${esc(e.id)}">Undo</button>` : ''}</div>
        </div>`;
      }).join('')
    : '<p class="small">No shelf activity matches the selected filters.</p>';
}

function render() {
  $('#auth').hidden = true;
  $('#content').hidden = false;
  $('#connection').textContent = 'Synced ' + new Date().toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
  $('#mode').textContent = state.mode === 'demo' ? 'Interactive Demo' : 'Live Shelf Hardware';
  $('#simulator').hidden = state.mode !== 'demo';
  $('#day').value = state.day;
  if (!calAnchorDay) calAnchorDay = state.day;
  updateHeading();

  const autoLog = Boolean(state.settings.auto_log);
  const autoWidget = $('#auto-log-widget');
  autoWidget.dataset.active = String(autoLog);
  $('#autolog-icon').textContent = autoLog ? '⚡' : '✋';
  $('#autolog-mode-chip').textContent = autoLog ? 'Live · Zero-Friction' : 'Manual Confirm';
  $('#autolog-desc').textContent = autoLog
    ? 'Zero-friction tracking active — grabs auto-log, quick put-backs (≤ 2 min) auto-cancel, and restocks auto-update stock.'
    : 'Every shelf grab pauses in Action Required until you confirm it. Turn ON for zero-friction automatic logging.';
  $('#autolog-state-text').textContent = autoLog ? 'ON' : 'OFF';
  $('#auto-log-toggle').setAttribute('aria-checked', String(autoLog));

  renderShelf();

  const pending = state.events.filter(e => ['pending', 'review'].includes(e.status));
  $('#review-strip').hidden = pending.length === 0;
  $('#pending-count').textContent = pending.length;
  $('#pending').innerHTML = pending.map(e => `
    <article class="event">
      <div class="event-top">
        <strong>${iconEmoji(e.product.icon)} ${esc(e.product.name)}</strong>
        <span class="pill">${e.status === 'review' ? 'Check count' : e.kind === 'removal' ? 'Removed' : 'Added'}</span>
      </div>
      <p>Slot ${e.lane_id} · ${e.units == null ? fmt(Math.abs(e.payload.after_g - e.payload.before_g)) + ' g change' : e.units + ' item' + (e.units === 1 ? '' : 's')} · ${time(e.payload.captured_at)}</p>
      <div class="event-actions">
        ${e.status === 'review' ? actionButton(e, 'review', 'Review count') : e.kind === 'removal' ? actionButton(e, 'consume', 'Confirm consumed') : actionButton(e, 'refill', 'Restock') + (state.events.some(r => PantryUI.canReturn(r, e)) ? actionButton(e, 'return', 'Returned', true) : '')}
        ${actionButton(e, 'dismiss', e.kind === 'removal' ? 'Not eaten' : 'Ignore', true)}
      </div>
    </article>`).join('');

  const recentAuto = autoLog
    ? state.events.filter(e => e.status === 'consumed' || e.status === 'refill' || (e.status === 'returned' && e.kind === 'addition')).slice(0, 4)
    : [];
  const recentEl = $('#recent-auto');
  recentEl.hidden = !recentAuto.length;
  recentEl.innerHTML = recentAuto.length
    ? `<h3>Recently auto-handled</h3>` + recentAuto.map(e => {
        const verb = e.status === 'refill' ? 'Restocked' : e.status === 'returned' ? 'Auto-returned' : 'Logged';
        const actionHtml = e.status === 'consumed'
          ? `<button type="button" class="secondary undo-btn" data-undo="${esc(e.id)}">Undo</button>`
          : `<span class="tl-badge ${esc(e.status)}">${verb}</span>`;
        return `
        <div class="auto-row">
          <div><strong>${iconEmoji(e.product.icon)} ${esc(e.product.name)}</strong><small>Slot ${e.lane_id} · ${e.units} item(s) · ${verb} · ${time(e.payload.captured_at)}</small></div>
          ${actionHtml}
        </div>`;
      }).join('')
    : '';

  renderNutritionRings();
  renderIntakeChips(state.intake_sources ?? []);
  renderTrendChart();

  const buckets = Array(8).fill(0);
  state.intake.forEach(i => {
    const hour = Number(new Date(i.consumed_at).toLocaleString('en-US', {timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23'}));
    buckets[Math.floor(hour / 3)] += i.units;
  });
  const totalUnits = buckets.reduce((a, b) => a + b, 0);
  if (totalUnits === 0) {
    $('#chart').innerHTML = '<div class="chart-empty">No intake rhythm yet — grab an item from the shelf or use + Quick Log.</div>';
  } else {
    const peak = Math.max(1, ...buckets);
    $('#chart').innerHTML = `<svg class="chart" viewBox="0 0 360 92" role="img" aria-label="Confirmed items every three hours: ${buckets.map((v, i) => `${i * 3}:00, ${fmt(v)} items`).join('; ')}"><line x1="0" y1="64" x2="360" y2="64"/>${buckets.map((v, i) => `<rect x="${i * 45 + 10}" y="${64 - v / peak * 50}" width="22" height="${v / peak * 50}" rx="4"/><text x="${i * 45 + 7}" y="84">${String(i * 3).padStart(2, '0')}:00</text>`).join('')}</svg>`;
  }

  const ruleAlerts = (state.rules || [])
    .filter(r => r.enabled && r.triggered && ['dashboard', 'both'].includes(r.action))
    .map(r => `Rule "${r.name}" triggered (${r.status_label}): ${fmt(r.current)} / ${fmt(r.threshold)} ${r.unit}`);
  const allNotices = [...(state.notices || []), ...ruleAlerts];
  $('#notices').innerHTML = allNotices.map(n => `<p class="notice">${esc(n)}</p>`).join('');

  const push = state.notifications;
  const ntfyCfg = state.ntfy_config || {};
  const ntfyTarget = ntfyCfg.topic ? `${ntfyCfg.server}/${ntfyCfg.topic}` : 'ntfy';
  $('#ntfy-status').textContent = push.enabled
    ? `Phone alerts connected (${ntfyTarget} · ${push.pending} queued).${push.retrying ? ' Retrying delivery.' : ''}`
    : 'Phone alerts are not configured yet. Enter an ntfy topic below.';
  const testButton = $('#ntfy-test');
  testButton.disabled = !push.enabled || testButton.hasAttribute('aria-busy');
  const clearButton = $('#ntfy-clear');
  if (clearButton) clearButton.hidden = !push.enabled;
  const ntfyForm = $('#ntfy-form');
  if (ntfyForm && !ntfyForm.contains(document.activeElement)) {
    if (ntfyForm.elements.server) ntfyForm.elements.server.value = ntfyCfg.server || 'https://ntfy.sh';
    if (ntfyForm.elements.topic) ntfyForm.elements.topic.value = ntfyCfg.topic || '';
    if (ntfyForm.elements.token) {
      ntfyForm.elements.token.placeholder = ntfyCfg.has_token
        ? 'Token saved (leave blank to keep)'
        : 'Leave blank for public topic';
    }
  }
  const webhookEl = $('#ah-webhook-url');
  if (webhookEl) webhookEl.textContent = `${location.origin}/api/apple-health/sync`;
  $('#intake-push-status').textContent = state.label_extraction
    ? 'Smart label scanning and Gemini summaries are active.'
    : 'Manual label entry and local rule analysis are active.';
  $('#label-config').textContent = state.label_extraction
    ? 'Snap or choose a label photo — Gemini fills the fields for your quick review.'
    : 'Choose a photo for reference, or fill in the label fields below.';

  const ah = state.apple_health;
  $('#apple-health-status').textContent = ah?.available
    ? `Apple Health synced: ${ah.source_name} (${ah.days_count} days: ${ah.date_range[0]} → ${ah.date_range[1]})`
    : 'Apple Health export not imported yet (using local presets).';

  renderTimeline();

  $('#devices').innerHTML = state.devices.length
    ? state.devices.map(d => `<p class="small"><strong>${esc(d.id)}</strong> · Last event ${time(d.seen)} · Seq ${d.seq}</p>`).join('')
    : '<p class="small">No physical rack boards connected yet.</p>';

  const chosen = $('#sim-lane').value;
  $('#sim-lane').innerHTML = state.lanes.map(l => `<option value="${l.id}">${l.id} · ${esc(l.product?.name || 'Empty slot')}</option>`).join('');
  $('#sim-lane').value = chosen;
  if (state.simulation) {
    $('#offline').dataset.sim = state.simulation.offline ? 'reconnect' : 'offline';
    $('#offline').textContent = state.simulation.offline ? '↻ Reconnect & Sync' : 'Go Offline';
    $('#queue-status').textContent = state.simulation.offline
      ? `Offline (${state.simulation.queued} queued)`
      : `Online · ${state.simulation.queued} queued`;
  }

  renderWearable();
  renderCoachState();
  renderRules();
  if (currentView === 'calendar') loadCalendar();
}

async function refresh(force = false) {
  if (loading) return;
  loading = true;
  try {
    const next = await api('/api/state' + ui.dayQuery());
    const signature = JSON.stringify(next);
    state = next;
    if (force || signature !== lastSignature) {
      render();
      lastSignature = signature;
    } else {
      $('#connection').textContent = 'Synced ' + new Date().toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
    }
  } catch (e) {
    $('#connection').textContent = 'Connection unavailable';
    notice(e.message, true);
  } finally {
    loading = false;
  }
}

/* --- My Pantry Live Preview & Dynamic Basis Fields --- */
function updateBasisFields() {
  const basis = $('#product-basis').value;
  $('#basis-extra-grid').hidden = basis === 'per_item';
  $('#servings-wrap').hidden = basis !== 'per_serving';
  $('#net-g-wrap').hidden = basis !== 'per_100g';
  renderProductPreview();
}

function renderProductPreview() {
  const form = $('#product-form');
  if (!form) return;
  const laneId = Number(form.elements.lane_id.value || 1);
  const icon = $('#product-icon').value || 'pantry';
  const name = form.elements.name.value.trim() || 'Your pantry item';
  const unitG = Number(form.elements.unit_g.value || 0);
  const count = form.elements.count.value === '' ? 0 : Number(form.elements.count.value);
  const basis = form.elements.basis.value;
  const servings = Number(form.elements.servings.value || 1);
  const netG = Number(form.elements.net_g.value || unitG || 100);
  const factor = basis === 'per_serving' ? servings : basis === 'per_100g' ? netG / 100 : 1;

  const cal = form.elements.calories.value === '' ? null : Number(form.elements.calories.value) * factor;
  const sug = form.elements.sugar_g.value === '' ? null : Number(form.elements.sugar_g.value) * factor;
  const caf = form.elements.caffeine_mg.value === '' ? null : Number(form.elements.caffeine_mg.value) * factor;

  $('#slot-live-preview').innerHTML = `<article class="shelf-slot ${esc(themeClass(icon))}">
    <span class="slot-medallion ${esc(iconClass(icon))}" aria-hidden="true">${iconEmoji(icon)}</span>
    <div class="slot-info">
      <div class="slot-meta"><span class="slot-tag">Slot 0${laneId}</span><span>Preview</span></div>
      <h3>${esc(name)}</h3>
      <div class="dot-stack">${renderShelfDots(count)}</div>
      <div class="slot-weight">${unitG ? fmt(count * unitG) + ' g total · ' + fmt(unitG) + ' g each' : 'Enter weight per item'}</div>
    </div>
    <div class="slot-right"><div class="slot-count-badge">${count}<span>left</span></div></div>
  </article>`;

  $('#slot-macro-preview').innerHTML = `
    <span class="macro-tag">Per item: ${cal == null ? 'kcal ?' : fmt(cal) + ' kcal'}</span>
    <span class="macro-tag">${sug == null ? 'sugar ?' : fmt(sug) + ' g sugar'}</span>
    <span class="macro-tag">${caf == null ? 'caffeine ?' : fmt(caf) + ' mg caff'}</span>`;
}

function fillProduct() {
  ui.invalidateLabel();
  if (!state) return;
  const form = $('#product-form');
  const laneId = Number(form.elements.lane_id.value);
  syncLaneTabs(laneId);
  const lane = state.lanes[laneId - 1];
  const p = lane.product || {};
  ['name', 'unit_g', 'basis', 'servings', 'net_g', 'calories', 'sugar_g', 'caffeine_mg'].forEach(k => {
    form.elements[k].value = p[k] ?? (k === 'basis' ? 'per_item' : '');
  });
  selectIcon(p.icon || 'pantry');
  form.elements.count.value = lane.count ?? '';
  form.elements.reviewed.checked = false;
  $('#label-status').textContent = '';
  $('#photo').value = '';
  $('#extract').disabled = true;
  $('#photo-preview').hidden = true;
  updateBasisFields();
}

function fillSettings() {
  if (!state) return;
  for (const [k, v] of Object.entries(state.settings)) {
    const el = $('#settings-form').elements[k];
    if (!el) continue;
    if (el.type === 'checkbox') el.checked = Boolean(v);
    else el.value = v ?? '';
  }
  renderRules();
}

/* --- Automation Rules Builder & Renderer --- */
const RULE_NUTRIENT_META = {
  caffeine_mg: {icon: '☕', label: 'Caffeine', unit: 'mg', def: 400},
  water_ml: {icon: '💧', label: 'Water', unit: 'ml', def: 2000},
  sugar_g: {icon: '🍬', label: 'Sugar', unit: 'g', def: 36},
  calories: {icon: '🔥', label: 'Calories', unit: 'kcal', def: 2000},
  protein_g: {icon: '💪', label: 'Protein', unit: 'g', def: 90},
};

const RULE_TEMPLATES = [
  {id: 'tpl-caff-daily', btn: '☕ Daily Caffeine + Cutoff', name: 'Daily Caffeine Guardrail', nutrient: 'caffeine_mg', condition: 'max', threshold: 400, window: 'daily', use_cutoff: true, cutoff: '15:00', action: 'both'},
  {id: 'tpl-caff-hour', btn: '⚡ Hourly Caffeine Burst', name: 'Hourly Caffeine Burst Cap', nutrient: 'caffeine_mg', condition: 'max', threshold: 150, window: 'hourly', use_cutoff: false, cutoff: '', action: 'both'},
  {id: 'tpl-water', btn: '💧 Daily Water Goal', name: 'Daily Hydration Goal', nutrient: 'water_ml', condition: 'min', threshold: 2000, window: 'daily', use_cutoff: false, cutoff: '', action: 'dashboard'},
  {id: 'tpl-sugar', btn: '🍬 Daily Sugar Cap', name: 'Daily Added Sugar Cap', nutrient: 'sugar_g', condition: 'max', threshold: 36, window: 'daily', use_cutoff: false, cutoff: '', action: 'both'},
  {id: 'tpl-sugar-wk', btn: '📊 Weekly Sugar Budget', name: 'Weekly Sugar Budget', nutrient: 'sugar_g', condition: 'max', threshold: 250, window: 'weekly', use_cutoff: false, cutoff: '', action: 'dashboard'},
  {id: 'tpl-cal', btn: '🔥 Daily Calorie Budget', name: 'Daily Calorie Target', nutrient: 'calories', condition: 'max', threshold: 2100, window: 'daily', use_cutoff: false, cutoff: '', action: 'dashboard'},
  {id: 'tpl-pro', btn: '💪 Daily Protein Target', name: 'Daily Protein Goal', nutrient: 'protein_g', condition: 'min', threshold: 90, window: 'daily', use_cutoff: false, cutoff: '', action: 'dashboard'},
  {id: 'tpl-night', btn: '🌙 Late-Night Snack Cutoff', name: 'No Late-Night Calories', nutrient: 'calories', condition: 'max', threshold: 2500, window: 'daily', use_cutoff: true, cutoff: '21:30', action: 'push'},
];

function renderRules() {
  const tplBox = $('#rule-templates');
  if (tplBox && !tplBox.childElementCount) {
    tplBox.innerHTML = RULE_TEMPLATES.map(t =>
      `<button type="button" class="rule-tpl-btn" data-rule-tpl="${t.id}">${esc(t.btn)}</button>`
    ).join('');
  }
  const listEl = $('#rules-list');
  if (!listEl || !state) return;
  const rules = state.rules || [];
  if (!rules.length) {
    listEl.innerHTML = '<p class="small">No automation rules yet. Pick a template above or click + New Rule.</p>';
    return;
  }
  const actionLabels = {both: 'Banner + Push', dashboard: 'Dashboard Alert', push: 'Phone Push (ntfy)'};
  const winLabels = {hourly: 'Hourly (60m)', daily: 'Daily', weekly: 'Weekly (7d)'};
  listEl.innerHTML = rules.map(r => {
    const meta = RULE_NUTRIENT_META[r.nutrient] || {icon: '⚙️', label: r.nutrient, unit: ''};
    const op = r.condition === 'min' ? '≥ Goal' : '> Cap';
    const pct = Math.max(0, Math.min(100, Number(r.progress_pct || 0)));
    const barW = Math.round(pct * 2);
    return `<article class="rule-card ${esc(r.status || '')}">
      <div class="rule-card-top">
        <div class="rule-title-row">
          <span class="rule-icon-badge" aria-hidden="true">${meta.icon}</span>
          <div>
            <h3>${esc(r.name)}</h3>
            <div class="rule-clauses">
              <span class="rule-clause">${esc(meta.label)} ${op} ${fmt(r.threshold)} ${esc(r.unit)}</span>
              <span class="rule-clause win">${esc(winLabels[r.window] || r.window)}</span>
              ${r.use_cutoff && r.cutoff ? `<span class="rule-clause cutoff">Cutoff ${esc(r.cutoff)} NY</span>` : ''}
              <span class="rule-clause action">🔔 ${esc(actionLabels[r.action] || r.action)}</span>
            </div>
          </div>
        </div>
        <div class="rule-controls">
          <span class="rule-status-pill ${esc(r.status || '')}">${esc(r.status_label || '')}</span>
          <button type="button" class="switch-control compact" role="switch" aria-checked="${Boolean(r.enabled)}" data-rule-toggle="${esc(r.id)}" aria-label="Toggle ${esc(r.name)}">
            <span>${r.enabled ? 'ON' : 'OFF'}</span>
            <span class="switch-track" aria-hidden="true"><span class="switch-thumb"></span></span>
          </button>
        </div>
      </div>
      <div class="rule-meter-row">
        <svg class="rule-progress-svg" viewBox="0 0 200 10" preserveAspectRatio="none" aria-hidden="true">
          <rect class="rule-progress-track" x="0" y="0" width="200" height="10" rx="5"/>
          <rect class="rule-progress-fill" x="0" y="0" width="${barW}" height="10" rx="5"/>
        </svg>
        <span class="rule-meter-num">${fmt(r.current)} / ${fmt(r.threshold)} ${esc(r.unit)} (${pct}%)</span>
      </div>
      <div class="rule-actions-row">
        <button type="button" class="rule-mini-btn" data-rule-edit="${esc(r.id)}">Edit</button>
        <button type="button" class="rule-mini-btn del" data-rule-del="${esc(r.id)}">Delete</button>
      </div>
    </article>`;
  }).join('');
}

function syncRuleDialogUnit() {
  const nut = $('#rl-nutrient').value;
  const meta = RULE_NUTRIENT_META[nut] || {unit: '', def: 100};
  $('#rl-unit').textContent = meta.unit;
}

function syncRuleCutoffVis() {
  $('#rl-cutoff-wrap').hidden = !$('#rl-use-cutoff').checked;
}

function openRuleDialog(ruleObj = null) {
  const editing = Boolean(ruleObj && ruleObj.id && !String(ruleObj.id).startsWith('tpl-'));
  $('#rl-title').textContent = editing ? 'Edit intake rule' : 'Create intake rule';
  $('#rl-id').value = editing ? ruleObj.id : '';
  const src = ruleObj || {name: '', nutrient: 'caffeine_mg', window: 'daily', condition: 'max', threshold: 400, use_cutoff: false, cutoff: '15:00', action: 'both'};
  $('#rl-name').value = src.name || '';
  $('#rl-nutrient').value = src.nutrient || 'caffeine_mg';
  $('#rl-window').value = src.window || 'daily';
  $('#rl-condition').value = src.condition || 'max';
  $('#rl-threshold').value = src.threshold ?? RULE_NUTRIENT_META[$('#rl-nutrient').value].def;
  $('#rl-use-cutoff').checked = Boolean(src.use_cutoff);
  $('#rl-cutoff').value = src.cutoff || '15:00';
  $('#rl-action').value = src.action || 'both';
  $('#rl-error').textContent = '';
  syncRuleDialogUnit();
  syncRuleCutoffVis();
  $('#rule-dialog').showModal();
}

/* --- Google Calendar View (Day / Week / Month) --- */
function calendarRangeFor(anchor, mode) {
  if (mode === 'day') return [anchor, anchor];
  const [y, m, d] = anchor.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d, 12));
  if (mode === 'week') {
    const dow = (dt.getUTCDay() + 6) % 7; // Mon=0..Sun=6
    const start = addDays(anchor, -dow);
    return [start, addDays(start, 6)];
  }
  const first = `${anchor.slice(0, 8)}01`;
  const [fy, fm, fd] = first.split('-').map(Number);
  const firstDow = (new Date(Date.UTC(fy, fm - 1, fd, 12)).getUTCDay() + 6) % 7;
  const start = addDays(first, -firstDow);
  const lastOfMonth = new Date(Date.UTC(fy, fm, 0, 12)).toISOString().slice(0, 10);
  const [ly, lm, ld] = lastOfMonth.split('-').map(Number);
  const lastDow = (new Date(Date.UTC(ly, lm - 1, ld, 12)).getUTCDay() + 6) % 7;
  const end = addDays(lastOfMonth, 6 - lastDow);
  return [start, end];
}

async function loadCalendar() {
  if (!state) return;
  const anchor = calAnchorDay || state.day;
  const [start, end] = calendarRangeFor(anchor, calView);
  const titleEl = $('#cal-range-title');
  if (calView === 'day') titleEl.textContent = formatDayShort(anchor);
  else if (calView === 'week') titleEl.textContent = `${formatDayShort(start)} – ${formatDayShort(end)}`;
  else {
    const [y, m] = anchor.split('-').map(Number);
    titleEl.textContent = new Date(Date.UTC(y, m - 1, 15)).toLocaleDateString('en-US', {timeZone: 'UTC', month: 'long', year: 'numeric'});
  }
  document.querySelectorAll('[data-cal-view]').forEach(b => b.classList.toggle('active', b.dataset.calView === calView));
  try {
    calData = await api(`/api/calendar?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`);
    renderCalendar();
  } catch (e) {
    notice(e.message, true);
  }
}

function renderCalendar() {
  if (!calData) return;
  const days = calData.days;
  const dayKeys = Object.keys(days).sort();
  const totalEvents = dayKeys.reduce((acc, d) => acc + days[d].events.length, 0);
  const totalKcal = dayKeys.reduce((acc, d) => acc + days[d].totals.calories, 0);
  const totalCaff = dayKeys.reduce((acc, d) => acc + days[d].totals.caffeine_mg, 0);
  const ahDays = dayKeys.filter(d => days[d].apple_health).length;

  $('#cal-summary').innerHTML = `
    <span class="cal-stat-pill">🍽️ ${totalEvents} item(s) logged in range</span>
    <span class="cal-stat-pill">🔥 ${fmt(totalKcal)} kcal</span>
    <span class="cal-stat-pill">☕ ${fmt(totalCaff)} mg caffeine</span>
    ${ahDays ? `<span class="cal-stat-pill">🍎 Apple Watch telemetry on ${ahDays} day(s)</span>` : ''}`;

  const cutoffHr = Number((state.settings?.caffeine_cutoff || '15:00').split(':')[0]);

  if (calView === 'day') {
    const dKey = dayKeys[0];
    const info = days[dKey];
    const ah = info.apple_health;
    const ahBar = ah
      ? `<div class="cal-summary"><span class="cal-stat-pill">❤️ RHR ${ah.resting_hr_bpm} bpm</span><span class="cal-stat-pill">〰️ HRV ${ah.hrv_ms} ms</span><span class="cal-stat-pill">👟 ${ah.steps.toLocaleString('en-US')} steps</span><span class="cal-stat-pill">🔥 ${Math.round(ah.active_kcal + (ah.basal_kcal || 0)).toLocaleString('en-US')} total burn</span><span class="cal-stat-pill">🌙 ${ah.sleep_hours}h sleep</span></div>`
      : '';
    const rows = [];
    for (let h = 0; h <= 23; h++) {
      const hh = String(h).padStart(2, '0');
      const hr = info.hourly_hr?.[hh];
      const slotEvents = info.events.filter(ev => ev.hour === h);
      const chips = slotEvents.map(ev => `
        <span class="cal-event-chip ev-${esc(ev.icon)}">
          <span class="cal-ev-time">${esc(ev.time_label)}</span>
          <span>${iconEmoji(ev.icon)} <strong>${esc(ev.name)}</strong> · ${esc(ev.portion_label)}${ev.calories != null ? ' · ' + fmt(ev.calories) + ' kcal' : ''}${ev.caffeine_mg ? ' · ' + fmt(ev.caffeine_mg) + 'mg caff' : ''}</span>
          ${ev.source === 'calendar' ? `<button type="button" class="cal-chip-del" data-cal-del="${esc(ev.event_id)}" title="Delete">×</button>` : ''}
        </span>`).join('');
      rows.push(`<div class="cal-hour-row${h === cutoffHr ? ' cutoff-row' : ''}">
        <span class="cal-hour-label">${hh}:00</span>
        <div class="cal-hour-meta">
          ${hr ? `<span class="hr-mini">♥ ${hr} bpm</span>` : ''}
          <div class="cal-events-inline">${chips}</div>
        </div>
        <button type="button" class="cal-slot-add" data-ql-open="${dKey}" data-ql-hour="${hh}:00">+ Log</button>
      </div>`);
    }
    $('#cal-grid').innerHTML = ahBar + `<div class="cal-day-list">${rows.join('')}</div>`;
    return;
  }

  if (calView === 'week') {
    const head = `<div class="cal-wk-corner">Time</div>` + dayKeys.map(dk => {
      const ah = days[dk].apple_health;
      const tot = days[dk].totals;
      return `<div class="cal-wk-head${dk === state.today ? ' today-col' : ''}">
        <strong>${formatDayShort(dk)}</strong>
        <small>${fmt(tot.calories)} kcal · ${fmt(tot.caffeine_mg)} mg</small>
        ${ah ? `<small>❤️ ${ah.resting_hr_bpm} · 〰️ ${ah.hrv_ms}ms</small>` : ''}
      </div>`;
    }).join('');
    const body = [];
    for (let h = 0; h <= 22; h += 2) {
      const hh = String(h).padStart(2, '0');
      body.push(`<div class="cal-wk-time">${hh}:00</div>`);
      for (const dk of dayKeys) {
        const evs = days[dk].events.filter(ev => ev.hour >= h && ev.hour < h + 2);
        const evHtml = evs.map(ev => `<div class="cal-wk-event ev-${esc(ev.icon)}" title="${esc(ev.time_label)} ${esc(ev.name)} (${esc(ev.portion_label)})">
          <span>${iconEmoji(ev.icon)} ${esc(ev.time_label)} ${esc(ev.name)}</span>
          ${ev.source === 'calendar' ? `<button type="button" class="cal-chip-del" data-cal-del="${esc(ev.event_id)}" title="Delete">×</button>` : ''}
        </div>`).join('');
        body.push(`<div class="cal-wk-cell">
          <button type="button" class="cal-wk-add" data-ql-open="${dk}" data-ql-hour="${hh}:00" title="Quick Log at ${hh}:00">+</button>
          ${evHtml}
        </div>`);
      }
    }
    $('#cal-grid').innerHTML = `<div class="cal-week-grid">${head}${body.join('')}</div>`;
    return;
  }

  // Month View
  const anchorMonth = (calAnchorDay || state.day).slice(0, 7);
  const dows = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<div class="cal-mo-dow">${d}</div>`).join('');
  const cells = dayKeys.map(dk => {
    const info = days[dk];
    const inMonth = dk.startsWith(anchorMonth);
    const dayNum = Number(dk.slice(8, 10));
    const ah = info.apple_health;
    const shown = info.events.slice(0, 3);
    const overflow = info.events.length - shown.length;
    const evList = shown.map(ev => `
      <div class="cal-mo-ev ev-${esc(ev.icon)}" title="${esc(ev.time_label)} · ${esc(ev.name)} (${esc(ev.portion_label)})">
        <span class="cal-mo-ev-text">${iconEmoji(ev.icon)} ${esc(ev.time_label)} ${esc(ev.name)}</span>
        ${ev.source === 'calendar' ? `<button type="button" class="cal-chip-del" data-cal-del="${esc(ev.event_id)}" title="Delete">×</button>` : ''}
      </div>`).join('');
    const moreBtn = overflow > 0
      ? `<button type="button" class="cal-mo-more" data-cal-jump="${dk}">+${overflow} more · ${fmt(info.totals.calories)} kcal</button>`
      : '';
    return `<div class="cal-mo-cell${inMonth ? '' : ' out-month'}${dk === state.today ? ' today-col' : ''}">
      <div class="cal-mo-top">
        <button type="button" class="cal-mo-num" data-cal-jump="${dk}">${dayNum}</button>
        <button type="button" class="cal-mo-plus" data-ql-open="${dk}" data-ql-hour="12:00" title="Log on ${dk}">+</button>
      </div>
      <div class="cal-mo-events">${evList}${moreBtn}</div>
      <div class="cal-mo-badges">
        ${info.events.length ? `<span class="cal-mo-pill">${fmt(info.totals.calories)} kcal${info.totals.caffeine_mg > 0 ? ' · ☕ ' + fmt(info.totals.caffeine_mg) + 'mg' : ''}</span>` : ''}
        ${ah ? `<span class="cal-mo-pill hr">♥ ${ah.resting_hr_bpm} · ${ah.steps.toLocaleString('en-US')}</span>` : ''}
      </div>
    </div>`;
  }).join('');
  $('#cal-grid').innerHTML = `<div class="cal-month-grid">${dows}${cells}</div>`;
}

/* --- Reformed Quick-Log Modal --- */
function openQuickLog(dayStr, timeStr) {
  const now = nyNowParts();
  $('#ql-day').value = dayStr || (currentView === 'calendar' && calAnchorDay ? calAnchorDay : state?.day || now.day);
  $('#ql-time').value = timeStr || `${now.hour}:${now.minute}`;
  $('#ql-error').textContent = '';
  renderQuickLogBody();
  $('#quicklog-dialog').showModal();
}

function renderQuickLogBody() {
  document.querySelectorAll('#ql-categories button').forEach(b => b.classList.toggle('active', b.dataset.qlCat === qlState.cat));

  if (qlState.cat === 'shelf') {
    const stocked = (state?.lanes || []).filter(l => l.product);
    $('#ql-items').innerHTML = stocked.length
      ? stocked.map(l => `<button type="button" class="ql-item-btn${qlState.shelfLane === l.id ? ' active' : ''}" data-ql-shelf="${l.id}"><span>${iconEmoji(l.product.icon)}</span><span>${esc(l.product.name)}</span></button>`).join('')
      : '<p class="small">No configured shelf slots yet.</p>';
    $('#ql-variants-wrap').hidden = true;
    $('#ql-portion-title').textContent = 'Multiplier';
    $('#ql-amount-label').textContent = '× item';
    const mults = [0.5, 1, 1.5, 2];
    $('#ql-portions').innerHTML = mults.map(m =>
      `<button type="button" class="choice-chip${qlState.shelfUnits === m ? ' active' : ''}" data-ql-mult="${m}">${m}× item</button>`
    ).join('');
    $('#ql-amount').value = qlState.shelfUnits;
    const lane = stocked.find(l => l.id === qlState.shelfLane) || stocked[0];
    if (lane) {
      qlState.shelfLane = lane.id;
      const p = lane.product;
      const u = qlState.shelfUnits;
      qlState.portionLabel = `${u}× shelf item`;
      $('#ql-name').value = p.name;
      $('#ql-cal').value = p.per_item.calories != null ? Math.round(p.per_item.calories * u) : '';
      $('#ql-sugar').value = p.per_item.sugar_g != null ? Math.round(p.per_item.sugar_g * u * 10) / 10 : '';
      $('#ql-caff').value = p.per_item.caffeine_mg != null ? Math.round(p.per_item.caffeine_mg * u * 10) / 10 : '';
      $('#ql-protein').value = '';
    }
    return;
  }

  const catItems = PantryCatalog.ITEMS.filter(it => it.category === qlState.cat);
  let item = catItems.find(it => it.id === qlState.itemId) || catItems[0];
  qlState.itemId = item.id;
  if (!item.variants.some(v => v.id === qlState.variantId)) {
    qlState.variantId = item.variants[0].id;
  }

  $('#ql-items').innerHTML = catItems.map(it =>
    `<button type="button" class="ql-item-btn${it.id === item.id ? ' active' : ''}" data-ql-item="${it.id}"><span>${iconEmoji(it.icon)}</span><span>${esc(it.name)}</span></button>`
  ).join('');

  $('#ql-variants-wrap').hidden = item.variants.length <= 1;
  $('#ql-variants').innerHTML = item.variants.map(v =>
    `<button type="button" class="choice-chip${v.id === qlState.variantId ? ' active' : ''}" data-ql-var="${v.id}">${esc(v.label)}</button>`
  ).join('');

  if (item.unit_kind === 'liquid') {
    $('#ql-portion-title').textContent = 'Container Size (oz / ml)';
    $('#ql-amount-label').textContent = 'ml';
    if (!qlState.amount || qlState.lastKind !== 'liquid' || qlState.lastItem !== item.id) {
      const def = PantryCatalog.LIQUID_SIZES.find(s => s.id === item.defaultSize) || PantryCatalog.LIQUID_SIZES[3];
      qlState.amount = def.ml;
      qlState.portionLabel = `${def.label} · ${def.oz} oz / ${def.ml} ml`;
    }
    $('#ql-portions').innerHTML = PantryCatalog.LIQUID_SIZES.map(s =>
      `<button type="button" class="choice-chip${qlState.amount === s.ml ? ' active' : ''}" data-ql-size="${s.ml}" data-ql-label="${esc(s.label)} · ${s.oz} oz / ${s.ml} ml">${s.label} · ${s.oz} oz / ${s.ml} ml</button>`
    ).join('');
  } else {
    const sizes = item.sizes || PantryCatalog.DEFAULT_SOLID_SIZES;
    $('#ql-portion-title').textContent = 'Visual Portion or Grams';
    $('#ql-amount-label').textContent = 'g';
    if (!qlState.amount || qlState.lastKind !== 'solid' || qlState.lastItem !== item.id) {
      const def = sizes[1] || sizes[0];
      qlState.amount = def.g;
      qlState.portionLabel = `${def.label} · ${def.g} g`;
    }
    $('#ql-portions').innerHTML = sizes.map(s =>
      `<button type="button" class="choice-chip${qlState.amount === s.g ? ' active' : ''}" data-ql-size="${s.g}" data-ql-label="${esc(s.label)} · ${s.g} g">${s.label} (${s.g} g)</button>`
    ).join('');
  }
  qlState.lastKind = item.unit_kind;
  qlState.lastItem = item.id;
  $('#ql-amount').value = qlState.amount;

  const variant = item.variants.find(v => v.id === qlState.variantId) || item.variants[0];
  const macros = PantryCatalog.computeMacros(item, variant.id, qlState.amount);
  $('#ql-name').value = item.variants.length > 1 ? `${item.name} (${variant.label})` : item.name;
  $('#ql-cal').value = macros.calories;
  $('#ql-sugar').value = macros.sugar_g;
  $('#ql-caff').value = macros.caffeine_mg;
  $('#ql-protein').value = macros.protein_g;
}

function openAction(id, action) {
  const e = state.events.find(item => item.id === id);
  if (!e) return;
  activeAction = {id, action};
  $('#action-error').textContent = '';
  const titles = {
    consume: 'Confirm consumption',
    dismiss: 'Ignore this event',
    review: 'Review changed item count',
    refill: 'Confirm restock',
    return: 'Match returned item',
  };
  $('#action-title').textContent = titles[action];
  $('#action-description').textContent = e.product.name + (
    action === 'consume' ? ' · Confirm how many whole-item equivalents you had.' :
    action === 'dismiss' ? ' · Dismisses without adding to today’s nutrition.' :
    action === 'review' ? ' · Enter the actual number of items moved.' :
    ' · Inventory count is already updated.'
  );
  let fields = '';
  if (['consume', 'review'].includes(action)) {
    fields = `<label>${action === 'consume' ? 'Items consumed (0.5 = half an item)' : 'Items moved'}<input name="units" type="number" value="${e.units || 1}" min="${action === 'consume' ? '.01' : '1'}" max="${action === 'consume' ? e.units : 100}" step="${action === 'consume' ? '.01' : '1'}" required></label>`;
  }
  if (action === 'return') {
    const matches = state.events.filter(r => PantryUI.canReturn(r, e));
    fields = matches.length
      ? `<label>Original removal<select name="removal_id">${matches.map(r => `<option value="${esc(r.id)}">${r.units} item(s) · ${time(r.payload.captured_at)}</option>`).join('')}</select></label>`
      : '<p>No matching unconfirmed removal found. Classify this as restock instead.</p>';
    $('#confirm-action').disabled = !matches.length;
  } else {
    $('#confirm-action').disabled = false;
  }
  $('#action-fields').innerHTML = fields;
  $('#action-dialog').showModal();
}

/* --- Unified Click Delegation --- */
document.addEventListener('click', async event => {
  const button = event.target.closest('button');
  if (!button) return;

  if (button.dataset.view) view(button.dataset.view);
  if (button.dataset.setup) {
    syncLaneTabs(button.dataset.setup);
    view('products');
  }
  if (button.dataset.lanePick) {
    syncLaneTabs(button.dataset.lanePick);
    fillProduct();
  }
  if (button.dataset.iconChoice) selectIcon(button.dataset.iconChoice);
  if (button.dataset.event) openAction(button.dataset.event, button.dataset.action);

  if (button.dataset.nutriMode) {
    nutriMode = button.dataset.nutriMode;
    document.querySelectorAll('[data-nutri-mode]').forEach(b => b.classList.toggle('active', b.dataset.nutriMode === nutriMode));
    $('#nutri-today-pane').hidden = nutriMode !== 'today';
    $('#nutri-trend-pane').hidden = nutriMode !== 'trend';
  }
  if (button.dataset.trendMetric) {
    trendMetric = button.dataset.trendMetric;
    document.querySelectorAll('[data-trend-metric]').forEach(b => b.classList.toggle('active', b.dataset.trendMetric === trendMetric));
    renderTrendChart();
  }
  if (button.dataset.tlStatus) {
    tlStatus = button.dataset.tlStatus;
    document.querySelectorAll('[data-tl-status]').forEach(b => b.classList.toggle('active', b.dataset.tlStatus === tlStatus));
    renderTimeline();
  }
  if (button.dataset.ask) {
    $('#ask-input').value = button.dataset.ask;
    askShelf(button.dataset.ask);
  }
  if (button.dataset.calView) {
    calView = button.dataset.calView;
    loadCalendar();
  }
  if (button.dataset.calJump) {
    calAnchorDay = button.dataset.calJump;
    calView = 'day';
    loadCalendar();
  }
  if (button.dataset.qlOpen) {
    openQuickLog(button.dataset.qlOpen, button.dataset.qlHour || '12:00');
  }
  if (button.dataset.calDel) {
    button.disabled = true;
    try {
      await api(`/api/manual-intake/${encodeURIComponent(button.dataset.calDel)}/delete`, {});
      await refresh(true);
      await loadCalendar();
      notice('Calendar entry removed.');
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
  if (button.dataset.qlCat) {
    qlState.cat = button.dataset.qlCat;
    qlState.lastItem = '';
    renderQuickLogBody();
  }
  if (button.dataset.qlItem) {
    qlState.itemId = button.dataset.qlItem;
    renderQuickLogBody();
  }
  if (button.dataset.qlVar) {
    qlState.variantId = button.dataset.qlVar;
    renderQuickLogBody();
  }
  if (button.dataset.qlSize) {
    qlState.amount = Number(button.dataset.qlSize);
    qlState.portionLabel = button.dataset.qlLabel;
    renderQuickLogBody();
  }
  if (button.dataset.qlShelf) {
    qlState.shelfLane = Number(button.dataset.qlShelf);
    renderQuickLogBody();
  }
  if (button.dataset.qlMult) {
    qlState.shelfUnits = Number(button.dataset.qlMult);
    renderQuickLogBody();
  }
  if (button.dataset.undo) {
    button.disabled = true;
    try {
      await api('/api/events/' + encodeURIComponent(button.dataset.undo) + '/resolve', {action: 'undo'});
      await refresh(true);
      notice('Logged intake undone.');
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
  if (button.dataset.preset) {
    button.disabled = true;
    try {
      await api('/api/health-context', {preset: button.dataset.preset});
      await refresh(true);
      await runCoachAnalysis(true);
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
  if (button.dataset.ruleTpl) {
    const tpl = RULE_TEMPLATES.find(t => t.id === button.dataset.ruleTpl);
    if (tpl) openRuleDialog(tpl);
  }
  if (button.dataset.ruleEdit) {
    const r = (state?.rules || []).find(item => item.id === button.dataset.ruleEdit);
    if (r) openRuleDialog(r);
  }
  if (button.dataset.ruleToggle) {
    button.disabled = true;
    try {
      await api(`/api/rules/${encodeURIComponent(button.dataset.ruleToggle)}/toggle`, {});
      await refresh(true);
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
  if (button.dataset.ruleDel) {
    button.disabled = true;
    try {
      await api(`/api/rules/${encodeURIComponent(button.dataset.ruleDel)}/delete`, {});
      await refresh(true);
      notice('Rule deleted.');
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
  if (button.dataset.sim) {
    button.disabled = true;
    try {
      await api('/api/simulate', {action: button.dataset.sim, lane_id: Number($('#sim-lane').value)});
      await refresh(true);
      if (button.dataset.sim === 'noise') notice('Small bump noise filtered out — no false event.');
    } catch (e) {
      notice(e.message, true);
    } finally {
      button.disabled = false;
    }
  }
});

$('#ask-form').onsubmit = e => {
  e.preventDefault();
  askShelf($('#ask-input').value.trim());
};

$('#reset-demo-btn').onclick = async () => {
  const btn = $('#reset-demo-btn');
  btn.disabled = true;
  try {
    await api('/api/demo/reset', {});
    coachResult = null;
    coachSignature = '';
    $('#ask-answer').hidden = true;
    await refresh(true);
    notice('Demo workspace reset to clean initial state.');
  } catch (e) {
    notice(e.message, true);
  } finally {
    btn.disabled = false;
  }
};

$('#top-quicklog-btn').onclick = () => openQuickLog();
$('#open-quicklog').onclick = () => openQuickLog();
$('#ql-close').onclick = $('#ql-cancel').onclick = () => $('#quicklog-dialog').close();

$('#ql-amount').oninput = () => {
  const val = Number($('#ql-amount').value);
  if (!Number.isFinite(val) || val <= 0) return;
  if (qlState.cat === 'shelf') {
    qlState.shelfUnits = val;
    renderQuickLogBody();
  } else {
    const item = PantryCatalog.ITEMS.find(it => it.id === qlState.itemId);
    if (!item) return;
    qlState.amount = val;
    qlState.portionLabel = `${val} ${item.unit_kind === 'liquid' ? 'ml' : 'g'}`;
    const variant = item.variants.find(v => v.id === qlState.variantId) || item.variants[0];
    const macros = PantryCatalog.computeMacros(item, variant.id, val);
    $('#ql-cal').value = macros.calories;
    $('#ql-sugar').value = macros.sugar_g;
    $('#ql-caff').value = macros.caffeine_mg;
    $('#ql-protein').value = macros.protein_g;
  }
};

$('#quicklog-form').onsubmit = async e => {
  e.preventDefault();
  const btn = $('#ql-submit');
  btn.disabled = true;
  $('#ql-error').textContent = '';
  try {
    const dStr = $('#ql-day').value;
    const tStr = $('#ql-time').value;
    const consumedAt = `${dStr}T${tStr}:00${nyOffsetForDay(dStr)}`;
    let icon = 'pantry';
    let unitKind = 'solid';
    let amount = Number($('#ql-amount').value || 0);
    if (qlState.cat === 'shelf') {
      const lane = state.lanes.find(l => l.id === qlState.shelfLane);
      icon = lane?.product?.icon || 'pantry';
      unitKind = 'shelf';
    } else {
      const item = PantryCatalog.ITEMS.find(it => it.id === qlState.itemId);
      icon = item?.icon || 'pantry';
      unitKind = item?.unit_kind || 'liquid';
    }
    const valOrNull = (el) => el.value === '' ? null : Number(el.value);
    await api('/api/manual-intake', {
      name: $('#ql-name').value.trim(),
      icon,
      consumed_at: consumedAt,
      portion_label: qlState.portionLabel || '1 serving',
      unit_kind: unitKind,
      amount: amount > 0 ? amount : null,
      calories: valOrNull($('#ql-cal')),
      sugar_g: valOrNull($('#ql-sugar')),
      caffeine_mg: valOrNull($('#ql-caff')),
      protein_g: valOrNull($('#ql-protein')),
    });
    $('#quicklog-dialog').close();
    await refresh(true);
    if (currentView === 'calendar') await loadCalendar();
    await runCoachAnalysis(true);
    notice('Logged to calendar & daily nutrition.');
  } catch (err) {
    $('#ql-error').textContent = err.message;
  } finally {
    btn.disabled = false;
  }
};

$('#new-rule-btn').onclick = () => openRuleDialog();
$('#rl-close').onclick = $('#rl-cancel').onclick = () => $('#rule-dialog').close();
$('#rl-use-cutoff').onchange = syncRuleCutoffVis;
$('#rl-nutrient').onchange = () => {
  syncRuleDialogUnit();
  if (!$('#rl-id').value) {
    const meta = RULE_NUTRIENT_META[$('#rl-nutrient').value];
    if (meta) $('#rl-threshold').value = meta.def;
  }
};
$('#rule-form').onsubmit = async e => {
  e.preventDefault();
  const btn = $('#rl-submit');
  btn.disabled = true;
  $('#rl-error').textContent = '';
  try {
    const payload = {
      name: $('#rl-name').value.trim(),
      nutrient: $('#rl-nutrient').value,
      window: $('#rl-window').value,
      condition: $('#rl-condition').value,
      threshold: Number($('#rl-threshold').value),
      use_cutoff: Boolean($('#rl-use-cutoff').checked),
      cutoff: $('#rl-use-cutoff').checked ? $('#rl-cutoff').value : '',
      action: $('#rl-action').value,
      enabled: true,
    };
    const editId = $('#rl-id').value.trim();
    if (editId) payload.id = editId;
    await api('/api/rules', payload);
    $('#rule-dialog').close();
    await refresh(true);
    notice(editId ? 'Automation rule updated.' : 'Automation rule created.');
  } catch (err) {
    $('#rl-error').textContent = err.message;
  } finally {
    btn.disabled = false;
  }
};

$('#cal-prev').onclick = () => {
  const step = calView === 'day' ? -1 : calView === 'week' ? -7 : -30;
  calAnchorDay = addDays(calAnchorDay || state.day, step);
  loadCalendar();
};
$('#cal-next').onclick = () => {
  const step = calView === 'day' ? 1 : calView === 'week' ? 7 : 30;
  calAnchorDay = addDays(calAnchorDay || state.day, step);
  loadCalendar();
};
$('#cal-today').onclick = () => {
  calAnchorDay = state.today;
  loadCalendar();
};

$('#tl-slot').onchange = () => {
  tlSlot = $('#tl-slot').value;
  renderTimeline();
};

$('#close-dialog').onclick = $('#cancel-dialog').onclick = () => $('#action-dialog').close();
$('#action-form').onsubmit = async e => {
  e.preventDefault();
  const button = $('#confirm-action');
  button.disabled = true;
  try {
    const values = Object.fromEntries(new FormData(e.target));
    if (values.units) values.units = Number(values.units);
    await api('/api/events/' + encodeURIComponent(activeAction.id) + '/resolve', {action: activeAction.action, ...values});
    $('#action-dialog').close();
    await refresh(true);
    notice('Saved.');
  } catch (error) {
    $('#action-error').textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

$('#product-lane').onchange = fillProduct;
$('#product-basis').onchange = updateBasisFields;
$('#product-form').addEventListener('input', () => {
  ui.invalidateLabel();
  renderProductPreview();
});

$('#photo').addEventListener('change', () => {
  ui.invalidateLabel();
  const file = $('#photo').files[0];
  $('#extract').disabled = !file;
  const img = $('#photo-preview');
  if (file && ['image/jpeg', 'image/png'].includes(file.type)) {
    const url = URL.createObjectURL(file);
    img.src = url;
    img.hidden = false;
    img.onload = () => URL.revokeObjectURL(url);
  } else {
    img.hidden = true;
  }
});

$('#product-form').onsubmit = async e => {
  e.preventDefault();
  ui.invalidateLabel();
  const form = e.target;
  const button = form.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const fields = Object.fromEntries(new FormData(form));
    const product = {name: fields.name, basis: fields.basis, icon: fields.icon || 'pantry'};
    for (const key of ['unit_g', 'servings', 'net_g', 'calories', 'sugar_g', 'caffeine_mg']) {
      product[key] = fields[key] === '' ? null : Number(fields[key]);
    }
    await api('/api/lanes/' + fields.lane_id, {product, count: Number(fields.count)});
    await refresh(true);
    notice('Pantry slot saved.');
    view('overview');
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};

$('#settings-form').onsubmit = async e => {
  e.preventDefault();
  const form = e.target;
  const fields = Object.fromEntries(new FormData(form));
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    const limits = Object.fromEntries(['caffeine_limit_mg', 'calorie_limit_kcal', 'sugar_limit_g']
      .map(key => [key, fields[key] === '' ? null : Number(fields[key])]));
    await api('/api/settings', {
      caffeine_cutoff: fields.caffeine_cutoff,
      low_stock: Number(fields.low_stock),
      auto_log: Boolean(form.elements.auto_log.checked),
      ...limits,
    });
    await refresh(true);
    notice('Settings saved.');
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};

$('#auto-log-toggle').onclick = async () => {
  if (!state) return;
  const btn = $('#auto-log-toggle');
  btn.disabled = true;
  try {
    await api('/api/settings', {...state.settings, auto_log: !state.settings.auto_log});
    await refresh(true);
    notice(state.settings.auto_log ? 'Zero-friction Auto-Log enabled.' : 'Auto-Log turned off.');
  } catch (error) {
    notice(error.message, true);
  } finally {
    btn.disabled = false;
  }
};

$('#wearable-form').onsubmit = async e => {
  e.preventDefault();
  const form = e.target;
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    const today = {};
    for (const [key] of BIO_METRICS) today[key] = Number(form.elements[key].value);
    await api('/api/health-context', {today});
    await refresh(true);
    await runCoachAnalysis(true);
    notice('Custom biometrics applied.');
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};

$('#analyze-btn').onclick = () => runCoachAnalysis(false);

$('#ntfy-form').onsubmit = async e => {
  e.preventDefault();
  const form = e.target;
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const res = await api('/api/notifications/config', {
      server: form.elements.server.value,
      topic: form.elements.topic.value,
      token: form.elements.token.value,
    });
    form.elements.token.value = '';
    $('#ntfy-test-result').textContent = '';
    await refresh(true);
    notice(res.enabled
      ? `Phone alerts connected to ${res.ntfy_config.server}/${res.ntfy_config.topic}.`
      : 'Phone alerts disabled (no topic set).');
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};

$('#ntfy-clear').onclick = async () => {
  const form = $('#ntfy-form');
  const button = $('#ntfy-clear');
  button.disabled = true;
  try {
    await api('/api/notifications/config', {
      server: form.elements.server.value,
      topic: '',
      clear_token: true,
    });
    form.elements.token.value = '';
    $('#ntfy-test-result').textContent = '';
    await refresh(true);
    notice('Phone alerts disabled.');
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
};

$('#ntfy-test').onclick = async () => {
  const button = $('#ntfy-test'), result = $('#ntfy-test-result');
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  result.textContent = 'Sending test alert…';
  try {
    await api('/api/notifications/test', {});
    result.textContent = 'Sent! Check your phone.';
  } catch (error) {
    result.textContent = error.message;
  } finally {
    button.removeAttribute('aria-busy');
    button.disabled = !state?.notifications.enabled;
  }
};

$('#auth').onsubmit = async e => {
  e.preventDefault();
  token = e.target.elements.token.value;
  sessionStorage.setItem('pantry-token', token);
  await refresh(true);
};

$('#day').onchange = () => {
  ui.chooseDay($('#day').value, state.today);
  calAnchorDay = $('#day').value || state.today;
  refresh(true);
};

$('#export').onclick = async () => {
  try {
    const data = await api('/api/export');
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'pantry-records-' + state.today + '.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) {
    notice(e.message, true);
  }
};

$('#extract').onclick = async () => {
  const button = $('#extract');
  button.disabled = true;
  $('#label-status').textContent = 'Reading label…';
  try {
    const file = $('#photo').files[0];
    const ticket = ui.beginLabel($('#product-lane').value, file);
    if (!file) throw new Error('Choose a JPEG or PNG label photo first.');
    if (!['image/jpeg', 'image/png'].includes(file.type) || file.size > 1000000) {
      throw new Error('Use a JPEG or PNG under 1 MB.');
    }
    const encoded = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.onerror = reject;
      reader.readAsDataURL(file);
    });
    const result = await api('/api/labels/extract', {mime_type: file.type, image_base64: encoded});
    if (!ui.labelCurrent(ticket, $('#product-lane').value, $('#photo').files[0])) {
      notice('Label scan finished after the slot changed; result skipped.');
      return;
    }
    const form = $('#product-form');
    for (const [key, value] of Object.entries(result.draft)) {
      if (form.elements[key]) form.elements[key].value = value ?? '';
    }
    form.elements.reviewed.checked = false;
    updateBasisFields();
    $('#label-status').textContent = 'Review extracted fields before saving. ' + result.warnings.join(' ');
  } catch (e) {
    $('#label-status').textContent = e.message;
  } finally {
    button.disabled = !$('#photo').files[0];
  }
};

renderIconPicker();
refresh(true);
setInterval(() => {
  if (!document.hidden && !$('#action-dialog').open && !$('#quicklog-dialog').open && !$('#rule-dialog').open) refresh();
}, 5000);
startUsbLive(api, () => currentView === 'overview' && !$('#content').hidden);
