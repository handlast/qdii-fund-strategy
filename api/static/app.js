// ── 常量 & 工具 ─────────────────────────────────────────────────────────────

const API = '';
const fmt = (v, d = 4) => (v == null || isNaN(v)) ? '-' : Number(v).toFixed(d);
const pct = (v) => (v == null || isNaN(v)) ? '-' : (v * 100).toFixed(2) + '%';
const cls = (v) => (v == null || isNaN(v)) ? '' : v >= 0 ? 'pos' : 'neg';

const htmlEscape = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Gate / capability helpers (UI pre-hints only; POST/WS remain final enforcement)
const GATE_SCOPES = [
  'factor_mine', 'gp_evolve', 'walkforward',
  'backtest_run', 'backtest_unified', 'backtest_dual', 'backtest_compare',
  'gp_register', 'ga_save', 'factor_combine', 'policy_backfill',
  'daily_signal', 'daily_pipeline', 'daily_fetch',
  'ic_full', 'ic_rolling', 'alphalens', 'ic_test', 'factor_eval', 'register',
  'industry_daily',
];
const SCOPE_BUTTONS = [
  { id: 'gaRunBtn', scopeFrom: () => (document.getElementById('ga-arg-mode')?.value === 'gp' ? 'gp_evolve' : 'factor_mine') },
  { id: 'wfRunBtn', scope: 'walkforward' },
  { id: 'btRunBtn', scope: 'backtest_run' },
  { id: 'ubtRunBtn', scope: 'backtest_unified' },
  { id: 'dualRunBtn', scope: 'backtest_dual' },
  { id: 'btnCompareRun', scope: 'backtest_compare' },
  { id: 'dailyRunBtn', scope: 'daily_signal' },
  { id: 'dailyFetchRunBtn', scope: 'daily_fetch' },
  { id: 'icRunBtn', scope: 'ic_full' },
  { id: 'rollingRunBtn', scope: 'ic_rolling' },
  { id: 'icTestRunBtn', scope: 'ic_test' },
  { id: 'evalRunBtn', scope: 'factor_eval' },
  { id: 'btnIndustryDaily', scope: 'industry_daily' },
];
let _gateCapabilities = null;
let _gateCapabilitiesFailed = false;

function numOrNull(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function formatBlockedMessage(d, fallbackScope) {
  if (!d || typeof d !== 'object') return 'Gate 阻止：响应无效';
  const scope = d.scope || d.task_name || fallbackScope || '-';
  const reason = d.reason || d.status || 'formal_gate_blocked';
  const gate = d.gate_status || 'BACKTEST_CREDIBILITY_BLOCKED';
  const blockers = Array.isArray(d.blockers) ? d.blockers : [];
  const blockTxt = blockers.length ? blockers.join(', ') : '(none)';
  return `Gate 阻止 | scope=${scope} | reason=${reason} | gate_status=${gate} | blockers=[${blockTxt}]`;
}

function isBlockedPayload(d) {
  return !!(d && (d.status === 'blocked' || d.type === 'blocked'));
}

function hasCredibilityMeta(d) {
  if (!d || typeof d !== 'object') return false;
  const hasResearch = d.research_only === true || d.research_only === false;
  const hasProd = d.production_allowed === true || d.production_allowed === false;
  const hasGate = !!(d.gate_status || (d.gate_snapshot && d.gate_snapshot.gate_status));
  const hasBasis = !!(d.return_basis || d.nav_basis_used || d.return_basis_by_code || d.nav_basis_used_by_code);
  return hasResearch && hasProd && hasGate && hasBasis;
}

function renderCredibilityBanner(targetEl, data, opts) {
  if (!targetEl) return false;
  opts = opts || {};
  if (!hasCredibilityMeta(data)) {
    targetEl.innerHTML =
      `<div class="cred-banner cred-fail">` +
      `<strong>结果口径不完整，不能作为可信回测结论</strong>` +
      `<div class="cred-meta">缺少 research_only / production_allowed / gate_status / return_basis|nav_basis_used 之一。</div>` +
      (opts.allowRaw
        ? `<details class="cred-raw"><summary>诊断区：原始字段（不可作为结论）</summary><pre>${htmlEscape(JSON.stringify(data || {}, null, 2))}</pre></details>`
        : '') +
      `</div>`;
    return false;
  }
  const gs = data.gate_status || data.gate_snapshot?.gate_status || '-';
  const basis = data.return_basis || '-';
  const nav = data.nav_basis_used || '-';
  const deg = data.degraded_reason || data.gate_snapshot?.degraded_reason || '-';
  const unlock = data.gate_unlock === true || data.gate_snapshot?.gate_unlock === true;
  const srcOk = data.source_approved === true;
  targetEl.innerHTML =
    `<div class="cred-banner cred-research">` +
    `<span class="status-badge status-blocked">research-only=${data.research_only === true}</span> ` +
    `<span class="status-badge status-pending">production_allowed=${data.production_allowed === true}</span> ` +
    `<span class="status-badge status-pending">gate_status=${htmlEscape(String(gs))}</span> ` +
    `<span class="status-badge status-pending">gate_unlock=${unlock}</span>` +
    `<div class="cred-meta">return_basis=${htmlEscape(String(basis))} · nav_basis_used=${htmlEscape(String(nav))} · source_approved=${srcOk} · degraded_reason=${htmlEscape(String(deg))}</div>` +
    (opts.note ? `<div class="cred-meta">${htmlEscape(opts.note)}</div>` : '') +
    `</div>`;
  return true;
}

async function apiRequest(url, options) {
  try {
    const r = await fetch(url, options);
    let data = null;
    const ct = r.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      try { data = await r.json(); } catch { data = null; }
    } else {
      try { data = await r.text(); } catch { data = null; }
    }
    const blocked = isBlockedPayload(data);
    return {
      ok: r.ok && !blocked,
      status: r.status,
      data,
      blocked,
      errorKind: blocked ? 'blocked' : (r.ok ? null : 'http_error'),
    };
  } catch (e) {
    return { ok: false, status: 0, data: null, blocked: false, errorKind: 'network', message: String(e.message || e) };
  }
}

function scopeDecision(scope) {
  if (!_gateCapabilities || !_gateCapabilities.capabilities) return null;
  return _gateCapabilities.capabilities[scope] || null;
}

function isWriteScopeAllowed(scope) {
  if (_gateCapabilitiesFailed) return false; // fail closed on capability load failure
  const dec = scopeDecision(scope);
  if (!dec) return !_gateCapabilitiesFailed && _gateCapabilities != null ? false : !_gateCapabilitiesFailed;
  return dec.allowed === true;
}

function applyCapabilityLocks() {
  SCOPE_BUTTONS.forEach((cfg) => {
    const scope = cfg.scope || cfg.scopeFrom();
    const btn = document.getElementById(cfg.id);
    if (!btn) return;
    let allowed = true;
    let why = '';
    if (_gateCapabilitiesFailed) {
      allowed = false;
      why = 'capability 加载失败 · 写操作 fail-closed';
    } else {
      const dec = scopeDecision(scope);
      if (!dec) return;
      allowed = dec.allowed === true;
      why = formatBlockedMessage({ ...dec, scope }, scope);
    }
    if (!allowed) {
      btn.disabled = true;
      btn.dataset.gateLocked = '1';
      btn.classList.add('btn-locked');
      btn.title = why;
      btn.setAttribute('aria-disabled', 'true');
      let hint = btn.parentElement?.querySelector('.gate-lock-hint[data-for="' + cfg.id + '"]');
      if (!hint) {
        hint = document.createElement('span');
        hint.className = 'gate-lock-hint';
        hint.dataset.for = cfg.id;
        btn.insertAdjacentElement('afterend', hint);
      }
      hint.textContent = '[L] 已锁定 · Gate';
      hint.title = why;
    } else {
      btn.dataset.gateLocked = '';
      btn.classList.remove('btn-locked');
      btn.removeAttribute('aria-disabled');
      btn.title = '';
      if (btn.dataset.running !== '1') btn.disabled = false;
      const hint = btn.parentElement?.querySelector('.gate-lock-hint[data-for="' + cfg.id + '"]');
      if (hint) hint.remove();
    }
  });
  document.querySelectorAll('.btn-gp-reg').forEach((btn) => {
    let allowed = true;
    let why = '';
    if (_gateCapabilitiesFailed) {
      allowed = false;
      why = 'capability 加载失败 · 写操作 fail-closed';
    } else {
      const dec = scopeDecision('gp_register');
      if (!dec) return;
      allowed = dec.allowed === true;
      why = formatBlockedMessage({ ...dec, scope: 'gp_register' }, 'gp_register');
    }
    if (!allowed) {
      btn.disabled = true;
      btn.dataset.gateLocked = '1';
      btn.classList.add('btn-locked');
      btn.title = why;
    }
  });
}

function renderGateBar() {
  const el = document.getElementById('gateBar');
  if (!el) return;
  if (_gateCapabilitiesFailed || !_gateCapabilities) {
    el.innerHTML = `<div class="gate-bar-main"><span class="status-badge status-error">capability 加载失败 · 写操作 fail-closed</span></div>`;
    return;
  }
  const cap = _gateCapabilities;
  const n = (cap.blockers || []).length;
  const researchLabel = cap.research_only === true ? 'research-only=true' : 'research-only=false';
  const prodLabel = cap.production_allowed === true ? 'production=true' : 'production=false';
  el.innerHTML =
    `<div class="gate-bar-main">` +
    `<span class="status-badge status-blocked" title="gate_status">Gate: ${htmlEscape(String(cap.gate_status || '-'))}</span>` +
    `<span class="status-badge status-pending">${htmlEscape(researchLabel)}</span>` +
    `<span class="status-badge status-pending">${htmlEscape(prodLabel)}</span>` +
    `<span class="status-badge status-pending">adj_src=${cap.adjusted_nav_source_approved === true}</span>` +
    `<span class="status-badge status-pending">unlock=${cap.gate_unlock === true}</span>` +
    `<span class="status-badge status-blocked">blockers: ${n}</span>` +
    `<button type="button" class="btn btn-sm gate-toggle" id="gateToggle" aria-expanded="false">明细</button>` +
    `</div>` +
    `<div class="gate-bar-detail" id="gateDetail" hidden>` +
    `<ul>${(cap.blockers || []).map((b) => `<li>${htmlEscape(String(b))}</li>`).join('') || '<li>(none)</li>'}</ul>` +
    `</div>`;
  document.getElementById('gateToggle')?.addEventListener('click', () => {
    const d = document.getElementById('gateDetail');
    const btn = document.getElementById('gateToggle');
    if (!d || !btn) return;
    const open = d.hasAttribute('hidden');
    if (open) d.removeAttribute('hidden'); else d.setAttribute('hidden', '');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = open ? '收起' : '明细';
  });
}

async function loadCapabilities() {
  const res = await apiRequest(API + '/api/gate/capabilities');
  if (res.ok && res.data && res.data.capabilities) {
    _gateCapabilities = res.data;
    _gateCapabilitiesFailed = false;
  } else {
    _gateCapabilities = null;
    _gateCapabilitiesFailed = true;
  }
  renderGateBar();
  applyCapabilityLocks();
}

function restoreScopedButton(btnId) {
  const b = document.getElementById(btnId);
  if (!b) return;
  if (b.dataset.gateLocked === '1') {
    b.disabled = true;
  } else {
    b.disabled = false;
  }
  b.dataset.running = '';
}


// ponytail: 禁用 inside dataZoom 的滚轮，改用 DOM 层拦截 Ctrl+wheel
const DZ_INSIDE = { type: 'inside', zoomOnMouseWheel: false, moveOnMouseWheel: false };
const DZ_SLIDER = { type: 'slider', height: 20, bottom: 8, borderColor: 'transparent', backgroundColor: '#161b22', fillerColor: 'rgba(88,166,255,.15)', handleStyle: { color: '#58a6ff' } };

async function fetchJson(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    return await r.json();
  } catch { return null; }
}

let _factorSourceMetaLoaded = false;
let _factorSourceMeta = null;

function localFactorSourceMeta(factors) {
  const counts = {};
  Object.values(factors || {}).forEach(f => {
    const source = f?.source || 'unknown';
    counts[source] = (counts[source] || 0) + 1;
  });
  return {
    total: Object.keys(factors || {}).length,
    sources: Object.entries(counts)
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => a.name.localeCompare(b.name)),
  };
}

function normalizeFactorSourceMeta(data) {
  if (!data || !Array.isArray(data.sources)) return null;
  const sources = data.sources.map(s => ({
    name: String(s.name || s.source || ''),
    count: Number(s.count),
  })).filter(s => s.name);
  if (!sources.length) return null;
  const total = Number.isFinite(Number(data.total)) ? Number(data.total) :
    sources.reduce((sum, s) => sum + (Number.isFinite(s.count) ? s.count : 0), 0);
  return { total, sources };
}

async function loadFactorSourceMeta(factors) {
  const fallback = localFactorSourceMeta(factors);
  if (!_factorSourceMetaLoaded) {
    _factorSourceMeta = normalizeFactorSourceMeta(await fetchJson(API + '/api/factor_sources'));
    _factorSourceMetaLoaded = true;
  }
  if (!_factorSourceMeta) return fallback;
  const localNames = new Set(fallback.sources.map(s => s.name));
  const sources = _factorSourceMeta.sources.filter(s => !localNames.size || localNames.has(s.name));
  if (!sources.length) return fallback;
  const total = localNames.size ? sources.reduce((sum, s) => sum + (Number.isFinite(s.count) ? s.count : 0), 0) : _factorSourceMeta.total;
  return { total, sources };
}

function fillSourceSelect(sel, meta, allValue, allLabel) {
  if (!sel) return;
  sel.innerHTML = '';
  const all = document.createElement('option');
  all.value = allValue;
  all.textContent = Number.isFinite(meta?.total) ? `${allLabel} (${meta.total})` : allLabel;
  sel.appendChild(all);
  (meta?.sources || []).forEach(s => {
    const o = document.createElement('option');
    o.value = s.name;
    o.textContent = Number.isFinite(s.count) ? `${s.name} (${s.count})` : s.name;
    sel.appendChild(o);
  });
}

// ── ECharts 实例管理 ────────────────────────────────────────────────────────

/** 所有图表实例，用于全局 resize */
const charts = {};
/** Track last empty-state flag per chart id so data can replace placeholders. */
const chartEmptyState = {};

function seriesHasPlottableData(series) {
  if (series == null) return false;
  const list = Array.isArray(series) ? series : [series];
  for (const s of list) {
    if (!s) continue;
    const d = s.data;
    if (!Array.isArray(d) || !d.length) continue;
    for (const v of d) {
      if (v == null) continue;
      if (typeof v === 'object' && !Array.isArray(v)) {
        if (v.value != null && v.value !== '' && !Number.isNaN(Number(v.value))) return true;
        if (Array.isArray(v.value) && v.value.length) return true;
        continue;
      }
      if (Array.isArray(v)) {
        if (v.some(x => x != null && x !== '')) return true;
        continue;
      }
      if (v !== '' && !Number.isNaN(Number(v))) return true;
      if (typeof v === 'string' && v.length) return true;
    }
  }
  return false;
}

function isEmptyChartOption(option) {
  if (option == null || typeof option !== 'object') return true;
  if (option.__empty === true) return true;
  if (Object.prototype.hasOwnProperty.call(option, 'series')) {
    return !seriesHasPlottableData(option.series);
  }
  return true;
}

function emptyChartOption(message) {
  return {
    __empty: true,
    animation: false,
    backgroundColor: 'transparent',
    title: {
      text: message || '暂无数据',
      left: 'center',
      top: 'middle',
      textStyle: { color: '#8b949e', fontSize: 14, fontWeight: 'normal' },
    },
    xAxis: { show: false },
    yAxis: { show: false },
    series: [],
  };
}

function getChart(id) {
  if (!charts[id]) {
    const el = document.getElementById(id);
    if (!el) return null;
    charts[id] = echarts.init(el, null, { useDirtyRect: true });
  }
  return charts[id];
}

function updateChart(id, option, emptyMessage) {
  const c = getChart(id);
  if (!c) return;
  if (isEmptyChartOption(option)) {
    const msg = emptyMessage || (option && option.emptyMessage) || '暂无数据';
    c.clear();
    c.setOption(emptyChartOption(msg), true);
    chartEmptyState[id] = true;
    return;
  }
  c.clear();
  c.setOption(option, true);
  chartEmptyState[id] = false;
}

function showEmptyChart(id, message) {
  updateChart(id, { __empty: true, emptyMessage: message || '暂无数据' }, message || '暂无数据');
}

/** Default empty placeholders for tabs that often load without plottable data. */
const TAB_EMPTY_CHARTS = {
  overview: [
    ['chartIcTop', '暂无数据'],
    ['chartIcDist', '暂无数据'],
    ['chartIcOosTop', '暂无数据'],
    ['chartSourceDist', '暂无数据'],
    ['chartRandomBase', '暂无数据'],
  ],
  industry: [
    ['chartIndHeatmap', '暂无数据'],
    ['chartIndShowcase', '暂无数据'],
  ],
  backtest: [
    ['chartBtNav', '暂无回测结果'],
  ],
  ga: [
    ['chart-ga-fitness', '暂无 GA 结果'],
    ['chart-ga-weights', '暂无 GA 结果'],
    ['chart-ga-oos', '暂无 GA 结果'],
  ],
  wf: [
    ['chart-wf-equity2', '暂无 Walk-Forward 结果'],
    ['chart-wf-periods', '暂无 Walk-Forward 结果'],
    ['chart-wf-heatmap', '暂无 Walk-Forward 结果'],
    ['chart-wf-window-cmp', '暂无 Walk-Forward 结果'],
  ],
  unified: [
    ['chartUbtNav', '暂无统一回测结果'],
    ['chartUbtExcess', '暂无统一回测结果'],
  ],
  ic: [
    ['chart-ic-top', '暂无 IC 数据'],
    ['chart-ic-dist', '暂无 IC 数据'],
    ['chart-ic-test-result', '暂无检验结果'],
  ],
  daily: [
    ['chart-daily-history', '暂无信号历史'],
    ['chart-daily-nav', '暂无数据'],
    ['chart-daily-score', '暂无数据'],
    ['chart-daily-pnl', '暂无数据'],
    ['chart-daily-score-dist', '暂无数据'],
  ],
};

function ensureTabEmptyCharts(tabName) {
  const list = TAB_EMPTY_CHARTS[tabName];
  if (!list) return;
  for (const [id, msg] of list) {
    if (!document.getElementById(id)) continue;
    if (chartEmptyState[id] === false) continue;
    showEmptyChart(id, msg);
  }
}

// ponytail: Ctrl+wheel 缩放图表，普通滚轮正常滚动页面
document.addEventListener('wheel', (e) => {
  if (!e.ctrlKey) return;
  const el = e.target.closest('[_echarts_instance_]');
  if (!el) return;
  e.preventDefault();
  const chart = echarts.getInstanceByDom(el);
  if (!chart) return;
  const opt = chart.getOption();
  const dz = opt.dataZoom && opt.dataZoom[0];
  if (!dz) return;
  const delta = e.deltaY > 0 ? 8 : -8;
  chart.dispatchAction({ type: 'dataZoom', start: Math.max(0, (dz.start || 0) + delta), end: Math.min(100, (dz.end || 100) - delta) });
}, { capture: true, passive: false });

window.addEventListener('resize', () => {
  Object.values(charts).forEach(c => c && c.resize());
});

// tab 切换后 resize + 懒加载
const _tabLoaded = {};
const _tabLoaders = {
  overview: () => { ensureTabEmptyCharts('overview'); loadOverview(); },
  factors: () => { loadCombineFactors(); },
  policy: () => { loadFactorCoverage(); loadPolicyBatch(); loadLlmScores(); loadCorrelation(); loadPolicyRadar(); },
  candidates: () => { loadResearchCandidates(); },
  backtest: () => { ensureTabEmptyCharts('backtest'); loadBacktestFactors(); },
  ga: () => { ensureTabEmptyCharts('ga'); loadGaResult(); loadGaFactors(); },
  wf: () => { ensureTabEmptyCharts('wf'); loadWfResult(); },
  portfolio: () => { loadPortfolioValidation(); },
  unified: () => {
    ensureTabEmptyCharts('unified');
    const st = document.getElementById('ubt-status');
    if (st) st.textContent = '配置参数后点击"运行回测"';
  },
  ic: () => { ensureTabEmptyCharts('ic'); loadIcResult(); loadIcTestFactors(); loadIcTestResults(); },
  dual: () => {},
  daily: () => { ensureTabEmptyCharts('daily'); loadDailyResult(); loadDailyFundOptions(); },
  fetch: () => { loadDailyFetchPage(); },
  rolling: () => { loadRollingResult(); },
  industry: () => { ensureTabEmptyCharts('industry'); loadIndustrySpecificity(); },
};
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelectorAll('.section').forEach(x => x.classList.remove('active'));
  t.classList.add('active');
  const tabName = t.dataset.tab;
  document.getElementById('sec-' + tabName).classList.add('active');
  setTimeout(() => Object.values(charts).forEach(c => c && c.resize()), 50);
  // 懒加载：首次打开时加载
  if (!_tabLoaded[tabName] && _tabLoaders[tabName]) {
    _tabLoaded[tabName] = true;
    _tabLoaders[tabName]();
  }
}));

// ── 候选基金 ────────────────────────────────────────────────────────────────

function candidateLimit(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toLocaleString('zh-CN') : '-';
}

function candidateRows(tableId, countId, rows) {
  const tbody = document.querySelector(`#${tableId} tbody`);
  const count = document.getElementById(countId);
  if (count) count.textContent = `(${rows.length})`;
  if (!tbody) return;
  if (!rows.length) {
    tbody.innerHTML = '<tr><td colspan="7" style="color:var(--text2)">暂无候选</td></tr>';
    return;
  }
  tbody.innerHTML = rows.map(row => {
    const reasons = (row.reasons || []).map(htmlEscape).join('<br>');
    const warning = (row.warnings || []).map(htmlEscape).join('；');
    const state = htmlEscape(row.purchase_status || 'UNKNOWN');
    const status = row.research_candidate_allowed ? '可研究' : (warning || '待补数据');
    const color = row.research_candidate_allowed ? 'var(--green)' : 'var(--yellow)';
    return `<tr>
      <td>${htmlEscape(row.fund_code)}</td>
      <td style="min-width:170px">${htmlEscape(row.fund_name)}</td>
      <td style="min-width:210px;font-size:12px;color:var(--text2)">${reasons || '-'}</td>
      <td>${state}</td>
      <td>${candidateLimit(row.daily_purchase_limit)}</td>
      <td>${htmlEscape(row.purchase_as_of || row.data_as_of || '-')}</td>
      <td style="color:${color};min-width:130px">${status}</td>
    </tr>`;
  }).join('');
}

function candidateIssues(records) {
  const element = document.getElementById('candidateIssues');
  if (!element) return;
  if (!records.length) {
    element.textContent = '';
    return;
  }
  element.innerHTML = records.map(record => {
    const color = record.severity === 'error' ? 'var(--red)' : 'var(--yellow)';
    const code = htmlEscape(record.code || 'UNKNOWN');
    const message = htmlEscape(record.message || '');
    const fundCode = record.fund_code ? ` (${htmlEscape(record.fund_code)})` : '';
    return `<div style="color:${color}">${code}${fundCode}: ${message}</div>`;
  }).join('');
}

async function loadResearchCandidates() {
  const data = await fetchJson(API + '/api/research/candidates');
  const meta = document.getElementById('candidateMeta');
  if (!data) {
    if (meta) meta.textContent = '读取失败';
    candidateIssues([{ code: 'FETCH_FAILED', severity: 'error', message: '候选结果读取失败' }]);
    candidateRows('policyCandidateTable', 'policyCandidateCount', []);
    candidateRows('qdiiCandidateTable', 'qdiiCandidateCount', []);
    return;
  }
  if (meta) {
    const date = data.date || '-';
    const status = data.status || 'unavailable';
    meta.textContent = `${date} · ${status}`;
  }
  candidateIssues(data.issue_records || []);
  candidateRows('policyCandidateTable', 'policyCandidateCount', data.policy_candidates || []);
  candidateRows('qdiiCandidateTable', 'qdiiCandidateCount', data.us_qdii_candidates || []);
}

// ── 降采样 ──────────────────────────────────────────────────────────────────

function downsample(dates, values, maxPoints) {
  if (!dates.length || dates.length <= maxPoints) return { dates, values };
  const step = Math.ceil(dates.length / maxPoints);
  const d = [], v = [];
  for (let i = 0; i < dates.length; i += step) {
    const hi = Math.min(i + step, dates.length);
    let minIdx = i, maxIdx = i;
    for (let j = i; j < hi; j++) {
      if (values[j] < values[minIdx]) minIdx = j;
      if (values[j] > values[maxIdx]) maxIdx = j;
    }
    for (const idx of [minIdx, maxIdx].filter((x, k, a) => a.indexOf(x) === k).sort()) {
      d.push(dates[idx]); v.push(values[idx]);
    }
  }
  if (d[0] !== dates[0]) { d.unshift(dates[0]); v.unshift(values[0]); }
  if (d[d.length - 1] !== dates[dates.length - 1]) { d.push(dates[dates.length - 1]); v.push(values[values.length - 1]); }
  return { dates: d, values: v };
}

// ── 总览 ────────────────────────────────────────────────────────────────────

async function loadOverview() {
  try {
    const [factors, ic, wf, oos, rnd] = await Promise.all([
      fetchJson(API + '/api/factors'),
      fetchJson(API + '/api/ic?source=all'),
      fetchJson(API + '/api/walkforward'),
      fetchJson(API + '/api/ic?source=oos'),
      fetchJson(API + '/api/ic/random_baseline'),
    ]);
    if (!factors || !ic || !wf) {
      showEmptyChart('chartIcTop', '暂无数据');
      showEmptyChart('chartIcDist', '暂无数据');
      showEmptyChart('chartIcOosTop', '暂无数据');
      return;
    }

    const fCount = factors.n_factors || Object.keys(factors.factors || {}).length;
    const results = wf.results || [];
    const best = results.length ? results.reduce((a, b) => (a.sharpe || 0) > (b.sharpe || 0) ? a : b) : {};

    document.getElementById('kpiRow').innerHTML = [
      { label: '因子总数', value: fCount },
      { label: 'IC 测试因子', value: ic.factors_tested || '-' },
      { label: 'OOS 验证因子', value: (oos && oos.n_factors) || '-' },
      { label: '最佳 Sharpe', value: fmt(best.sharpe, 2), cls: '' },
      { label: '最佳年化', value: pct(best.annual_return), cls: cls(best.annual_return) },
    ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');

    // IC Top 20
    const icResults = ic.results || {};
    const sorted = Object.entries(icResults)
      .map(([k, v]) => ({ name: k.length > 28 ? k.slice(0, 26) + '..' : k, ic: v.spearman_ic || v.mean_ic || 0 }))
      .sort((a, b) => Math.abs(b.ic) - Math.abs(a.ic))
      .slice(0, 20);

    if (sorted.length) {
      updateChart('chartIcTop', {
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'category', data: sorted.map(s => s.name), axisLabel: { rotate: 45, fontSize: 10, color: '#8b949e' } },
        yAxis: { type: 'value', name: 'IC', axisLabel: { color: '#8b949e' } },
        series: [{ type: 'bar', data: sorted.map(s => ({ value: +s.ic.toFixed(4), itemStyle: { color: s.ic >= 0 ? '#3fb950' : '#f85149' } })) }],
        grid: { bottom: 100, left: 60, right: 20, top: 20 },
      });
    } else {
      showEmptyChart('chartIcTop', '暂无数据');
    }

    // IC 分布
    const allIc = Object.values(icResults).map(v => v.spearman_ic || v.mean_ic || 0).filter(v => v !== 0);
    if (allIc.length) {
      const bins = {};
      allIc.forEach(v => { const b = Math.round(v * 100) / 100; bins[b] = (bins[b] || 0) + 1; });
      const binKeys = Object.keys(bins).map(Number).sort((a, b) => a - b);

      updateChart('chartIcDist', {
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'category', data: binKeys.map(b => b.toFixed(2)), axisLabel: { color: '#8b949e' } },
        yAxis: { type: 'value', name: '频次', axisLabel: { color: '#8b949e' } },
        series: [{ type: 'bar', data: binKeys.map(b => bins[b]), itemStyle: { color: '#58a6ff' } }],
        grid: { left: 60, right: 20, top: 20 },
      });
    } else {
      showEmptyChart('chartIcDist', '暂无数据');
    }

    // 因子来源分布（注册表）
    try {
      const srcMeta = await loadFactorSourceMeta(factors);
      if (srcMeta && srcMeta.sources && srcMeta.sources.length) {
        updateChart('chartSourceDist', {
          tooltip: { trigger: 'item' },
          legend: { bottom: 0, textStyle: { color: '#8b949e' } },
          series: [{
            type: 'pie', radius: ['38%', '68%'], center: ['50%', '44%'],
            label: { color: '#8b949e', fontSize: 11, formatter: '{b}\n{c}' },
            data: srcMeta.sources.map(s => ({ name: s.name, value: s.count })),
          }],
        });
      } else {
        showEmptyChart('chartSourceDist', '暂无数据');
      }
    } catch (e) {
      console.error('loadSourceDist:', e);
      showEmptyChart('chartSourceDist', '暂无数据');
    }

    // OOS IC Top 10（walk-forward，IS/OOS 分离）
    const oosResults = (oos && oos.results) || {};
    const oosSorted = Object.entries(oosResults)
      .map(([k, v]) => ({ name: k.length > 28 ? k.slice(0, 26) + '..' : k, ic: v.wf_oos_ic || 0 }))
      .filter(s => s.ic !== 0)
      .sort((a, b) => Math.abs(b.ic) - Math.abs(a.ic))
      .slice(0, 10);
    if (oosSorted.length) {
      updateChart('chartIcOosTop', {
        tooltip: { trigger: 'axis' },
        xAxis: { type: 'category', data: oosSorted.map(s => s.name), axisLabel: { rotate: 45, fontSize: 10, color: '#8b949e' } },
        yAxis: { type: 'value', name: 'OOS IC', axisLabel: { color: '#8b949e' } },
        series: [{ type: 'bar', data: oosSorted.map(s => ({ value: +s.ic.toFixed(4), itemStyle: { color: s.ic >= 0 ? '#3fb950' : '#f85149' } })) }],
        grid: { bottom: 100, left: 60, right: 20, top: 20 },
      });
    } else {
      showEmptyChart('chartIcOosTop', '暂无数据');
    }

    // 随机因子 IC 基线（置换零分布 + 假阳性率）
    try {
      renderRandomBaseline(rnd);
    } catch (e) {
      console.error('renderRandomBaseline:', e);
      showEmptyChart('chartRandomBase', '暂无数据');
    }
  } catch (e) {
    console.error('loadOverview:', e);
    showEmptyChart('chartIcTop', '暂无数据');
    showEmptyChart('chartIcDist', '暂无数据');
    showEmptyChart('chartIcOosTop', '暂无数据');
    showEmptyChart('chartSourceDist', '暂无数据');
    showEmptyChart('chartRandomBase', '暂无数据');
  }
}

// ── 随机因子基线 ──────────────────────────────────────────────────────────────

function renderRandomBaseline(payload) {
  const dist = (payload && payload.random_dist) || null;
  const real = (payload && payload.real_dist) || null;
  const fp = (payload && payload.false_positive) || null;
  const arr = (payload && payload.distributions && payload.distributions.random_abs_ics) || [];
  if (!dist || !arr.length || !real) {
    showEmptyChart('chartRandomBase', '暂无数据');
    return;
  }
  const bins = {};
  arr.forEach(v => {
    const b = Math.round(v * 1000) / 1000;
    bins[b] = (bins[b] || 0) + 1;
  });
  const binKeys = Object.keys(bins).map(Number).sort((a, b) => a - b);
  const markData = [];
  if (dist.p95 != null) markData.push({ name: '随机p95', xAxis: dist.p95, lineStyle: { color: '#f0883e', type: 'dashed' }, label: { formatter: '随机p95 ' + dist.p95, color: '#f0883e' } });
  if (dist.p99 != null) markData.push({ name: '随机p99', xAxis: dist.p99, lineStyle: { color: '#f85149', type: 'dashed' }, label: { formatter: '随机p99 ' + dist.p99, color: '#f85149' } });
  if (real.p50 != null) markData.push({ name: '真实p50', xAxis: real.p50, lineStyle: { color: '#3fb950', type: 'dashed' }, label: { formatter: '真实p50 ' + real.p50, color: '#3fb950' } });
  if (real.p95 != null) markData.push({ name: '真实p95', xAxis: real.p95, lineStyle: { color: '#3fb950', type: 'dashed' }, label: { formatter: '真实p95 ' + real.p95, color: '#3fb950' } });

  updateChart('chartRandomBase', {
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'value', name: '|mean IC|', axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '频次', axisLabel: { color: '#8b949e' } },
    series: [{
      type: 'bar', data: binKeys.map(b => bins[b]),
      itemStyle: { color: '#58a6ff', opacity: 0.75 }, barWidth: '99%',
      markLine: { symbol: 'none', data: markData, label: { fontSize: 10 } },
    }],
    grid: { left: 60, right: 24, top: 24, bottom: 40 },
  });

  const el = document.getElementById('chartRandomBase');
  const card = el ? el.closest('.card') : null;
  const span = card ? card.querySelector('h3 span') : null;
  if (span) {
    const above95 = fp && fp.real_above_p95_pct != null ? pct(fp.real_above_p95_pct) : '-';
    const above99 = fp && fp.real_above_p99_pct != null ? pct(fp.real_above_p99_pct) : '-';
    span.textContent = `（随机 n=${payload.n_random}，随机p95=${dist.p95}，随机p99=${dist.p99}；真实 n=${payload.n_real} 超过随机p95 ${above95}、超过p99 ${above99}，研究用途）`;
  }
}

// ── 行业特异性 ──────────────────────────────────────────────────────────────

async function loadIndustrySpecificity() {
  try {
    const data = await fetchJson(API + '/api/industry/factor_specificity');
    if (!data || !data.cross_h10 || !data.diag) {
      showEmptyChart('chartIndHeatmap', '暂无数据');
      showEmptyChart('chartIndShowcase', '暂无数据');
      return;
    }
    const names = data.industry_names || {};
    const summary = (data.summary && data.summary.base) || {};
    const nameOf = c => `${c} ${names[c] || ''}`.trim();

    document.getElementById('indKpiRow').innerHTML = [
      { label: '行业数', value: summary.n_industry || Object.keys(data.diag).length },
      { label: '自家 IC 均值', value: fmt(summary.own_mean, 4) },
      { label: '其他池 IC 均值', value: fmt(summary.other_mean, 4) },
      { label: '市场池 IC 均值', value: fmt(summary.market_mean, 4) },
      { label: '自家为正占比', value: pct(summary.own_pos_pct), cls: '' },
      { label: '自家>其他占比', value: pct(summary.own_gt_other_mean_pct), cls: '' },
    ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');

    const cross = data.cross_h10.base || {};
    const codes = Object.keys(cross);
    const cells = [];
    let bound = 0;
    codes.forEach((ci, xi) => {
      const row = cross[ci] || {};
      codes.forEach((cj, yi) => {
        const v = row[cj];
        if (v == null || !Number.isFinite(v)) return;
        bound = Math.max(bound, Math.abs(v));
        cells.push([xi, yi, +v.toFixed(4)]);
      });
    });
    if (!cells.length) {
      showEmptyChart('chartIndHeatmap', '暂无数据');
    } else {
      updateChart('chartIndHeatmap', {
        tooltip: {
          position: 'top',
          formatter: p => {
            const ci = codes[p.value[0]], cj = codes[p.value[1]];
            return `${nameOf(ci)} × ${nameOf(cj)}<br>IC(h10): ${p.value[2]}`;
          },
        },
        grid: { left: 130, right: 30, top: 20, bottom: 120 },
        xAxis: { type: 'category', data: codes, axisLabel: { rotate: 90, fontSize: 9, color: '#8b949e', interval: 0 } },
        yAxis: { type: 'category', data: codes, axisLabel: { fontSize: 9, color: '#8b949e' } },
        visualMap: {
          min: -bound, max: bound, calculable: true, orient: 'horizontal', left: 'center', bottom: 10,
          textStyle: { color: '#8b949e' },
          inRange: { color: ['#f85149', '#161b22', '#3fb950'] },
        },
        series: [{ type: 'heatmap', data: cells, emphasis: { itemStyle: { borderColor: '#ffffff', borderWidth: 1 } } }],
      });
    }

    const showcase = data.showcase || {};
    const indCodes = Object.keys(showcase);
    const poolKeys = ['agri_pool', 'auto_pool', 'battery_pool', 'semi_pool', 'market_pool'];
    const poolLabels = { agri_pool: '农业池', auto_pool: '汽车池', battery_pool: '电池池', semi_pool: '半导体池', market_pool: '市场池' };
    const poolColors = ['#58a6ff', '#3fb950', '#f0883e', '#bc8cff', '#8b949e'];
    if (!indCodes.length) {
      showEmptyChart('chartIndShowcase', '暂无数据');
    } else {
      updateChart('chartIndShowcase', {
        tooltip: { trigger: 'axis' },
        legend: { bottom: 0, textStyle: { color: '#8b949e' } },
        xAxis: { type: 'category', data: indCodes.map(c => nameOf(c)), axisLabel: { rotate: 15, fontSize: 10, color: '#8b949e' } },
        yAxis: { type: 'value', name: 'IC(h10)', axisLabel: { color: '#8b949e' } },
        series: poolKeys.map((pk, i) => ({
          name: poolLabels[pk], type: 'bar',
          data: indCodes.map(c => {
            const v = showcase[c].base && showcase[c].base[pk];
            return v == null || !Number.isFinite(v) ? null : +v.toFixed(4);
          }),
          itemStyle: { color: poolColors[i] },
        })),
        grid: { left: 60, right: 24, top: 24, bottom: 70 },
      });
    }
  } catch (e) {
    console.error('loadIndustrySpecificity:', e);
    showEmptyChart('chartIndHeatmap', '暂无数据');
    showEmptyChart('chartIndShowcase', '暂无数据');
  }
}

// ── 因子库 ──────────────────────────────────────────────────────────────────

let factorData = null;

async function loadFactors() {
  try {
  factorData = await fetchJson(API + '/api/factors');
  if (!factorData) return;
  const factors = factorData.factors || {};
  const sel = document.getElementById('factorSource');
  fillSourceSelect(sel, await loadFactorSourceMeta(factors), 'all', '全部来源');
  sel.addEventListener('change', renderFactorTable);
  document.getElementById('factorSort').addEventListener('change', renderFactorTable);
  renderFactorTable();
  } catch (e) { console.error('loadFactors:', e); }
}

function renderFactorTable() {
  if (!factorData) return;
  const factors = factorData.factors || {};
  const src = document.getElementById('factorSource').value;
  const sortVal = document.getElementById('factorSort').value;
  const sortKey = sortVal === 'icir' ? 'icir' : sortVal === 'oos_ic' ? 'wf_oos_ic' : 'mean_ic';
  const hasOosOnly = document.getElementById('factorHasOos')?.checked === true;
  let rows = Object.entries(factors).map(([id, f]) => ({ id, ...f }));
  if (src !== 'all') rows = rows.filter(r => r.source === src);
  if (hasOosOnly) rows = rows.filter(r => (r.oos_months || 0) > 0);
  rows.sort((a, b) => Math.abs(b[sortKey] || 0) - Math.abs(a[sortKey] || 0));

  document.getElementById('factorCount').textContent = `(${rows.length})`;
  document.querySelector('#factorTable tbody').innerHTML = rows.map(r => {
    const name = r.name || r.feature_name || r.id;
    const comp = r.computation || '';
    const compShort = comp.length > 50 ? comp.slice(0, 48) + '..' : comp;
    return `<tr>
      <td title="${r.id}" data-factor="${r.id}" style="cursor:pointer;color:var(--accent)">${name.slice(0, 36)}</td>
      <td>${r.source || '-'}</td>
      <td>${r.category || '-'}</td>
      <td title="${comp}">${compShort}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(r.icir, 2)}</td>
      <td>${pct(r.positive_pct)}</td>
      <td class="${cls(r.wf_oos_ic)}" title="walk-forward OOS IC">${fmt(r.wf_oos_ic)}</td>
      <td title="OOS 月数">${r.oos_months || '-'}</td>
      <td>${r.direction > 0 ? '&#x25B2;' : '&#x25BC;'}</td>
    </tr>`;
  }).join('');
}

// Factor batch IC significance test
async function factorBatchTest() {
  const btn = document.getElementById('factor-batch-test');
  const progressEl = document.getElementById('factor-batch-progress');
  if (btn) btn.disabled = true;
  if (progressEl) progressEl.textContent = '计算中...';
  try {
    const r = await fetch(API + '/api/batch_ic_significance', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ method: 'newey_west', alpha: 0.05, max_funds: 100 }),
    });
    const d = await r.json();
    if (!d.ok) { if (progressEl) progressEl.textContent = d.error || '失败'; return; }
    const results = d.results || {};
    const total = Object.keys(results).length;
    const passed = Object.values(results).filter(r => r.verdict === 'pass' && r.fdr_significant !== false).length;
    if (progressEl) progressEl.textContent = `${passed}/${total} 显著`;
    // Store results and re-render table with significance column
    window._factorSigResults = results;
    renderFactorTableWithSig(results);
  } catch (err) {
    if (progressEl) progressEl.textContent = '请求失败';
  }
  if (btn) btn.disabled = false;
}

function renderFactorTableWithSig(sigResults) {
  if (!factorData) return;
  const factors = factorData.factors || {};
  const src = document.getElementById('factorSource').value;
  const sortKey = document.getElementById('factorSort').value === 'icir' ? 'icir' : 'mean_ic';
  let rows = Object.entries(factors).map(([id, f]) => ({ id, ...f }));
  if (src !== 'all') rows = rows.filter(r => r.source === src);
  rows.sort((a, b) => Math.abs(b[sortKey] || 0) - Math.abs(a[sortKey] || 0));

  document.getElementById('factorCount').textContent = `(${rows.length})`;
  document.querySelector('#factorTable thead tr').innerHTML =
    '<th>因子</th><th>来源</th><th>类别</th><th>计算</th><th>IC</th><th>ICIR</th><th>WF-IC</th><th>WF-ICIR</th><th>衰减</th><th>正IC%</th><th>方向</th><th>显著性</th>';
  document.querySelector('#factorTable tbody').innerHTML = rows.map(r => {
    const name = r.name || r.feature_name || r.id;
    const comp = r.computation || '';
    const compShort = comp.length > 50 ? comp.slice(0, 48) + '..' : comp;
    const sig = sigResults[r.id] || sigResults[name];
    let sigCell = '-';
    let wfIc = '-', wfIcir = '-', decayCell = '-';
    if (sig) {
      const pass = sig.verdict === 'pass' && sig.fdr_significant !== false;
      const pv = typeof sig.p_value === 'number' ? sig.p_value.toFixed(4) : '?';
      const adjP = typeof sig.adjusted_p === 'number' ? sig.adjusted_p.toFixed(4) : '?';
      const icon = pass ? '&#x2713;' : '&#x2717;';
      const color = pass ? 'var(--green)' : 'var(--red)';
      sigCell = `<span style="color:${color}">${icon}</span> <span style="color:var(--text2);font-size:11px">p=${pv} adj=${adjP}</span>`;
      // Walk-forward
      if (sig.wf_ic != null) {
        wfIc = `<span class="${cls(sig.wf_ic)}">${fmt(sig.wf_ic)}</span>`;
        wfIcir = fmt(sig.wf_icir, 2);
        const decay = sig.wf_decay;
        if (decay != null) {
          const decayPct = (decay * 100).toFixed(0);
          const dColor = Math.abs(decay) < 0.3 ? 'var(--green)' : Math.abs(decay) < 0.6 ? 'var(--yellow, #f0a030)' : 'var(--red)';
          decayCell = `<span style="color:${dColor}">${decayPct}%</span>`;
        }
      }
    }
    return `<tr>
      <td title="${r.id}" data-factor="${r.id}" style="cursor:pointer;color:var(--accent)">${name.slice(0, 36)}</td>
      <td>${r.source || '-'}</td>
      <td>${r.category || '-'}</td>
      <td title="${comp}">${compShort}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(r.icir, 2)}</td>
      <td>${wfIc}</td>
      <td>${wfIcir}</td>
      <td>${decayCell}</td>
      <td>${pct(r.positive_pct)}</td>
      <td>${r.direction > 0 ? '&#x25B2;' : '&#x25BC;'}</td>
      <td>${sigCell}</td>
    </tr>`;
  }).join('');
}

// ── NAV ─────────────────────────────────────────────────────────────────────

let navItems = [];  // [{code, name}]
let navCurrentCode = '012922';
let navNameMap = {};

async function loadNavList() {
  try {
  const data = await fetchJson(API + '/api/nav_list');
  navItems = data?.items || [];
  navNameMap = Object.fromEntries(navItems.map(it => [it.code, it.name]));
  if (!navItems.length) return;

  const input = document.getElementById('navSearch');
  const dropdown = document.getElementById('navDropdown');
  let activeIdx = -1;

  function renderDropdown(query) {
    const q = query.trim().toLowerCase();
    const pool = q ? navItems.filter(it => it.code.includes(q) || it.name.toLowerCase().includes(q)) : navItems;
    const matches = pool.slice(0, 50);
    if (!matches.length) { dropdown.classList.remove('show'); return; }

    dropdown.innerHTML = matches.map((it, i) => {
      const display = it.name ? `${it.code} ${it.name}` : it.code;
      const label = q ? display.replace(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi'), '<span class="match">$1</span>') : display;
      return `<div class="opt${i === activeIdx ? ' hl' : ''}" data-code="${it.code}">${label}</div>`;
    }).join('');
    dropdown.classList.add('show');
  }

  input.addEventListener('input', () => { activeIdx = -1; renderDropdown(input.value); });
  input.addEventListener('focus', () => renderDropdown(input.value));
  input.addEventListener('keydown', (e) => {
    const opts = dropdown.querySelectorAll('.opt');
    if (e.key === 'ArrowDown') { activeIdx = Math.min(activeIdx + 1, opts.length - 1); renderDropdown(input.value); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { activeIdx = Math.max(activeIdx - 1, 0); renderDropdown(input.value); e.preventDefault(); }
    else if (e.key === 'Enter') {
      if (activeIdx >= 0 && opts[activeIdx]) selectNavCode(opts[activeIdx].dataset.code);
      else if (opts.length === 1) selectNavCode(opts[0].dataset.code);
    }
  });
  dropdown.addEventListener('click', (e) => {
    const opt = e.target.closest('.opt');
    if (opt) selectNavCode(opt.dataset.code);
  });
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.search-wrap')) dropdown.classList.remove('show');
  });
  document.getElementById('navDays').addEventListener('change', loadNavChart);

  selectNavCode('012922');
  } catch (e) { console.error('loadNavList:', e); }
}

function selectNavCode(code) {
  navCurrentCode = code;
  const name = navNameMap[code] || '';
  document.getElementById('navSearch').value = name ? `${code} ${name}` : code;
  document.getElementById('navDropdown').classList.remove('show');
  document.getElementById('navCodeLabel').textContent = name || code;
  loadNavChart();
}

async function loadNavChart() {
  try {
  const code = navCurrentCode;
  const days = document.getElementById('navDays').value;
  const data = await fetchJson(`${API}/api/nav/${code}?days=${days}`);
  if (!data || data.error) return;

  const rows = data.data || [];
  if (!rows.length) return;

  const dates = rows.map(r => r.date);
  const navs = rows.map(r => +r.nav);
  const rets = rows.map(r => +(r.daily_return_pct || 0));

  // ponytail: 三图共享同一套降采样日期，确保 crosshair 同步时 date 查找一致
  const MAX_PTS = 500;
  let sIdx = null;
  if (dates.length > MAX_PTS) {
    const step = Math.ceil(dates.length / MAX_PTS);
    sIdx = [];
    for (let i = 0; i < dates.length; i += step) sIdx.push(i);
    if (sIdx[sIdx.length - 1] !== dates.length - 1) sIdx.push(dates.length - 1);
  }
  const pick = (arr) => sIdx ? sIdx.map(i => arr[i]) : arr;

  // 净值曲线
  const sDates = pick(dates);
  const sNavs = pick(navs);
  updateChart('chartNav', {
    title: { text: `${code} ${navNameMap[code] || ''}  最近${days}天  (${rows.length}条)`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 60, top: 0 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: sDates, axisLabel: { color: '#8b949e', fontSize: 11 }, boundaryGap: false },
    yAxis: { type: 'value', name: 'NAV', scale: true, axisLabel: { color: '#8b949e' }, splitLine: { lineStyle: { color: '#21262d' } } },
    series: [{
      type: 'line', data: sNavs, symbol: 'none', smooth: 0.1,
      lineStyle: { color: '#58a6ff', width: 2 },
      areaStyle: { color: 'rgba(88,166,255,.12)' },
    }],
    dataZoom: [DZ_INSIDE, { type: 'slider', height: 24, bottom: 8 }],
    grid: { left: 60, right: 20, bottom: 60, top: 30 },
  });

  // 滚动30日收益率
  const rollDates = [], rollRets = [];
  const w = Math.min(30, navs.length - 1);
  for (let i = w; i < navs.length; i++) {
    rollDates.push(dates[i]);
    const base = navs[i - w];
    rollRets.push(base === 0 ? 0 : (navs[i] - base) / base);
  }
  // 对滚动收益也用同样的均匀采样步长
  let rIdx = null;
  if (rollDates.length > MAX_PTS) {
    const step = Math.ceil(rollDates.length / MAX_PTS);
    rIdx = [];
    for (let i = 0; i < rollDates.length; i += step) rIdx.push(i);
    if (rIdx[rIdx.length - 1] !== rollDates.length - 1) rIdx.push(rollDates.length - 1);
  }
  const rPick = (arr) => rIdx ? rIdx.map(i => arr[i]) : arr;
  updateChart('chartNavDist', {
    tooltip: { trigger: 'axis', formatter: p => p[0].axisValue + '<br/>30日收益: ' + (p[0].value * 100).toFixed(2) + '%' },
    xAxis: { type: 'category', data: rPick(rollDates), axisLabel: { color: '#8b949e' }, boundaryGap: false },
    yAxis: { type: 'value', axisLabel: { color: '#8b949e', formatter: v => (v * 100).toFixed(0) + '%' }, splitLine: { lineStyle: { color: '#21262d' } } },
    series: [{
      type: 'line', data: rPick(rollRets), symbol: 'none', smooth: 0.1,
      lineStyle: { color: '#58a6ff', width: 1.5 },
      areaStyle: { color: 'rgba(88,166,255,.15)' },
      markLine: { silent: true, data: [{ yAxis: 0, lineStyle: { color: '#30363d' } }] },
    }],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 10 },
  });

  // 回撤曲线
  let peak = navs[0];
  const dd = navs.map(v => { peak = Math.max(peak, v); return peak === 0 ? 0 : (v - peak) / peak; });
  updateChart('chartDrawdown', {
    tooltip: { trigger: 'axis', formatter: p => p[0].axisValue + '<br/>回撤: ' + (p[0].value * 100).toFixed(2) + '%' },
    xAxis: { type: 'category', data: sDates, axisLabel: { color: '#8b949e' }, boundaryGap: false },
    yAxis: { type: 'value', name: '回撤', axisLabel: { color: '#8b949e', formatter: v => (v * 100).toFixed(0) + '%' }, splitLine: { lineStyle: { color: '#21262d' } } },
    series: [{ type: 'line', data: pick(dd), symbol: 'none', smooth: 0.1, lineStyle: { color: '#f85149', width: 1.5 }, areaStyle: { color: 'rgba(248,81,73,.12)' } }],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 10 },
  });

  bindNavZoomSync();
  } catch (e) { console.error('loadNavChart:', e); }
}

// ── 回测 ────────────────────────────────────────────────────────────────────

async function runBacktest() {
  const fund = document.getElementById('bt-fund').value.trim();
  if (!fund) { alert('请输入基金代码'); return; }
  const status = document.getElementById('bt-status');
  const btn = document.getElementById('btRunBtn');
  const cred = document.getElementById('btCred');
  status.textContent = '回测中...';
  if (btn && btn.dataset.gateLocked !== '1') btn.disabled = true;
  const body = {
    fund_code: fund,
    start: document.getElementById('bt-start').value,
    end: document.getElementById('bt-end').value,
    initial_cash: parseFloat(document.getElementById('bt-cash').value) || 100000,
    strategy: document.getElementById('bt-strategy').value,
  };
  // 因子驱动策略：收集选中的因子和权重
  if (body.strategy === 'factor') {
    const sel = collectBtFactorWeights();
    if (sel.factors.length) { body.factors = sel.factors; body.weights = sel.weights; }
  }
  try {
    const res = await apiRequest(API + '/api/backtest/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.blocked || isBlockedPayload(res.data)) {
      status.textContent = formatBlockedMessage(res.data, 'backtest_run');
      if (cred) renderCredibilityBanner(cred, res.data || {}, { allowRaw: true });
      return;
    }
    if (!res.ok) {
      status.textContent = '错误: ' + (res.data?.error || ('HTTP ' + res.status));
      return;
    }
    const d = res.data || {};
    if (d.error) { status.textContent = '错误: ' + d.error; return; }
    if (!d.dates || !d.dates.length) { status.textContent = '无数据（基金无NAV或日期范围无交集）'; return; }
    status.textContent = `完成 (${d.dates.length}天)`;
    if (cred) renderCredibilityBanner(cred, d, { allowRaw: true });
    drawBacktestKpi(d);
    drawBacktestNav(d);
    drawBacktestTrades(d.trades || []);
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
  } finally {
    restoreScopedButton('btRunBtn');
  }
}

function drawBacktestKpi(d) {
  const m = d.metrics || {};
  const stratLabel = d.strategy === 'score' ? '评分驱动' : '因子驱动';
  document.getElementById('btKpi').innerHTML = [
    { label: '基金', value: d.fund_code },
    { label: '策略', value: stratLabel },
    { label: '总收益', value: pct(m.total_return), cls: cls(m.total_return) },
    { label: '年化', value: pct(m.annual_return), cls: cls(m.annual_return) },
    { label: 'Sharpe', value: fmt(m.sharpe, 2) },
    { label: '最大回撤', value: pct(m.max_drawdown), cls: 'neg' },
    { label: '交易次数', value: m.trade_count || 0 },
    { label: '交易日', value: m.n_days || 0 },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawBacktestNav(d) {
  const dates = d.dates || [], nav = d.nav || [];
  if (!dates.length) return;
  const nav0 = nav[0] || 1;
  const ds = downsample(dates, nav, 400);
  updateChart('chartBtNav', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.name}: ${p.value}`).join('<br/>') },
    legend: { data: ['组合NAV'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: ds.dates, axisLabel: { color: '#8b949e', fontSize: 10 } },
    yAxis: { type: 'value', name: 'NAV', axisLabel: { color: '#8b949e' }, scale: true },
    series: [{
      name: '组合NAV', type: 'line', showSymbol: false, lineStyle: { width: 2, color: '#58a6ff' },
      areaStyle: { color: 'rgba(88,166,255,0.08)' },
      data: ds.values.map(v => +v.toFixed(2)),
    }],
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
    dataZoom: [DZ_INSIDE],
  });
}

function drawBacktestTrades(trades) {
  const tbody = document.querySelector('#btTrades tbody');
  if (!tbody) return;
  const cnt = document.getElementById('btTradeCount');
  if (cnt) cnt.textContent = `(${trades.length} 笔)`;
  tbody.innerHTML = trades.map(t => {
    const isBuy = t.action === 'buy';
    return `<tr>
      <td>${htmlEscape(t.date)}</td>
      <td class="${isBuy ? 'pos' : 'neg'}">${htmlEscape(t.action)}</td>
      <td>${fmt(t.amount, 0)}</td>
      <td>${fmt(t.nav, 4)}</td>
      <td style="font-size:11px;color:var(--text2)">${htmlEscape(t.reason || '')}</td>
    </tr>`;
  }).join('');
}

// ── 回测因子选择器 ──────────────────────────────────────────────────────────

let _btFactors = []; // [{name, source, direction, mean_ic}]
const _btUnchecked = new Set(); // 跟踪未选中的因子
const _btWeights = new Map(); // 因子名→权重，跨 re-render 保留

/**
 * 从 /api/ic/factors 加载因子列表，填充来源下拉，首次渲染因子面板。
 * @async
 */
async function loadBacktestFactors() {
  const data = await fetchJson(API + '/api/ic/factors');
  if (!data || !data.factors) return;
  _btFactors = Object.values(data.factors).map(f => ({
    name: f.name, source: f.source, direction: f.direction,
    mean_ic: f.mean_ic, icir: f.icir, ic_status: f.ic_status,
  }));
  // 填充来源下拉
  const sel = document.getElementById('btFactorSource');
  if (sel) {
    const factorsByName = Object.fromEntries(_btFactors.map(f => [f.name, f]));
    fillSourceSelect(sel, await loadFactorSourceMeta(factorsByName), '', '全部来源');
  }
  renderBtFactors();
}

/**
 * 渲染回测因子列表（带勾选框+权重输入）。
 * 会先将当前 DOM 状态（勾选+权重）同步到 _btUnchecked/_btWeights 缓存，
 * 再按搜索/来源筛选后重新渲染，权重从缓存恢复（未缓存则默认 1/n）。
 */
function renderBtFactors() {
  const container = document.getElementById('btFactorList');
  if (!container) return;
  // 先同步当前勾选状态 + 权重到缓存
  container.querySelectorAll('input[type=checkbox]').forEach(cb => {
    if (cb.checked) _btUnchecked.delete(cb.dataset.fname);
    else _btUnchecked.add(cb.dataset.fname);
  });
  container.querySelectorAll('input[data-wfname]').forEach(inp => {
    const v = parseFloat(inp.value);
    if (!isNaN(v)) _btWeights.set(inp.dataset.wfname, v);
  });
  const search = (document.getElementById('btFactorSearch')?.value || '').toLowerCase();
  const srcFilter = document.getElementById('btFactorSource')?.value || '';
  const filtered = _btFactors.filter(f => {
    if (srcFilter && f.source !== srcFilter) return false;
    if (search && !f.name.toLowerCase().includes(search)) return false;
    return true;
  });
  const n = _btFactors.length || 1;
  container.innerHTML = filtered.map(f => {
    const checked = !_btUnchecked.has(f.name);
    const w = _btWeights.get(f.name) ?? (1 / n);
    return `<label style="display:flex;align-items:center;gap:6px;padding:3px 6px;font-size:12px;cursor:pointer;border-bottom:1px solid var(--border)" data-fname="${f.name}">
      <input type="checkbox" data-fname="${f.name}" ${checked ? 'checked' : ''} onchange="updateBtFactorCount()">
      <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${f.name}">${f.name}</span>
      <span style="color:var(--text2);font-size:10px;white-space:nowrap">${f.source}</span>
      <input type="number" step="0.01" style="width:60px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:3px;padding:2px 4px;font-size:11px" data-wfname="${f.name}" value="${w.toFixed(3)}" title="权重">
    </label>`;
  }).join('');
  updateBtFactorCount();
}

function filterBtFactors() { renderBtFactors(); }

function updateBtFactorCount() {
  const checks = document.querySelectorAll('#btFactorList input[type=checkbox]:checked');
  const el = document.getElementById('btFactorCount');
  if (el) el.textContent = `已选 ${checks.length} 个因子`;
}

/**
 * 收集当前勾选的因子名和对应权重，供回测请求使用。
 * @returns {{ factors: string[], weights: number[] }}
 */
function collectBtFactorWeights() {
  const checks = document.querySelectorAll('#btFactorList input[type=checkbox]:checked');
  const factors = [], weights = [];
  checks.forEach(cb => {
    const name = cb.dataset.fname;
    const wInput = document.querySelector(`input[data-wfname="${name}"]`);
    factors.push(name);
    weights.push(parseFloat(wInput?.value) || 0);
  });
  return { factors, weights };
}

function setBtEqualWeight() {
  const checks = document.querySelectorAll('#btFactorList input[type=checkbox]:checked');
  const n = checks.length || 1;
  checks.forEach(cb => {
    const wInput = document.querySelector(`input[data-wfname="${cb.dataset.fname}"]`);
    if (wInput) wInput.value = (1 / n).toFixed(3);
  });
}

function selectBtAllFactors() {
  _btUnchecked.clear();
  document.querySelectorAll('#btFactorList input[type=checkbox]').forEach(cb => cb.checked = true);
  updateBtFactorCount();
}

function clearBtFactors() {
  _btFactors.forEach(f => _btUnchecked.add(f.name));
  document.querySelectorAll('#btFactorList input[type=checkbox]').forEach(cb => cb.checked = false);
  updateBtFactorCount();
}

// 策略切换时显示/隐藏因子面板
document.getElementById('bt-strategy')?.addEventListener('change', function() {
  const panel = document.getElementById('btFactorPanel');
  if (panel) panel.style.display = this.value === 'factor' ? '' : 'none';
});

// ── 政策因子 ────────────────────────────────────────────────────────────────

// ── 政策信号热力图 ─────────────────────────────────────────────────────────

/**
 * 渲染热力图 + 绑定点击→行业分析
 * @param {{dates:string[], sectors:string[], matrix:number[][]}} hm
 */
function _renderHeatmap(hm) {
  if (!hm || !Array.isArray(hm.dates) || !hm.dates.length) {
    console.warn('[heatmap] empty data'); return;
  }
  if (!Array.isArray(hm.matrix) || !hm.matrix.length) {
    console.warn('[heatmap] empty matrix'); return;
  }

  try {
    const { dates, sectors, matrix } = hm;
    const maxVal = Math.max(...matrix.map(m => m[2] || 0), 1);

    updateChart('chartHeatmap', {
      tooltip: {
        confine: true,
        formatter: p => {
          if (!p.data) return '';
          const [di, si, val] = p.data;
          const d = dates[di] ?? '?';
          const s = sectors[si] ?? '?';
          return `${d}<br>${s}: ${val}`;
        },
      },
      xAxis: {
        type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 },
        splitArea: { show: true },
      },
      yAxis: {
        type: 'category', data: sectors, axisLabel: { color: '#8b949e', fontSize: 10 },
        splitArea: { show: true },
      },
      visualMap: {
        min: 0, max: maxVal, calculable: true,
        orient: 'horizontal', left: 'center', bottom: 0,
        inRange: { color: ['#161b22', '#0d419d', '#58a6ff', '#d29922', '#f85149'] },
        textStyle: { color: '#8b949e' },
      },
      series: [{
        type: 'heatmap', data: matrix,
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.5)' } },
        progressive: 1000,
        progressiveThreshold: 3000,
      }],
      grid: { left: 100, right: 30, bottom: 60, top: 10 },
      dataZoom: [DZ_INSIDE, DZ_SLIDER],
    });

    // 点击行业 → 加载收益对比
    const chart = getChart('chartHeatmap');
    if (chart) {
      chart.off('click');
      chart.on('click', params => {
        if (params.componentType !== 'series' || !params.data) return;
        const sectorName = sectors[params.data[1]];
        if (sectorName) loadSectorAnalysis(sectorName);
      });
    }
  } catch (e) { console.error('[heatmap] render error:', e); }
}

/**
 * 渲染研报覆盖密度堆叠柱状图 + 点击联动
 * @param {{dates:string[], sectors:string[], counts:Object<string,number[]>}} sent
 */
function _renderReportCount(sent) {
  if (!sent || !Array.isArray(sent.dates) || !sent.dates.length) {
    console.warn('[reportCount] empty data'); return;
  }
  if (!Array.isArray(sent.sectors) || !sent.sectors.length) {
    console.warn('[reportCount] no sectors'); return;
  }

  try {
    const palette = ['#58a6ff','#3fb950','#d29922','#f85149','#bc8cff','#79c0ff','#56d364','#e3b341','#ff7b72','#d2a8ff','#a5d6ff','#7ee787'];
    updateChart('chartReportCount', {
      tooltip: { trigger: 'axis', confine: true },
      legend: { data: sent.sectors, textStyle: { color: '#8b949e', fontSize: 10 }, top: 0, type: 'scroll' },
      xAxis: { type: 'category', data: sent.dates, axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 } },
      yAxis: { type: 'value', name: '研报数', axisLabel: { color: '#8b949e' }, nameTextStyle: { color: '#8b949e' } },
      series: sent.sectors.map((sec, i) => ({
        name: sec, type: 'bar', stack: 'total', barMaxWidth: 6,
        itemStyle: { color: palette[i % palette.length] },
        data: sent.counts[sec] || [],
      })),
      grid: { left: 50, right: 20, bottom: 60, top: 40 },
      dataZoom: [DZ_INSIDE, DZ_SLIDER],
    });

    // 点击行业 → 加载收益对比
    const chart = getChart('chartReportCount');
    if (chart) {
      chart.off('click');
      chart.on('click', params => {
        if (params.seriesName && sent.sectors.includes(params.seriesName)) {
          loadSectorAnalysis(params.seriesName);
        }
      });
    }
  } catch (e) { console.error('[reportCount] render error:', e); }
}

/**
 * 渲染政策事件散点图
 * @param {{events:{date:string,score:number,direction:string,title:string,sectors:string[]}[]}} ev
 */
function _renderEvents(ev) {
  if (!ev || !Array.isArray(ev.events) || !ev.events.length) {
    console.warn('[events] empty data'); return;
  }

  try {
    // 按日期分组，取每天最高分事件
    const byDate = {};
    ev.events.forEach(e => {
      if (!e || !e.date) return;
      if (!byDate[e.date] || Math.abs(e.score ?? 0) > Math.abs(byDate[e.date].score ?? 0)) {
        byDate[e.date] = e;
      }
    });
    const sorted = Object.values(byDate).sort((a, b) => a.date.localeCompare(b.date));
    if (!sorted.length) { console.warn('[events] no valid events after dedup'); return; }

    updateChart('chartEvents', {
      tooltip: {
        confine: true,
        formatter: p => {
          const e = sorted[p.dataIndex];
          if (!e) return '';
          const dir = e.direction === 'positive' ? '&#x25B2;' : e.direction === 'negative' ? '&#x25BC;' : '&#x25CF;';
          const sectors = Array.isArray(e.sectors) ? e.sectors.join(', ') : '-';
          return `${e.date} ${dir}<br>分数: ${e.score}<br>${e.title}<br>行业: ${sectors}`;
        },
      },
      xAxis: {
        type: 'category', data: sorted.map(e => e.date),
        axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 },
      },
      yAxis: { type: 'value', name: '信号分数', axisLabel: { color: '#8b949e' } },
      series: [{
        type: 'scatter', symbolSize: (val, params) => Math.max(8, Math.abs((sorted[params.dataIndex]?.score || 0)) * 4),
        data: sorted.map(e => ({
          value: e.score,
          itemStyle: { color: e.direction === 'positive' ? '#3fb950' : e.direction === 'negative' ? '#f85149' : '#d29922' },
        })),
      }],
      grid: { left: 60, right: 20, bottom: 80, top: 20 },
      dataZoom: [DZ_INSIDE],
    });
  } catch (e) { console.error('[events] render error:', e); }
}

// ── 因子覆盖检测 + 补全 ─────────────────────────────────────────────────────

async function loadFactorCoverage() {
  try {
    const d = await fetchJson(`${API}/api/policy/missing_dates`);
    if (!d) return;
    const el = document.getElementById('factorCoverage');
    if (!el) return;
    let text = `已覆盖 ${d.covered}/${d.total_trading_days} 天 (${d.coverage_pct}%)`;
    if (d.missing.length > 0) {
      const shown = d.missing.slice(-5).map(s => s.slice(5));
      text += `，缺失: ${shown.join(', ')}${d.missing.length > 5 ? '...' : ''}`;
    } else {
      text += '，无缺失';
    }
    el.textContent = text;
    const btn = document.getElementById('btnBackfill');
    if (btn) btn.disabled = d.today_filled;
    if (d.today_filled) {
      document.getElementById('backfillStatus').textContent = '今日已补全';
    }
  } catch (e) { console.error('[factorCoverage] error:', e); }
}

async function backfillToday() {
  const btn = document.getElementById('btnBackfill');
  const status = document.getElementById('backfillStatus');
  if (btn) btn.disabled = true;
  if (status) status.textContent = '采集中，请稍候...';
  try {
    const r = await fetch(`${API}/api/policy/backfill_today`, {method: 'POST'});
    const d = r.ok ? await r.json() : null;
    if (!d) { if (status) status.textContent = '请求失败'; if (btn) btn.disabled = false; return; }
    if (status) status.textContent = d.msg || (d.ok ? '完成' : '失败');
    if (d.ok) {
      loadFactorCoverage(); // 会根据 today_filled 设置按钮状态
    } else {
      if (btn) btn.disabled = false;
    }
  } catch (e) {
    if (status) status.textContent = '请求异常: ' + e.message;
    if (btn) btn.disabled = false;
  }
}

// ── 行业研报每日增量 ─────────────────────────────────────────────────────────

async function runIndustryDaily() {
  const btn = document.getElementById('btnIndustryDaily');
  const status = document.getElementById('industryDailyStatus');
  if (btn) btn.disabled = true;
  if (status) status.textContent = '启动中...';
  try {
    const r = await fetch(`${API}/api/task/start/industry_daily`, {method: 'POST'});
    const d = r.ok ? await r.json() : null;
    if (!d) { if (status) status.textContent = '启动失败'; if (btn) btn.disabled = false; return; }
    if (status) status.textContent = `任务 ${d.task_id} 运行中...`;
    const poll = setInterval(async () => {
      try {
        const t = await fetchJson(`${API}/api/task/${d.task_id}`);
        if (!t) return;
        if (status) {
          const last = t.log_lines && t.log_lines.length ? t.log_lines[t.log_lines.length - 1] : '';
          status.textContent = `[${t.status}] ${last ? last.slice(0, 70) : ''}`;
        }
        if (t.status === 'done') { clearInterval(poll); if (btn) btn.disabled = false; if (status) status.textContent = '完成 ✅ 热力已更新'; }
        if (t.status === 'error' || t.status === 'failed') { clearInterval(poll); if (btn) btn.disabled = false; if (status) status.textContent = '失败: ' + (t.error || '见日志'); }
      } catch (e) { /* 轮询失败继续 */ }
    }, 1500);
  } catch (e) {
    if (status) status.textContent = '请求异常: ' + e.message;
    if (btn) btn.disabled = false;
  }
}

// ── 批量加载政策数据 ─────────────────────────────────────────────────────────

async function loadPolicyBatch() {
  try {
    const el = document.getElementById('heatmapRange');
    const days = el ? el.value : 180;
    const d = await fetchJson(`${API}/api/policy/batch?days=${days}`);
    if (!d) { console.warn('[policyBatch] null response'); return; }

    _renderHeatmap(d.heatmap);
    _renderReportCount(d.sentiment);
    _renderEvents(d.events);
    _linkPolicyCharts();
  } catch (e) { console.error('[policyBatch] error:', e); }
}

// 联动政策区域所有图表的 dataZoom
let _linkingZoom = false;
function _linkPolicyCharts() {
  const ids = ['chartHeatmap', 'chartReportCount', 'chartEvents'];
  const chartInstances = ids.map(id => getChart(id)).filter(Boolean);
  if (chartInstances.length < 2) return;

  // 解除旧监听
  chartInstances.forEach(c => c.off('dataZoom'));

  // 联动（防递归）
  chartInstances.forEach((c, i) => {
    c.on('dataZoom', () => {
      if (_linkingZoom) return;
      _linkingZoom = true;
      const opt = c.getOption();
      const dz = opt.dataZoom[0];
      chartInstances.forEach((other, j) => {
        if (i === j) return;
        other.dispatchAction({ type: 'dataZoom', start: dz.start, end: dz.end });
      });
      _linkingZoom = false;
    });
  });
}

// 范围选择器同步：改任一个 → 同步其余行业视图的 range
function _syncSectorRange(val) {
  for (const id of ['heatmapRange', 'reportCountRange', 'eventsRange']) {
    const el = document.getElementById(id);
    if (el && el.value !== val) { el.value = val; }
  }
}

// 绑定范围选择器事件（带空值防护）
function _bindPolicyRangeListeners() {
  const ids = ['heatmapRange', 'reportCountRange', 'eventsRange'];
  for (const id of ids) {
    const el = document.getElementById(id);
    if (!el) { console.warn(`[policy] range element #${id} not found`); continue; }
    el.addEventListener('change', e => { _syncSectorRange(e.target.value); loadPolicyBatch(); });
  }
}
_bindPolicyRangeListeners();

// ── 行业收益对比 ─────────────────────────────────────────────────────────
function closeSectorAnalysis() {
  const card = document.getElementById('sectorAnalysisCard');
  if (card) card.style.display = 'none';
  setTimeout(() => {
    charts['chartHeatmap']?.resize();
    charts['chartReportCount']?.resize();
    charts['chartEvents']?.resize();
  }, 50);
}

/**
 * 前值填充：srcMap 里有的日期用值，没有的沿用上一个有效值
 */
function _fillForward(dates, srcMap) {
  let last = null;
  return dates.map(dt => {
    if (srcMap[dt] != null) last = srcMap[dt];
    return last;
  });
}

/**
 * 20日滚动均值 + min-max 归一化到目标范围
 */
function _normalizeSignal(dates, sigMap, targetMin, targetRange) {
  const WIN = 20;
  const rawSig = dates.map(dt => sigMap[dt] ?? 0);
  const sigMa = rawSig.map((_, i) => {
    const s = Math.max(0, i - WIN + 1);
    const slice = rawSig.slice(s, i + 1);
    return +(slice.reduce((a, b) => a + b, 0) / slice.length).toFixed(2);
  });
  const sigMin = Math.min(...sigMa);
  const sigMax = Math.max(...sigMa);
  const sigRange = sigMax - sigMin || 1;
  return sigMa.map(v => +((v - sigMin) / sigRange * targetRange + targetMin).toFixed(2));
}

/**
 * 点击热力图行业后调用：拉取该行业的信号+基金均值收益+指数收益，
 * 渲染双轴对比图（左轴累计收益%，右轴信号累积）。
 */
async function loadSectorAnalysis(sector) {
  if (!sector || typeof sector !== 'string') {
    console.warn('[sectorAnalysis] invalid sector:', sector); return;
  }

  try {
    const days = document.getElementById('heatmapRange')?.value ?? 180;
    const url = `${API}/api/policy/sector_analysis?sector=${encodeURIComponent(sector)}&days=${days}`;
    const d = await fetchJson(url);
    if (!d || d.error) { console.warn('[sectorAnalysis] no data:', d?.error || 'null'); return; }

    // 显示卡片
    const card = document.getElementById('sectorAnalysisCard');
    if (!card) { console.error('[sectorAnalysis] #sectorAnalysisCard not found'); return; }
    card.style.display = '';
    const title = document.getElementById('sectorAnalysisTitle');
    if (title) title.textContent = `${sector} — 收益对比(${d.sector_fund_count || 0}只行业基金)`;
    card.scrollIntoView({ behavior: 'smooth', block: 'start' });

    // 以基金日期为基准轴
    const fundArr = Array.isArray(d.fund_avg_return) ? d.fund_avg_return : [];
    const dates = fundArr.map(r => r.date);
    if (!dates.length) { console.warn('[sectorAnalysis] empty fund_avg_return'); return; }

    // 构建映射
    const sigMap = Object.fromEntries((d.sector_signal || []).map(r => [r.date, r.value]));
    const fundMap = Object.fromEntries(fundArr.map(r => [r.date, r.ret]));
    const sectorFundMap = Object.fromEntries((d.sector_fund_avg_return || []).map(r => [r.date, r.ret]));
    const indexMaps = {};
    for (const [name, arr] of Object.entries(d.index_returns || {})) {
      if (Array.isArray(arr)) indexMaps[name] = Object.fromEntries(arr.map(r => [r.date, r.ret]));
    }

    // 各序列
    const fundSeries = _fillForward(dates, fundMap);
    const sectorFundSeries = _fillForward(dates, sectorFundMap);
    const sectorFundLabel = `${sector}基金均值(${d.sector_fund_count || 0}只)`;

    // 计算收益范围（用于信号归一化目标）
    const allRetVals = [...fundSeries, ...sectorFundSeries, ...Object.values(indexMaps).map(m => _fillForward(dates, m))].flat().filter(v => v != null);
    const retMin = allRetVals.length ? Math.min(...allRetVals) : -10;
    const retMax = allRetVals.length ? Math.max(...allRetVals) : 10;
    const retRange = retMax - retMin || 1;
    const sigNorm = _normalizeSignal(dates, sigMap, retMin, retRange);

    const INDEX_COLORS = { '沪深300': '#d29922', '上证指数': '#f85149', '深证成指': '#a371f7', '创业板指': '#3fb950' };
    const series = [
      { name: '全市场基金均值%', type: 'line', data: fundSeries, symbol: 'none', lineStyle: { color: '#58a6ff', width: 2.5 } },
      { name: sectorFundLabel, type: 'line', data: sectorFundSeries, symbol: 'none', lineStyle: { color: '#f0883e', width: 2.5 } },
      { name: `${sector}信号(20日均,归一化)`, type: 'line', data: sigNorm, symbol: 'none', lineStyle: { color: '#8b949e', width: 1.5, type: 'dashed' } },
    ];
    for (const [name, idxMap] of Object.entries(indexMaps)) {
      series.push({ name, type: 'line', data: _fillForward(dates, idxMap), symbol: 'none', lineStyle: { color: INDEX_COLORS[name] || '#666', width: 1.5 } });
    }

    // 渲染（requestAnimationFrame 确保容器有尺寸）
    const chartDom = document.getElementById('chartSectorAnalysis');
    if (!chartDom) { console.error('[sectorAnalysis] #chartSectorAnalysis not found'); return; }
    requestAnimationFrame(() => {
      try {
        const old = echarts.getInstanceByDom(chartDom);
        if (old) old.dispose();
        const chart = echarts.init(chartDom);
        charts['chartSectorAnalysis'] = chart;
        chart.setOption({
          tooltip: { trigger: 'axis', confine: true },
          legend: { data: series.map(s => s.name), textStyle: { color: '#8b949e' }, top: 0 },
          xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 10, rotate: 30 } },
          yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
          series,
          dataZoom: [
            { type: 'inside', zoomOnMouseWheel: true, moveOnMouseWheel: false },
            { type: 'slider', height: 20, bottom: 8, borderColor: 'transparent', backgroundColor: '#161b22', fillerColor: 'rgba(88,166,255,.15)', handleStyle: { color: '#58a6ff' } },
          ],
          grid: { left: 60, right: 60, bottom: 50, top: 40 },
        });
      } catch (e) { console.error('[sectorAnalysis] render error:', e); }
    });
  } catch (e) { console.error('[sectorAnalysis] fetch error:', e); }
}

// ── LLM评分分布 ────────────────────────────────────────────────────────────

/**
 * 渲染LLM评分：左饼图（分布）+ 右折线（趋势）
 */
function _renderLlmScores(d) {
  if (!d) { console.warn('[llmScores] null data'); return; }

  try {
    const dist = d.total_distribution || {};
    const distData = Object.entries(dist)
      .sort((a, b) => Number(a[0]) - Number(b[0]))
      .map(([k, v]) => ({
        name: k > 0 ? `+${k}` : String(k),
        value: v,
        itemStyle: { color: Number(k) > 0 ? '#3fb950' : Number(k) < 0 ? '#f85149' : '#8b949e' },
      }));

    const rows = Array.isArray(d.data) ? d.data : [];

    updateChart('chartLlmScores', {
      tooltip: { trigger: 'item' },
      title: [
        { text: '评分分布', left: '25%', top: 0, textStyle: { color: '#c9d1d9', fontSize: 13 } },
        { text: '日均评分趋势', left: '70%', top: 0, textStyle: { color: '#c9d1d9', fontSize: 13 } },
      ],
      grid: [{ left: '55%', right: 20, top: 30, bottom: 30 }],
      xAxis: [{
        type: 'category', data: rows.map(r => r.date),
        gridIndex: 0, axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 },
      }],
      yAxis: [{ type: 'value', name: '均分', gridIndex: 0, axisLabel: { color: '#8b949e' } }],
      series: [
        {
          type: 'pie', radius: ['30%', '60%'], center: ['25%', '55%'],
          data: distData, label: { color: '#8b949e', fontSize: 11 },
        },
        {
          type: 'line', xAxisIndex: 0, yAxisIndex: 0,
          data: rows.map(r => r.mean_score), symbol: 'circle', symbolSize: 4,
          lineStyle: { color: '#58a6ff', width: 2 }, smooth: 0.1,
          areaStyle: { color: 'rgba(88,166,255,0.1)' },
        },
      ],
      dataZoom: [{ ...DZ_INSIDE, xAxisIndex: [0], bottom: 5 }],
    });
  } catch (e) { console.error('[llmScores] render error:', e); }
}

async function loadLlmScores() {
  try {
    const el = document.getElementById('llmRange');
    const days = el ? el.value : 90;
    const d = await fetchJson(`${API}/api/policy/llm_scores?days=${days}`);
    _renderLlmScores(d);
  } catch (e) { console.error('[llmScores] fetch error:', e); }
}

(function _bindLlmRange() {
  const el = document.getElementById('llmRange');
  if (el) el.addEventListener('change', loadLlmScores);
  else console.warn('[llmScores] #llmRange not found');
})();

// ── 信号与NAV关联 ──────────────────────────────────────────────────────────

let corrFundCode = '';

/**
 * 渲染关联图：双Y轴 左=政策总分 右=NAV
 */
function _renderCorrelation(d) {
  if (!d || !Array.isArray(d.data) || !d.data.length) {
    console.warn('[correlation] empty data'); return;
  }

  try {
    const rows = d.data;
    const corr = d.correlation;
    const label = document.getElementById('corrLabel');
    if (label && corr) {
      const color = corr.spearman >= 0 ? '#3fb950' : '#f85149';
      label.innerHTML = `Spearman: <b style="color:${color}">${corr.spearman}</b> (p=${corr.p_value})`;
    } else if (label) {
      label.textContent = '';
    }

    const dates = rows.map(r => r.date);
    const navBase = rows[0]?.nav || 1;
    const navNorm = rows.map(r => ((r.nav || 0) / navBase * 100).toFixed(2));

    updateChart('chartCorrelation', {
      tooltip: { trigger: 'axis' },
      legend: { data: ['政策总分', 'NAV(归一化)'], textStyle: { color: '#8b949e' } },
      xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 } },
      yAxis: [
        { type: 'value', name: '政策分', axisLabel: { color: '#8b949e' } },
        { type: 'value', name: 'NAV', axisLabel: { color: '#8b949e' } },
      ],
      series: [
        { name: '政策总分', type: 'line', data: rows.map(r => r.total_score), symbol: 'none', lineStyle: { color: '#58a6ff', width: 2 }, smooth: 0.1 },
        { name: 'NAV(归一化)', type: 'line', yAxisIndex: 1, data: navNorm, symbol: 'none', lineStyle: { color: '#3fb950', width: 2 }, smooth: 0.1 },
      ],
      dataZoom: [DZ_INSIDE],
      grid: { left: 60, right: 60, bottom: 40, top: 40 },
    });
  } catch (e) { console.error('[correlation] render error:', e); }
}

async function loadCorrelation() {
  try {
    const params = new URLSearchParams({ days: '365' });
    if (corrFundCode) params.set('fund_code', corrFundCode);
    const d = await fetchJson(`${API}/api/policy/nav_correlation?${params}`);
    _renderCorrelation(d);
  } catch (e) { console.error('[correlation] fetch error:', e); }
}

// NAV 搜索框复用
(function _initCorrSearch() {
  const input = document.getElementById('corrNavSearch');
  const dd = document.getElementById('corrNavDropdown');
  if (!input || !dd) { console.warn('[correlation] search elements not found'); return; }

  input.addEventListener('focus', () => {
    if (typeof navItems !== 'undefined' && navItems.length) dd.classList.add('show');
  });
  input.addEventListener('input', () => {
    if (typeof navItems === 'undefined') return;
    const q = input.value.trim().toLowerCase();
    dd.innerHTML = navItems
      .filter(it => !q || it.code.includes(q) || (it.name || '').toLowerCase().includes(q))
      .slice(0, 30)
      .map(it => `<div class="opt" data-code="${it.code}">${it.code} ${it.name || ''}</div>`)
      .join('');
    dd.classList.add('show');
  });
  dd.addEventListener('click', e => {
    const opt = e.target.closest('.opt');
    if (!opt) return;
    corrFundCode = opt.dataset.code;
    input.value = corrFundCode + ' ' + ((typeof navNameMap !== 'undefined' && navNameMap[corrFundCode]) || '');
    dd.classList.remove('show');
    loadCorrelation();
  });
  document.addEventListener('click', e => {
    if (!e.target.closest('.search-wrap')) dd.classList.remove('show');
  });
})();

// ── NAV dataZoom + tooltip 三图同步 ────────────────────────────────────────
// dataZoom: 手动按日期值同步（解决不同起始日的错位）
// tooltip: echarts.connect 内置同步
const NAV_IDS = ['chartNav', 'chartNavDist', 'chartDrawdown'];
let navSyncing = false;

function bindNavZoomSync() {
  let dzTimer = null;
  for (const id of NAV_IDS) {
    const c = charts[id];
    if (!c || c._dzBound) continue;
    c._dzBound = true;

    // dataZoom 防抖同步（按日期值）
    c.on('dataZoom', () => {
      if (navSyncing) return;
      clearTimeout(dzTimer);
      dzTimer = setTimeout(() => {
        navSyncing = true;
        const opt = c.getOption();
        const dz = opt.dataZoom && opt.dataZoom[0];
        if (dz) {
          for (const tid of NAV_IDS) {
            if (tid === id) continue;
            const tc = charts[tid];
            if (tc) tc.dispatchAction({ type: 'dataZoom', startValue: dz.startValue, endValue: dz.endValue });
          }
        }
        navSyncing = false;
      }, 50);
    });

    // axisPointer 竖线同步（rAF + 33ms 时间门槛，~30fps，避免重绘风暴）
    let tipPending = false, tipLastTime = 0;
    const syncTip = (idx) => {
      const xData = c.getOption().xAxis[0]?.data;
      if (idx == null || !xData) return;
      const dateStr = xData[idx];
      if (!dateStr) return;
      for (const tid of NAV_IDS) {
        if (tid === id) continue;
        const tc = charts[tid];
        if (!tc) continue;
        const txData = tc.getOption().xAxis[0]?.data;
        if (!txData) continue;
        if (!txData._idxMap) txData._idxMap = new Map(txData.map((d, i) => [d, i]));
        const tIdx = txData._idxMap.get(dateStr);
        if (tIdx >= 0) tc.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: tIdx });
      }
    };
    c.on('updateAxisPointer', (e) => {
      const idx = e.dataIndex != null ? e.dataIndex : (e.axesInfo?.[0]?.value);
      if (idx == null) return;
      c._tipIdx = idx;
      const now = performance.now();
      if (now - tipLastTime < 33) {  // ponytail: ~30fps cap, rAF alone still fires 60/s
        if (!tipPending) {
          tipPending = true;
          requestAnimationFrame(() => { tipPending = false; tipLastTime = performance.now(); syncTip(c._tipIdx); });
        }
        return;
      }
      tipLastTime = now;
      syncTip(idx);
    });

    // 鼠标离开时隐藏其他图 tooltip
    c.getZr().on('mouseout', () => {
      for (const tid of NAV_IDS) {
        if (tid === id) continue;
        const tc = charts[tid];
        if (tc) tc.dispatchAction({ type: 'hideTip' });
      }
    });
  }
}

// ── 策略引擎 ─────────────────────────────────────────────────────────────────

let ws = null;
const taskLogs = {};  // task_id → log lines array

function initWs() {
  if (ws && ws.readyState === WebSocket.OPEN) return;
  if (ws && ws.readyState === WebSocket.CONNECTING) return;  // already connecting, _pendingMsg will fire on open
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws/task`);
  ws.onopen = () => {
    console.log('ws connected');
    if (ws._pendingMsg) { ws.send(ws._pendingMsg); ws._pendingMsg = null; }
    (ws._pendingMsgs || []).forEach(msg => ws.send(msg));
    ws._pendingMsgs = [];
  };
  ws.onclose = () => setTimeout(initWs, 3000);
  ws.onmessage = (e) => {
    try { handleWsMsg(JSON.parse(e.data)); } catch (err) { console.error('ws parse error:', err); }
  };
}

function sendWsPayload(payload) {
  initWs();
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(payload);
  } else if (ws) {
    ws._pendingMsgs = ws._pendingMsgs || [];
    ws._pendingMsgs.push(payload);
  }
}

function taskUiName(taskName) {
  if (taskName === 'gp_evolve') return 'factor_mine';
  if (taskName === 'daily_pipeline') return 'daily_fetch';
  return taskName;
}

// walkforward 实时权益曲线数据
const wfEquity = { periods: [], schemes: {}, benchmark: [] };

// Walk-Forward 独立页面数据
const wfPageData = { results: [], cumulative: {}, benchmarkCum: [], periods: [], perPeriodRet: {} };

// GA 实时数据
const gaData = { gens: [], bestFit: [], avgFit: [], windows: [], oosIc: [], cumIc: [], weightHistory: [], windowDetails: [], top3PerWindow: [], allExpressions: [], factorNames: [] };

// GP 表达式语法高亮
function highlightExpr(expr) {
  if (!expr) return '';
  expr = expr.replace(/[<>&]/g, c => ({'<':'&lt;','>':'&gt;','&':'&amp;'})[c]);
  const ops = new Set(['add', 'sub', 'mul', 'div', 'sqrt', 'log', 'abs', 'neg']);
  return expr.replace(/([a-zA-Z_][\w.]*)|([\d.]+)|([(),])/g, (m, ident, num, punct) => {
    if (ident) {
      const color = ops.has(m) ? '#58a6ff' : '#3fb950';
      return `<span style="color:${color}">${m}</span>`;
    }
    if (num) return `<span style="color:#f0883e">${m}</span>`;
    if (punct) return `<span style="color:#8b949e">${m}</span>`;
    return m;
  });
}

// gplearn 表达式 → LaTeX（递归下降）
function exprToLatex(expr) {
  if (!expr) return '';
  let pos = 0;
  function parse() {
    // 跳过空白
    while (pos < expr.length && expr[pos] === ' ') pos++;
    // 读取 token
    let tok = '';
    while (pos < expr.length && '(), \t'.indexOf(expr[pos]) === -1) {
      tok += expr[pos++];
    }
    while (pos < expr.length && expr[pos] === ' ') pos++;
    // 函数调用 op(...)
    if (pos < expr.length && expr[pos] === '(') {
      pos++; // skip '('
      const args = [];
      while (pos < expr.length && expr[pos] !== ')') {
        args.push(parse());
        if (pos < expr.length && expr[pos] === ',') pos++;
      }
      if (pos < expr.length) pos++; // skip ')'
      switch (tok) {
        case 'add': return `\\left(${args[0]} + ${args[1]}\\right)`;
        case 'sub': return `\\left(${args[0]} - ${args[1]}\\right)`;
        case 'mul': return `${args[0]} \\cdot ${args[1]}`;
        case 'div': return `\\frac{${args[0]}}{${args[1]}}`;
        case 'sqrt': return `\\sqrt{${args[0]}}`;
        case 'log': return `\\ln\\left(${args[0]}\\right)`;
        case 'abs': return `\\left|${args[0]}\\right|`;
        case 'neg': return `-\\left(${args[0]}\\right)`;
        default: return `\\mathrm{${tok}}\\!\\left(${args.join(', ')}\\right)`;
      }
    }
    // 数字
    if (/^[\d.]+$/.test(tok)) return tok;
    // 因子名：用 \text{} 包裹，下标处理
    const short = tok.length > 20 ? tok.slice(0, 18) + '\\ldots' : tok;
    return `\\text{${short.replace(/_/g, '\\_')}}`;
  }
  try { return parse(); } catch { return expr; }
}

// 渲染表达式为 KaTeX HTML（失败时 fallback 到 highlightExpr）
function renderExpr(expr) {
  if (!expr) return '';
  if (typeof katex === 'undefined') return highlightExpr(expr);
  try {
    const latex = exprToLatex(expr);
    const html = katex.renderToString(latex, { throwOnError: false, displayMode: false });
    // katex-error 说明 LaTeX 无效，回退到语法高亮
    if (!html || html.includes('katex-error')) return highlightExpr(expr);
    return html;
  } catch { return highlightExpr(expr); }
}

// 确保 KaTeX CSS 加载（JS 可能先于 CSS 到达，导致公式不可见）
(function ensureKatexCss() {
  function checkAndFix() {
    if (typeof katex === 'undefined') return; // JS都没加载，不用管
    // 检测 CSS 是否生效：创建测试元素看计算样式
    var test = document.createElement('span');
    test.className = 'katex';
    test.style.cssText = 'position:absolute;visibility:hidden';
    test.textContent = 'x';
    document.body.appendChild(test);
    var cs = getComputedStyle(test);
    var hasFont = cs.fontFamily.indexOf('KaTeX') >= 0;
    document.body.removeChild(test);
    if (!hasFont) {
      // CSS 没加载，注入备用源
      var link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = 'https://lib.baomitu.com/KaTeX/0.16.11/katex.min.css';
      document.head.appendChild(link);
    }
  }
  // 页面加载后检测，给 CDN 一点时间
  if (document.readyState === 'complete') setTimeout(checkAndFix, 1000);
  else window.addEventListener('load', function() { setTimeout(checkAndFix, 1000); });
})();

// GP expression panel — compact list with IC test gate
function drawGpExprPanel(topExpr) {
  let panel = document.getElementById('gp-expr-panel');
  if (!panel) {
    const sec = document.getElementById('sec-ga');
    if (!sec) return;
    panel = document.createElement('div');
    panel.id = 'gp-expr-panel';
    panel.className = 'card';
    panel.style.marginTop = '16px';
    const resultCard = sec.querySelector('.card');
    if (resultCard) resultCard.after(panel);
    else sec.appendChild(panel);
  }
  if (!topExpr || !topExpr.length) { panel.innerHTML = ''; return; }
  const countOptions = [10, 15, 20, 25, 30].map(n => `<option value="${n}" ${n === topExpr.length ? 'selected' : ''}>${n}</option>`).join('');
  panel.innerHTML = `<h3 style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">` +
    `<span>Top 表达式</span>` +
    `<select id="gp-top-count" onchange="gpTopCountChange(this.value)" style="font-size:12px;padding:1px 4px;background:var(--card);color:var(--text);border:1px solid var(--border);border-radius:4px">${countOptions}</select>` +
    `<button class="btn" id="gp-batch-test" onclick="gpBatchTest()" style="font-size:12px;padding:2px 10px">一键检验</button>` +
    `<span id="gp-batch-progress" style="color:var(--text2);font-size:12px"></span>` +
    `</h3>` +
    `<div style="overflow-x:auto"><table class="gp-compact-tbl"><thead><tr>` +
    `<th>#</th><th>表达式</th><th>OOS IC</th><th>Train</th><th>衰减</th><th>复杂度</th><th>操作</th>` +
    `</tr></thead><tbody>` +
    topExpr.map((e, i) => {
      const ic = e.avg_oos_ic || 0;
      const icClass = ic >= 0 ? 'pos' : 'neg';
      const decay = e.oos_decay != null ? e.oos_decay : 0;
      const decayColor = decay > 0.8 ? 'var(--red)' : decay > 0.5 ? 'var(--orange)' : 'var(--text2)';
      return `<tr>` +
        `<td class="gp-idx">${i + 1}</td>` +
        `<td class="gp-formula">${renderExpr(e.expression)}</td>` +
        `<td class="gp-ic ${icClass}">${fmt(ic)}</td>` +
        `<td class="gp-meta">${fmt(e.avg_train_fitness, 4)}</td>` +
        `<td class="gp-meta" style="color:${decayColor}">${(decay * 100).toFixed(0)}%</td>` +
        `<td class="gp-meta">${e.complexity || '-'}</td>` +
        `<td class="gp-actions">` +
          `<button class="btn btn-gp-ic" onclick="gpIcTest(${i}, this)">IC检验</button>` +
          `<span class="gp-ic-status" id="gp-ic-st-${i}"></span> ` +
          `<button class="btn btn-gp-reg" disabled onclick="gpRegister(${i})">注册为因子</button>` +
        `</td>` +
      `</tr>`;
    }).join('') +
    `</tbody></table></div>`;
}

// IC test gate per expression
async function gpIcTest(idx, btn) {
  const exprs = gaData.allExpressions || (window._lastGaResult?.result?.top_expressions) || [];
  const expr = exprs[idx];
  if (!expr) return;
  const statusEl = document.getElementById(`gp-ic-st-${idx}`);
  btn.disabled = true;
  btn.textContent = '...';
  if (statusEl) statusEl.textContent = '';
  try {
    const nTested = (gaData.allExpressions || []).length || 20;
    const r = await fetch(API + '/api/gp_ic_test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expression: expr.expression, method: 'newey_west', alpha: 0.05, n_factors_tested: nTested }),
    });
    const d = await r.json();
    const row = btn.closest('tr');
    const regBtn = row?.querySelector('.btn-gp-reg');
    const pv = (typeof d.p_value === 'number' && !isNaN(d.p_value)) ? ` p=${d.p_value.toFixed(4)}` : '';
    // Additional test indicators
    const boot = d.bootstrap_ci || {};
    const harvey = d.harvey_test || {};
    const dsr = d.deflated_sr || {};
    const bootOk = boot.contains_zero === false;
    const harveyOk = harvey.pass === true;
    const dsrOk = dsr.significant === true;
    const nwOk = d.verdict === 'pass';
    const extraPass = [bootOk, harveyOk, dsrOk].filter(Boolean).length;
    const finalPass = nwOk && extraPass >= 2;
    const icon = finalPass ? '&#x2713;' : '&#x2717;';
    const iconColor = finalPass ? 'var(--green)' : 'var(--red)';
    const tooltip = `NW:${nwOk?'pass':'fail'}${pv} | CI:${bootOk?'pass':'fail'} | Harvey:${harveyOk?'pass':'fail'} | DSR:${dsrOk?'pass':'fail'} (${extraPass}/3)`;
    if (statusEl) statusEl.innerHTML = `<span style="color:${iconColor}">${icon}</span><div class="gp-ic-tip">${tooltip}</div>`;
    if (regBtn) regBtn.disabled = !finalPass;
  } catch (err) {
    if (statusEl) statusEl.innerHTML = '<span style="color:var(--red)">err</span>';
  }
  btn.disabled = false;
  btn.textContent = 'IC检验';
}

function gpTopCountChange(n) {
  const all = gaData.allExpressions || [];
  const topExpr = all.slice(0, parseInt(n));
  drawGpExprPanel(topExpr);
  drawGpFactorTable(topExpr);
  applyCapabilityLocks();
}

// Batch IC test — all expressions sequentially
async function gpBatchTest() {
  const rows = document.querySelectorAll('.gp-compact-tbl tbody tr');
  if (!rows.length) return;
  const batchBtn = document.getElementById('gp-batch-test');
  const progressEl = document.getElementById('gp-batch-progress');
  if (batchBtn) batchBtn.disabled = true;
  const total = rows.length;
  let pass = 0;
  for (let i = 0; i < total; i++) {
    if (progressEl) progressEl.textContent = `${i + 1}/${total}`;
    const btn = rows[i].querySelector('.btn-gp-ic');
    if (btn) {
      await gpIcTest(i, btn);
      const regBtn = rows[i].querySelector('.btn-gp-reg');
      if (regBtn && !regBtn.disabled) pass++;
    }
  }
  if (progressEl) progressEl.textContent = `完成 ${pass}/${total} 通过`;
  if (batchBtn) batchBtn.disabled = false;
}

function drawGaFitness() {
  if (!gaData.bestFit.length) { showEmptyChart('chart-ga-fitness', '暂无 GA 结果'); return; }
  const series = [
    { name: 'Fitness', type: 'line', data: gaData.bestFit.map(v => { const n = numOrNull(v); return n == null ? null : +n.toFixed(4); }), connectNulls: false, lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'none', smooth: 0.1 },
  ];
  if (gaData.avgFit.length) {
    series.push({ name: '平均', type: 'line', data: gaData.avgFit.map(v => { const n = numOrNull(v); return n == null ? null : +n.toFixed(4); }), connectNulls: false, lineStyle: { color: '#8b949e', width: 1 }, symbol: 'none', smooth: 0.1 });
  }
  const xLabel = gaData.gens.length && typeof gaData.gens[0] === 'number' ? gaData.gens.map(g => `G${g}`) : gaData.gens;
  updateChart('chart-ga-fitness', {
    title: { text: 'GA Fitness', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis' },
    legend: { data: series.map(s => s.name), textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: xLabel, axisLabel: { color: '#8b949e', fontSize: 10 } },
    yAxis: { type: 'value', name: 'Fitness', axisLabel: { color: '#8b949e' } },
    series,
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
}

function drawGaOos() {
  if (!gaData.windows.length) { showEmptyChart('chart-ga-oos', '暂无 GA 结果'); return; }
  updateChart('chart-ga-oos', {
    title: { text: 'Walk-Forward OOS IC', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['窗口IC', '累计IC'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: gaData.windows, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: 'IC', axisLabel: { color: '#8b949e' } },
    series: [
      { name: '窗口IC', type: 'bar', data: gaData.oosIc.map(v => { const n = numOrNull(v); return n == null ? null : +n.toFixed(4); }), itemStyle: { color: (p) => (p.value == null ? '#30363d' : (p.value >= 0 ? '#3fb950' : '#f85149')) }, barMaxWidth: 20 },
      { name: '累计IC', type: 'line', data: gaData.cumIc.map(v => { const n = numOrNull(v); return n == null ? null : +n.toFixed(4); }), connectNulls: false, lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'none', smooth: 0.1 },
    ],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
}

function drawGpOosLive() {
  if (!gaData.windows.length) return;
  // Fitness图：每窗口 Best OOS IC，tooltip 显示 top3 表达式
  const bestIc = gaData.top3PerWindow.map(t => t[0] ? +(t[0].oos_ic || 0).toFixed(4) : 0);
  updateChart('chart-ga-fitness', {
    title: { text: '每窗口 Best OOS IC', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: {
      trigger: 'axis',
      formatter: ps => {
        const wi = ps[0]?.dataIndex;
        const top3 = gaData.top3PerWindow[wi] || [];
        const lines = top3.map((e, i) => `<span style="color:${['#58a6ff','#3fb950','#f0883e'][i]}">#${i+1}</span> IC=${(e.oos_ic||0).toFixed(4)}  ${e.expression}`);
        return lines.join('<br/>') || ps.map(p => p.value).join('');
      },
    },
    xAxis: { type: 'category', data: gaData.windows, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: 'OOS IC', axisLabel: { color: '#8b949e' } },
    series: [{
      name: 'Best OOS IC', type: 'bar',
      data: bestIc,
      itemStyle: { color: p => p.value >= 0 ? '#3fb950' : '#f85149' },
      barMaxWidth: 30,
    }],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
  // OOS IC图：累计IC
  const cumIc = [];
  gaData.oosIc.reduce((s, v) => { s += v || 0; cumIc.push(+s.toFixed(4)); return s; }, 0);
  updateChart('chart-ga-oos', {
    title: { text: 'Cumulative OOS IC', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: gaData.windows, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: 'Cum IC', axisLabel: { color: '#8b949e' } },
    series: [{ name: '累计IC', type: 'line', data: cumIc, lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'none', smooth: 0.1, areaStyle: { color: 'rgba(88,166,255,0.1)' } }],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
  // 权重图：表达式复杂度 vs OOS IC 散点图
  drawGpComplexityScatter();
}

function drawGpComplexityScatter() {
  const exprs = gaData.allExpressions || [];
  if (!exprs.length) return;
  const posPts = [], negPts = [];
  exprs.forEach(e => {
    const pt = { value: [e.complexity || 0, +(e.oos_ic || 0).toFixed(4)], expr: e.expression };
    (e.oos_ic >= 0 ? posPts : negPts).push(pt);
  });
  updateChart('chart-ga-weights', {
    title: { text: '复杂度 vs OOS IC', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: {
      trigger: 'item',
      formatter: p => {
        const expr = p.data?.expr || '';
        if (!expr) return '';
        return `<div style="max-width:400px;word-break:break-all">${highlightExpr(expr)}</div>IC: ${p.value[1]}  复杂度: ${p.value[0]}`;
      },
    },
    legend: { data: ['IC>0', 'IC<0'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'value', name: '复杂度', axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: 'OOS IC', axisLabel: { color: '#8b949e' } },
    series: [
      { name: 'IC>0', type: 'scatter', data: posPts, symbolSize: 8, itemStyle: { color: '#3fb950' } },
      { name: 'IC<0', type: 'scatter', data: negPts, symbolSize: 8, itemStyle: { color: '#f85149' } },
    ],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
}

function drawGaWeights(weights) {
  const entries = Object.entries(weights || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) { showEmptyChart('chart-ga-weights', '暂无 GA 结果'); return; }
  updateChart('chart-ga-weights', {
    title: { text: '因子权重', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.name}: ${p.value}%`).join('<br/>') },
    xAxis: { type: 'value', axisLabel: { color: '#8b949e', formatter: '{value}%' } },
    yAxis: { type: 'category', data: entries.map(e => e[0].length > 22 ? e[0].slice(0, 20) + '..' : e[0]).reverse(), axisLabel: { color: '#8b949e', fontSize: 10 } },
    series: [{ type: 'bar', data: entries.map(e => +(e[1] * 100).toFixed(1)).reverse(), itemStyle: { color: '#58a6ff' }, barMaxWidth: 16, label: { show: true, position: 'right', formatter: '{c}%', color: '#8b949e', fontSize: 10 } }],
    grid: { left: 180, right: 60, top: 30, bottom: 20 },
  });
}

function formatGaResult(msg) {
  const el = document.getElementById('ga-result-output');
  if (!el) return;
  const isGp = msg.mode === 'gp';
  const r = msg.result || {};
  const lines = [];

  if (isGp) {
    lines.push('=== GP 因子表达式进化结果 ===');
    lines.push(`Avg OOS IC:  ${r.avg_oos_ic != null ? r.avg_oos_ic.toFixed(6) : '-'}`);
    lines.push(`OOS >0:      ${r.pct_positive_oos != null ? r.pct_positive_oos.toFixed(1) + '%' : '-'}`);
    lines.push(`窗口数:      ${r.n_windows || '-'}`);
    lines.push(`总表达式数:  ${r.total_expressions_evolved || '-'}`);
    lines.push('');

    lines.push('--- Top 表达式 (按 OOS IC 排序) ---');
    (r.top_expressions || []).slice(0, 15).forEach((e, i) => {
      lines.push(`  ${(i + 1).toString().padStart(2)}. ${e.expression}`);
      lines.push(`      OOS_IC=${e.avg_oos_ic.toFixed(4)}  train=${e.avg_train_fitness.toFixed(4)}  count=${e.count}  complexity=${e.complexity}`);
    });
    lines.push('');
  } else {
    lines.push('=== GA 因子权重优化结果 ===');
    lines.push(`OOS IC:     ${msg.oos_ic != null ? msg.oos_ic.toFixed(6) : '-'}`);
    lines.push(`OOS ICIR:   ${msg.oos_icir != null ? msg.oos_icir.toFixed(4) : '-'}`);
    lines.push(`OOS >0:     ${msg.oos_positive_pct != null ? (msg.oos_positive_pct * 100).toFixed(1) + '%' : '-'}`);
    lines.push(`窗口数:     ${msg.n_windows || '-'}`);
    lines.push('');

    lines.push('--- 选中因子 ---');
    (msg.selected_factors || []).forEach(([name, w]) => {
      lines.push(`  ${name.padEnd(40)} ${(w * 100).toFixed(1)}%`);
    });
    lines.push('');

    const avgW = msg.avg_weights || {};
    const wKeys = Object.keys(avgW);
    if (wKeys.length > 0) {
      lines.push('--- 平均权重 ---');
      wKeys.forEach(k => {
        lines.push(`  ${k.padEnd(40)} ${(avgW[k] * 100).toFixed(1)}%`);
      });
      lines.push('');
    }
  }

  // Fitness 进化
  if (gaData.bestFit.length > 0) {
    const best = gaData.bestFit;
    lines.push('--- Fitness 进化 ---');
    lines.push(`  总步数: ${best.length}`);
    lines.push(`  初始: ${best[0]?.toFixed(4) || '-'}`);
    lines.push(`  最终: ${best[best.length - 1]?.toFixed(4) || '-'}`);
    lines.push(`  最优: ${Math.max(...best).toFixed(4)}`);
    lines.push('');
  }

  // Walk-Forward OOS IC
  if (gaData.oosIc.length > 0) {
    lines.push('--- Walk-Forward OOS IC ---');
    gaData.oosIc.forEach((ic, i) => {
      const w = gaData.windowDetails?.[i];
      const period = w ? `${w.test_start || ''}~${w.test_end || ''}` : `W${i + 1}`;
      lines.push(`  ${period.padEnd(25)} IC=${ic.toFixed(4)}`);
    });
    lines.push('');
  }

  // 窗口明细
  const details = gaData.windowDetails || msg.window_details || [];
  if (details.length > 0) {
    lines.push('--- 窗口明细 ---');
    details.forEach((w, i) => {
      const ic = w.oos_ic || w.best_oos_ic || 0;
      const fit = w.fitness || w.train_fitness || 0;
      lines.push(`  W${(i + 1).toString().padStart(2)}  ${(w.test_start || '').padEnd(10)}~${(w.test_end || '').padEnd(10)}  OOS_IC=${ic.toFixed(4)}  fitness=${fit.toFixed(4)}`);
    });
    lines.push('');
  }

  lines.push(`运行时间: ${new Date().toLocaleString()}`);
  el.textContent = lines.join('\n');
  window._lastGaResultText = lines.join('\n');
}

function copyGaResult() {
  const text = window._lastGaResultText || document.getElementById('ga-result-output')?.textContent || '';
  if (!text || text === '等待运行...') return;
  navigator.clipboard.writeText(text).then(() => {
    const btn = document.querySelector('#sec-ga .btn:not(.btn-run)');
    if (btn) { const t = btn.textContent; btn.textContent = '已复制'; setTimeout(() => btn.textContent = t, 1500); }
  });
}

function drawGaKpi(r) {
  const el = document.getElementById('gaKpi');
  if (!el || !r) return;
  const items = [
    { label: 'OOS IC', value: fmt(r.oos_ic_mean), cls: cls(r.oos_ic_mean) },
    { label: 'OOS ICIR', value: fmt(r.oos_icir, 2), cls: cls(r.oos_icir) },
    { label: 'OOS >0', value: pct(r.oos_positive_pct), cls: cls(r.oos_positive_pct - 0.5) },
    { label: '选中因子', value: (r.selected_factors || []).length },
    { label: '窗口数', value: r.n_windows || '-' },
  ];
  el.innerHTML = items.map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawGaFactorTable(factors, icMap) {
  const tbody = document.querySelector('#gaFactorTable tbody');
  if (!tbody) return;
  // 按来源分组排序
  const sorted = [...(factors || [])].sort(([aName], [bName]) => {
    const sa = icMap?.[aName]?.source || 'zzz';
    const sb = icMap?.[bName]?.source || 'zzz';
    return sa.localeCompare(sb) || aName.localeCompare(bName);
  });
  let lastSrc = '';
  let rows = '';
  for (const [name, w] of sorted) {
    const ic = icMap?.[name];
    const icStr = ic != null ? fmt(ic.spearman_ic) : '-';
    const src = ic?.source || '-';
    // 分组标题行
    if (src !== lastSrc) {
      rows += `<tr><td colspan="4" style="background:var(--border);color:var(--accent);font-weight:600;font-size:12px;padding:4px 8px">${src}</td></tr>`;
      lastSrc = src;
    }
    rows += `<tr><td>${name}</td><td class="pos">${(w * 100).toFixed(1)}%</td><td>${icStr}</td><td>${src}</td></tr>`;
  }
  tbody.innerHTML = rows;
  const cnt = document.getElementById('gaFactorCount');
  if (cnt) cnt.textContent = `(${(factors || []).length} 个)`;
}

function drawGaWindowTable(details) {
  const tbody = document.querySelector('#gaWindowTable tbody');
  if (!tbody) return;
  tbody.innerHTML = (details || []).map((w, i) =>
    `<tr><td>${i + 1}</td><td>${w.train_start || ''}~${w.train_end || ''}</td><td>${w.test_start || ''}~${w.test_end || ''}</td>` +
    `<td class="${(w.oos_ic || w.best_oos_ic || 0) >= 0 ? 'pos' : 'neg'}">${fmt(w.oos_ic || w.best_oos_ic || 0)}</td><td>${fmt(w.fitness || w.train_fitness || 0, 3)}</td></tr>`
  ).join('');
}

function drawGpFactorTable(expressions) {
  const thead = document.querySelector('#gaFactorTable thead tr');
  const tbody = document.querySelector('#gaFactorTable tbody');
  if (!thead || !tbody) return;
  thead.innerHTML = '<th>表达式</th><th>OOS IC</th><th>Train Fitness</th><th>复杂度</th>';
  tbody.innerHTML = (expressions || []).map(e => {
    const ic = numOrNull(e.avg_oos_ic);
    return `<tr><td style="font-size:12px;max-width:400px;overflow:hidden;text-overflow:ellipsis" title="${e.expression}">${renderExpr(e.expression)}</td>` +
      `<td class="${ic >= 0 ? 'pos' : 'neg'}">${fmt(ic)}</td><td>${fmt(e.avg_train_fitness, 3)}</td><td>${e.complexity || '-'}</td></tr>`;
  }).join('');
  const cnt = document.getElementById('gaFactorCount');
  if (cnt) cnt.textContent = `(${(expressions || []).length} 个)`;
}

// GP 因子注册（含IC计算+缓存）
async function gpRegister(idx) {
  const exprs = gaData.allExpressions || (window._lastGaResult?.result?.top_expressions) || [];
  const expr = exprs[idx];
  if (!expr) return;
  const defaultName = `gp_evolved_${idx + 1}`;
  const name = prompt(`因子名称:`, defaultName);
  if (!name) return;
  const direction = confirm('因子方向：\n确定 = 正向(越大越好)\n取消 = 反向(越小越好)') ? 1 : -1;

  // 找到按钮并显示loading
  const rows = document.querySelectorAll('.gp-compact-tbl tbody tr');
  const row = rows[idx];
  const regBtn = row?.querySelector('.btn-gp-reg');
  const statusEl = document.getElementById(`gp-ic-st-${idx}`);
  if (regBtn) { regBtn.disabled = true; regBtn.textContent = '注册中...'; }

  try {
    const oos = numOrNull(expr.avg_oos_ic);
    const res = await apiRequest(API + '/api/gp_register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expression: expr.expression, name, direction, oos_ic: oos }),
    });
    if (res.blocked || isBlockedPayload(res.data)) {
      const msg = formatBlockedMessage(res.data, 'gp_register');
      alert(msg);
      if (statusEl) statusEl.textContent = 'Gate 阻止';
      if (regBtn && regBtn.dataset.gateLocked !== '1') { regBtn.disabled = false; regBtn.textContent = '注册为因子'; }
      applyCapabilityLocks();
      return;
    }
    const d = res.data || {};
    if (d.ok) {
      const icStr = d.ic_mean !== undefined && numOrNull(d.ic_mean) != null ? ` IC=${Number(d.ic_mean).toFixed(4)} (${d.n_months}月)` : '';
      if (statusEl) statusEl.innerHTML = `<span style="color:var(--green)">&#x2713; 已注册</span>`;
      alert(`因子 "${name}" 已注册并缓存！${icStr}\n${d.n_funds}基金 × ${d.n_dates}月截面`);
    } else {
      alert('注册失败: ' + (d.error || d.reason || ('HTTP ' + res.status)));
      if (regBtn && regBtn.dataset.gateLocked !== '1') { regBtn.disabled = false; regBtn.textContent = '注册为因子'; }
    }
  } catch (e) {
    alert('注册失败: ' + e);
    if (regBtn && regBtn.dataset.gateLocked !== '1') { regBtn.disabled = false; regBtn.textContent = '注册为因子'; }
  }
}

async function loadGaResult() {
  try {
    // 优先用流式收到的结果（避免旧磁盘文件覆盖）
    const isGpMode = (document.getElementById('ga-arg-mode')?.value || 'weight') === 'gp';
    const ga = window._lastGaResult || await fetchJson(API + '/api/ga_result' + (isGpMode ? '?mode=gp' : ''));
    const cred = document.getElementById('gaCred');
    if (cred && ga) renderCredibilityBanner(cred, ga.result || ga, { allowRaw: true });
    const [ic] = await Promise.all([
      fetchJson(API + '/api/ic?source=all'),
    ]);
    if (!ga || !ga.result) {
      showEmptyChart('chart-ga-fitness', '暂无 GA 结果');
      showEmptyChart('chart-ga-weights', '暂无 GA 结果');
      showEmptyChart('chart-ga-oos', '暂无 GA 结果');
      return;
    }
    const r = ga.result;
    const icMap = ic?.results || {};
    const isGp = ga.mode === 'gp';

    if (isGp) {
      const topN = parseInt(document.getElementById('gp-top-count')?.value) || 10;
      const topExpr = (r.top_expressions || []).slice(0, topN);
      gaData.allExpressions = r.top_expressions || [];
      gaData.factorNames = r.factor_names || [];
      drawGaKpi({ oos_ic_mean: r.avg_oos_ic, oos_positive_pct: r.pct_positive_oos / 100, selected_factors: topExpr.map(e => ({ name: e.expression, weight: e.avg_oos_ic })), n_windows: r.n_windows });
      drawGpFactorTable(topExpr);
      drawGpExprPanel(topExpr);
      formatGaResult(ga);
    } else {
      drawGaKpi(r);
      drawGaFactorTable(r.selected_factors, icMap);
      formatGaResult({ oos_ic: r.oos_ic_mean, oos_icir: r.oos_icir, oos_positive_pct: r.oos_positive_pct, selected_factors: r.selected_factors, n_windows: r.n_windows });
    }

    drawGaWindowTable(ga.window_details);

    // 从 window_details 重建图表数据
    gaData.windows = []; gaData.oosIc = []; gaData.cumIc = []; gaData.bestFit = []; gaData.gens = []; gaData.windowDetails = [];
    gaData.top3PerWindow = [];
    const cum = [];
    (ga.window_details || []).forEach((w, i) => {
      gaData.windows.push(`W${i + 1}`);
      gaData.oosIc.push(w.oos_ic);
      cum.push(w.oos_ic);
      gaData.cumIc.push(cum.reduce((a, b) => a + b, 0) / cum.length);
      gaData.bestFit.push(numOrNull(w.fitness));
      gaData.gens.push(i + 1);
      gaData.windowDetails.push({ test_start: w.test_start, test_end: w.test_end, oos_ic: w.oos_ic, fitness: w.fitness });
      if (w.top3_expressions) gaData.top3PerWindow.push(w.top3_expressions);
    });

    if (isGp) {
      drawGpOosLive();
    } else {
      drawGaFitness();
      drawGaOos();
      drawGaWeights(r.avg_weights || {});
    }
  } catch (e) {
    console.error('loadGaResult:', e);
  }
}

// GA因子分组选择面板
let _gaFactors = [];  // [{name, source, ic_status, mean_ic, ...}]
let _gaFactorSelected = new Set();  // 选中的因子名，空=全部

function loadGaFactors() {
  fetchJson(API + '/api/ic/factors').then(d => {
    if (!d?.factors) return;
    _gaFactors = Object.values(d.factors);
    _gaFactors.sort((a, b) => {
      const sa = a.source || '', sb = b.source || '';
      if (sa !== sb) return sa.localeCompare(sb);
      return (a.name || '').localeCompare(b.name || '');
    });
    renderGaFactorGroups(_gaFactors);
    updateGaFactorBtn();
  }).catch(() => {});
}

function renderGaFactorGroups(factors) {
  const groups = {};
  for (const f of factors) {
    const src = f.source || 'other';
    if (!groups[src]) groups[src] = [];
    groups[src].push(f);
  }
  const container = document.getElementById('ga-factor-groups');
  if (!container) return;
  let html = '';
  for (const [src, list] of Object.entries(groups)) {
    const passed = list.filter(f => f.ic_status === 'pass').length;
    html += `<div class="ga-fg-src" data-source="${src}">`;
    html += `<div style="display:flex;align-items:center;gap:6px;padding:3px 0;cursor:pointer;user-select:none" onclick="toggleGaSrcGroup(this)">`;
    html += `<span style="font-size:10px;color:var(--text2);transition:transform 0.15s" class="ga-fg-arrow">&#9654;</span>`;
    html += `<strong style="font-size:12px;color:var(--text)">${src}</strong>`;
    html += `<span style="font-size:11px;color:var(--text2)">(${list.length}, IC pass: ${passed})</span>`;
    html += `</div>`;
    html += `<div class="ga-fg-items" style="display:none;padding-left:16px">`;
    for (const f of list) {
      const icIcon = f.ic_status === 'pass' ? '<span style="color:var(--green)" title="IC通过">&#10003;</span>' :
                     f.ic_status === 'fail' ? '<span style="color:var(--red)" title="IC未通过">&#10007;</span>' :
                     '<span style="color:var(--text2)" title="未检验">-</span>';
      const icStr = f.mean_ic != null ? fmt(f.mean_ic) : '-';
      const checked = _gaFactorSelected.size === 0 || _gaFactorSelected.has(f.name) ? 'checked' : '';
      html += `<label class="ga-fg-item" data-name="${f.name}" data-source="${src}" style="display:flex;align-items:center;gap:4px;padding:1px 0;font-size:11px;cursor:pointer">`;
      html += `<input type="checkbox" ${checked} onchange="gaFactorToggle('${f.name}', this.checked)" style="margin:0">`;
      html += `<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${f.name}">${f.name}</span>`;
      html += `<span style="color:var(--text2)">${icIcon} ${icStr}</span>`;
      html += `</label>`;
    }
    html += `</div></div>`;
  }
  container.innerHTML = html;
}

function toggleGaSrcGroup(headerEl) {
  const items = headerEl.nextElementSibling;
  const arrow = headerEl.querySelector('.ga-fg-arrow');
  if (items.style.display === 'none') {
    items.style.display = 'block';
    if (arrow) arrow.style.transform = 'rotate(90deg)';
  } else {
    items.style.display = 'none';
    if (arrow) arrow.style.transform = '';
  }
}

function toggleGaFactorPanel() {
  const panel = document.getElementById('ga-factor-panel');
  if (!panel) return;
  const vis = panel.style.display === 'none';
  panel.style.display = vis ? 'block' : 'none';
  if (vis) document.getElementById('ga-factor-search')?.focus();
}

// 点击面板外部关闭
document.addEventListener('click', e => {
  const sel = document.getElementById('ga-factor-selector');
  if (sel && !sel.contains(e.target)) {
    const panel = document.getElementById('ga-factor-panel');
    if (panel) panel.style.display = 'none';
  }
});

function gaFactorToggle(name, checked) {
  // ponytail: DOM checkboxes are source of truth; _gaFactorSelected only for bulk ops
  _gaFactorSelected.clear();
  updateGaFactorBtn();
}

function updateGaFactorBtn() {
  const btn = document.getElementById('ga-factor-btn');
  const cntEl = document.getElementById('ga-factor-count');
  if (!btn) return;
  // 统计实际勾选数
  const total = _gaFactors.length;
  const checked = document.querySelectorAll('.ga-fg-item input:checked').length;
  if (checked >= total || checked === 0) {
    btn.innerHTML = `全部因子 <span id="ga-factor-count" style="color:var(--text2)">(${total})</span>`;
    _gaFactorSelected.clear();
  } else {
    btn.innerHTML = `已选 ${checked}/${total} <span id="ga-factor-count" style="color:var(--text2)"></span>`;
  }
}

function gaFactorSelectAll() {
  document.querySelectorAll('.ga-fg-item input').forEach(cb => cb.checked = true);
  _gaFactorSelected.clear();
  updateGaFactorBtn();
}

function gaFactorSelectNone() {
  document.querySelectorAll('.ga-fg-item input').forEach(cb => cb.checked = false);
  _gaFactorSelected.clear();
  updateGaFactorBtn();
}

function gaFactorSelectPassed() {
  let hasPass = false;
  document.querySelectorAll('.ga-fg-item').forEach(el => {
    const f = _gaFactors.find(x => x.name === el.dataset.name);
    const isPass = f?.ic_status === 'pass';
    el.querySelector('input').checked = isPass;
    if (isPass) hasPass = true;
  });
  if (!hasPass) gaFactorSelectAll();  // 没有pass因子，回退全部
  _gaFactorSelected.clear();
  updateGaFactorBtn();
}

function gaFactorSearch(q) {
  q = (q || '').toLowerCase();
  document.querySelectorAll('.ga-fg-item').forEach(el => {
    const name = (el.dataset.name || '').toLowerCase();
    el.style.display = !q || name.includes(q) ? '' : 'none';
  });
  // 展开有匹配项的分组
  if (q) {
    document.querySelectorAll('.ga-fg-src').forEach(g => {
      const hasVisible = g.querySelector('.ga-fg-item:not([style*="display: none"])');
      if (hasVisible) {
        const items = g.querySelector('.ga-fg-items');
        const arrow = g.querySelector('.ga-fg-arrow');
        if (items) items.style.display = 'block';
        if (arrow) arrow.style.transform = 'rotate(90deg)';
      }
    });
  }
}

function getSelectedGaFactors() {
  // 返回选中的因子名数组，空=全部（不限制）
  const total = _gaFactors.length;
  const checked = document.querySelectorAll('.ga-fg-item input:checked').length;
  if (checked >= total || checked === 0) return [];
  const names = [];
  document.querySelectorAll('.ga-fg-item input:checked').forEach(cb => {
    const n = cb.closest('.ga-fg-item')?.dataset.name;
    if (n) names.push(n);
  });
  return names;
}

function gaRun() {
  const _scope = (document.getElementById('ga-arg-mode')?.value === 'gp') ? 'gp_evolve' : 'factor_mine';
  if (_gateCapabilitiesFailed || (scopeDecision(_scope) && scopeDecision(_scope).allowed !== true)) {
    appendLog('factor_mine', formatBlockedMessage(scopeDecision(_scope) || { reason: 'capability_unavailable' }, _scope));
    setStatus('factor_mine', 'blocked');
    applyCapabilityLocks();
    return;
  }
  const logEl = document.getElementById('log-factor_mine');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('factor_mine', 0);
  setStatus('factor_mine', 'running');
  const gaBtn = document.getElementById('gaRunBtn');
  if (gaBtn) gaBtn.disabled = true;
  gaData.gens = []; gaData.bestFit = []; gaData.avgFit = [];
  gaData.windows = []; gaData.oosIc = []; gaData.cumIc = [];
  gaData.weightHistory = []; gaData.windowDetails = [];
  gaData.top3PerWindow = []; gaData.allExpressions = []; gaData.factorNames = [];
  window._lastGaResult = null;

  const args = [];
  const topn = document.getElementById('ga-arg-topn')?.value;
  const gen = document.getElementById('ga-arg-gen')?.value;
  const funds = document.getElementById('ga-arg-funds')?.value;
  const mode = document.getElementById('ga-arg-mode')?.value || 'weight';
  const selectedFactors = getSelectedGaFactors();
  if (funds && parseInt(funds) < 30) { appendLog('factor_mine', '错误: 基金数最少30（IC计算需要）'); if (gaBtn) restoreScopedButton('gaRunBtn'); setStatus('factor_mine', 'idle'); return; }
  if (topn) args.push('--top-n', topn);
  if (gen) args.push('--gen', gen);
  if (funds) args.push('--max-funds', funds);
  if (mode !== 'gp' && selectedFactors.length > 0) {
    args.push('--factors', selectedFactors.join(','));
    appendLog('factor_mine', `已选 ${selectedFactors.length} 个因子`);
  }

  const taskName = mode === 'gp' ? 'gp_evolve' : 'factor_mine';
  window._pendingTaskName = taskName;
  window._uiTaskName = 'factor_mine';  // GP模式复用factor_mine的UI元素
  const payload = JSON.stringify({ action: 'start', task: taskName, args });
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(payload);
  } else {
    initWs();
    ws._pendingMsg = payload;
  }
}

function handleWsMsg(msg) {
  if (!msg) return;
  // blocked must be handled before empty task_id early-return
  if (msg.type === 'blocked' || msg.status === 'blocked') {
    const scope = msg.scope || msg.task_name || window._pendingTaskName || window._uiTaskName || '';
    const uiName = taskUiName(scope) || scope || 'task';
    const line = formatBlockedMessage(msg, scope);
    setStatus(uiName, 'blocked');
    if (uiName === 'factor_mine' || scope === 'gp_evolve' || scope === 'factor_mine') {
      setStatus('factor_mine', 'blocked');
    }
    if (scope === 'walkforward' || uiName === 'walkforward' || uiName === 'wf') {
      setStatus('walkforward', 'blocked');
      updateProgress('wf', 0);
    }
    if (uiName === 'factor_mine' || scope === 'gp_evolve' || scope === 'factor_mine') {
      updateProgress('factor_mine', 0);
    }
    appendLog(uiName, line);
    // clear pending/mapping state — no permanent running
    window._pendingTaskName = null;
    window._uiTaskName = null;
    if (ws) {
      ws._pendingMsg = null;
      ws._pendingMsgs = [];
    }
    // restore page buttons subject to capability lock
    restoreScopedButton('gaRunBtn');
    restoreScopedButton('wfRunBtn');
    restoreScopedButton('btRunBtn');
    restoreScopedButton('ubtRunBtn');
    restoreScopedButton('dualRunBtn');
    restoreScopedButton('btnCompareRun');
    restoreScopedButton('dailyRunBtn');
    applyCapabilityLocks();
    return;
  }
  const tid = msg.task_id;
  if (!tid) return;
  const taskName = msg.task_name || window._taskNameMap?.[tid] || '';
  console.log('[ws]', msg.type, taskName, msg);

  if (msg.type === 'started' || msg.type === 'subscribed') {
    window._taskNameMap = window._taskNameMap || {};
    window._taskNameMap[tid] = msg.task_name || window._pendingTaskName || '';
    if (window._pendingTaskName === 'walkforward') {
      wfEquity.periods = []; wfEquity.schemes = {}; wfEquity.benchmark = [];
    }
    if (window._pendingTaskName === 'factor_mine' || window._pendingTaskName === 'gp_evolve') {
      gaData.gens = []; gaData.bestFit = []; gaData.avgFit = [];
      gaData.windows = []; gaData.oosIc = []; gaData.cumIc = [];
      gaData.weightHistory = []; gaData.windowDetails = [];
      gaData.top3PerWindow = []; gaData.allExpressions = []; gaData.factorNames = [];
      window._lastGaResult = null;
    }
  }

  if (msg.type === 'wf_period') {
    wfEquity.periods.push(msg.period || 0);
    wfEquity.benchmark.push(msg.benchmark || 0);
    for (const [s, v] of Object.entries(msg.cumulative || {})) {
      if (!wfEquity.schemes[s]) wfEquity.schemes[s] = [];
      wfEquity.schemes[s].push(v || 0);
    }
    drawWfEquityLive();
    // 同步更新独立页面权益曲线
    drawWfEquity2(wfEquity.schemes, wfEquity.benchmark);
    const pct2 = msg.total_periods ? Math.round(msg.period / msg.total_periods * 100) : 0;
    updateProgress('wf', pct2);
    const benchStr = msg.benchmark != null ? (msg.benchmark * 100).toFixed(2) + '%' : '-';
    appendLog('wf', `P${msg.period}/${msg.total_periods || '?'}: ${msg.test || ''} 基准 ${benchStr}`);
    return;
  }

  if (msg.type === 'ga_ic') {
    const pct = msg.total_months ? Math.round(msg.month / msg.total_months * 25) : 0;
    updateProgress('factor_mine', pct);
    const names = (msg.factor_names || []).slice(0, 6).join(', ') + (msg.factor_names?.length > 6 ? '...' : '');
    appendLog('factor_mine', `IC计算: ${msg.month}/${msg.total_months} 月 (${msg.factors}因子: ${names})`);
    return;
  }

  if (msg.type === 'ga_gen') {
    gaData.gens.push(msg.gen);
    gaData.bestFit.push(numOrNull(msg.best_fitness));
    gaData.avgFit.push(numOrNull(msg.avg_fitness));
    if (msg.top_weights) gaData.weightHistory.push({ gen: msg.gen, ...msg.top_weights });
    drawGaFitness();
    return;
  }

  if (msg.type === 'ga_window') {
    gaData.windows.push(`W${msg.window}`);
    gaData.oosIc.push(numOrNull(msg.oos_ic));
    gaData.bestFit.push(numOrNull(msg.fitness));
    gaData.gens.push(msg.window);
    gaData.windowDetails = gaData.windowDetails || [];
    const wDetail = { test_start: msg.test_start, test_end: msg.test_end, oos_ic: msg.oos_ic, fitness: msg.fitness };
    if (msg.best_expression) wDetail.best_expression = msg.best_expression;
    gaData.windowDetails.push(wDetail);
    if (msg.top3_expressions) gaData.top3PerWindow.push(msg.top3_expressions);
    if (msg.top_weights) {
      gaData.weightHistory.push({ gen: `W${msg.window}`, ...msg.top_weights });
      gaData.cumIc.push(numOrNull(msg.cumulative_ic));
    }

    const isGpMode = !!msg.best_expression;
    if (isGpMode) {
      // GP模式：Fitness图显示OOS IC per window
      drawGpOosLive();
    } else {
      drawGaFitness();
      drawGaOos();
      if (msg.top_weights) drawGaWeights(msg.top_weights);
    }
    const activeTask = window._uiTaskName || window._pendingTaskName || 'factor_mine';
    const pct = msg.total_windows ? Math.round(25 + msg.window / msg.total_windows * 75) : 25;
    updateProgress(activeTask, pct);
    if (msg.best_expression) {
      appendLog(activeTask, `W${msg.window}: OOS_IC=${numOrNull(msg.oos_ic) == null ? 'N/A' : numOrNull(msg.oos_ic).toFixed(4)}  ${msg.best_expression || ''}`);
    }
    return;
  }

  if (msg.type === 'ga_result') {
    window._lastGaResult = msg;
    const isGp = msg.mode === 'gp';
    // 持久化到磁盘（防进程被kill丢失结果）
    {
      const saveDec = scopeDecision('ga_save');
      if (saveDec && saveDec.allowed === false) {
        appendLog(window._uiTaskName || window._pendingTaskName || 'factor_mine', formatBlockedMessage({ ...saveDec, scope: 'ga_save' }, 'ga_save'));
      } else {
        fetch(API + '/api/ga_save', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ mode: msg.mode || '', params: msg.params || {}, result: msg.result || {} }) }).catch(() => {});
      }
    }
    const result = msg.result || {};
    if (isGp) {
      // GP模式：top_expressions 替代 selected_factors
      const topN = parseInt(document.getElementById('gp-top-count')?.value) || 10;
      const topExpr = (result.top_expressions || []).slice(0, topN);
      gaData.allExpressions = result.top_expressions || [];
      gaData.factorNames = result.factor_names || [];
      drawGaWeights({});
      drawGaKpi({ oos_ic_mean: result.avg_oos_ic, oos_positive_pct: result.pct_positive_oos / 100, selected_factors: topExpr.map(e => ({ name: e.expression, weight: e.avg_oos_ic })), n_windows: result.n_windows });
      drawGpFactorTable(topExpr);
      drawGpExprPanel(topExpr);
      drawGpComplexityScatter();
      msg.window_details = result.window_details || gaData.windowDetails || [];
      drawGaWindowTable(msg.window_details);
    } else {
      drawGaWeights(msg.avg_weights || {});
      drawGaKpi({ oos_ic_mean: msg.oos_ic, oos_icir: msg.oos_icir, oos_positive_pct: msg.oos_positive_pct, selected_factors: msg.selected_factors, n_windows: msg.n_windows });
      drawGaFactorTable(msg.selected_factors);
      msg.window_details = gaData.windowDetails || [];
      drawGaWindowTable(msg.window_details);
    }
    formatGaResult(msg);
    const activeTask = window._uiTaskName || window._pendingTaskName || 'factor_mine';
    if (isGp) {
      appendLog(activeTask, `\nAvg OOS IC: ${(result.avg_oos_ic || 0).toFixed(4)}  >0: ${(result.pct_positive_oos || 0).toFixed(1)}%  表达式数: ${result.total_expressions_evolved || 0}`);
    } else {
      const oosIcStr = msg.oos_ic != null ? msg.oos_ic.toFixed(4) : '-';
      const oosIcirStr = msg.oos_icir != null ? msg.oos_icir.toFixed(2) : '-';
      const oosPosStr = msg.oos_positive_pct != null ? (msg.oos_positive_pct * 100).toFixed(0) + '%' : '-';
      appendLog(activeTask, `\nOOS IC: ${oosIcStr}  ICIR: ${oosIcirStr}  >0: ${oosPosStr}`);
    }
    return;
  }

  if (msg.type === 'log') {
    const uiLogName = taskUiName(taskName || tid);
    appendLog(uiLogName, msg.line);
    if (msg.progress != null) updateProgress(uiLogName, msg.progress);
  }

  if (msg.type === 'done') {
    const uiName = taskUiName(taskName);
    setStatus(uiName || tid, 'done');
    if (taskName === 'walkforward') {
      loadWalkforwardResult();
      const wfBtn = document.getElementById('wfRunBtn');
      if (wfBtn) restoreScopedButton('wfRunBtn');
    } else if (taskName === 'factor_mine' || taskName === 'gp_evolve') {
      loadGaResult();
      const gaBtn = document.getElementById('gaRunBtn');
      if (gaBtn) gaBtn.disabled = false;
    } else if (taskName === 'ic_full') {
      loadOverview();
      loadIcResult();
      loadIcTestFactors();
      const icBtn = document.getElementById('icRunBtn');
      if (icBtn) icBtn.disabled = false;
    } else if (taskName === 'ic_rolling') {
      loadRollingResult();
      const rollBtn = document.getElementById('rollingRunBtn');
      if (rollBtn) rollBtn.disabled = false;
    } else if (taskName === 'daily_signal') {
      loadDailyResult();
      const dailyBtn = document.getElementById('dailyRunBtn');
      if (dailyBtn) dailyBtn.disabled = false;
    } else if (taskName === 'daily_fetch' || taskName === 'daily_pipeline') {
      loadDailyFetchStatus(true);
      if (taskName === 'daily_pipeline') loadDailyResult();
      const fetchBtn = document.getElementById('dailyFetchRunBtn');
      if (fetchBtn) fetchBtn.disabled = false;
    } else if (taskName === 'register') {
      loadFactors();
    } else if (taskName === 'ic_test') {
      loadIcTestFactors();
      loadIcTestResults();
      const icBtn = document.getElementById('icTestRunBtn');
      if (icBtn) icBtn.disabled = false;
      const progressEl = document.getElementById('icTestProgress');
      if (progressEl) progressEl.textContent = '检验完成';
    } else if (taskName === 'alphalens') {
      loadIcResult();
      loadIcTestFactors();
    } else if (taskName === 'factor_eval') {
      loadFactorEvalResults();
      const evalBtn = document.getElementById('evalRunBtn');
      if (evalBtn) evalBtn.disabled = false;
      const prog = document.getElementById('evalProgress');
      if (prog) prog.textContent = '评价完成';
    }
  }

  if (msg.type === 'error') {
    const uiName = taskUiName(taskName);
    setStatus(uiName || tid, 'error');
    appendLog(uiName || tid, '[ERROR] ' + msg.msg);
    // 恢复按钮
    const btnMap = { ic_full: 'icRunBtn', ic_rolling: 'rollingRunBtn', factor_eval: 'evalRunBtn', ic_test: 'icTestRunBtn', daily_fetch: 'dailyFetchRunBtn' };
    const btnId = btnMap[uiName];
    if (btnId) { const b = document.getElementById(btnId); if (b) b.disabled = false; }
    if (uiName === 'factor_eval') {
      const prog = document.getElementById('evalProgress');
      if (prog) prog.textContent = '出错: ' + msg.msg;
    }
  }
}

function drawWfEquityLive() {
  const chartId = 'chart-walkforward';
  const el = document.getElementById(chartId);
  if (el) el.style.display = 'block';

  // 父 section 可能 hidden → ECharts 拿不到尺寸，延迟 resize
  if (el && el.offsetWidth === 0) {
    const ro = new ResizeObserver(() => {
      if (el.offsetWidth > 0) { charts[chartId]?.resize(); ro.disconnect(); }
    });
    ro.observe(el);
  }

  const xData = wfEquity.periods.map((p, i) => `P${i + 1}`);
  const series = [
    {
      name: '基准', type: 'line', data: wfEquity.benchmark.map(v => +(v * 100).toFixed(2)),
      lineStyle: { color: '#8b949e', type: 'dashed', width: 1.5 }, symbol: 'none', smooth: 0.1,
    },
    ...Object.entries(wfEquity.schemes).map(([name, vals]) => ({
      name, type: 'line',
      data: vals.map(v => +(v * 100).toFixed(2)),
      symbol: 'none', smooth: 0.1, lineStyle: { width: 2 },
    })),
  ];

  updateChart(chartId, {
    title: { text: 'Walk-Forward 累计收益（实时）', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['基准', ...Object.keys(wfEquity.schemes)], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: xData, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
    series,
    grid: { left: 60, right: 20, top: 60, bottom: 30 },
  });
}

function setStatus(taskName, status) {
  const badge = document.getElementById('st-' + taskName);
  const labels = { pending: '空闲', running: '运行中', done: '完成', error: '失败', blocked: '已阻止', idle: '空闲' };
  if (badge) {
    badge.className = 'status-badge status-' + status;
    badge.textContent = labels[status] || status;
    badge.setAttribute('data-status', status);
    badge.title = labels[status] || status;
  }
  const pageBtn = {
    factor_mine: 'gaRunBtn',
    gp_evolve: 'gaRunBtn',
    walkforward: 'wfRunBtn',
    wf: 'wfRunBtn',
    ic_full: 'icRunBtn',
    ic_rolling: 'rollingRunBtn',
    daily_signal: 'dailyRunBtn',
    daily_fetch: 'dailyFetchRunBtn',
    factor_eval: 'evalRunBtn',
    ic_test: 'icTestRunBtn',
  }[taskName];
  if (pageBtn) {
    const b = document.getElementById(pageBtn);
    if (b && b.dataset.gateLocked !== '1') b.disabled = (status === 'running');
  }
  if (badge) {
    const btn = badge.closest('.task-card')?.querySelector('.btn-run');
    if (btn && btn.dataset.gateLocked !== '1') btn.disabled = (status === 'running');
  }
}

function updateProgress(taskName, pct) {
  const fill = document.getElementById('pb-' + taskName);
  if (fill) fill.style.width = Math.min(pct, 100) + '%';
}

function appendLog(taskName, line) {
  const el = document.getElementById('log-' + taskName);
  if (!el) return;
  el.style.display = 'block';
  const span = document.createElement('span');
  span.className = 'log-line';
  span.textContent = line;
  el.appendChild(span);
  el.scrollTop = el.scrollHeight;
  // 限制行数
  while (el.children.length > 500) el.removeChild(el.firstChild);
}

async function runTask(taskName) {
  initWs();
  // 清空日志
  const logEl = document.getElementById('log-' + taskName);
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress(taskName, 0);
  setStatus(taskName, 'running');

  // 收集参数
  let args = [];
  if (taskName === 'daily_signal') {
    const fund = document.getElementById('arg-daily_signal-fund')?.value;
    if (fund) args = ['--fund', fund];
  } else if (taskName === 'factor_mine') {
    const topn = document.getElementById('arg-factor_mine-topn')?.value;
    const gen = document.getElementById('arg-factor_mine-gen')?.value;
    if (topn) args.push('--top-n', topn);
    if (gen) args.push('--gen', gen);
  }

  window._pendingTaskName = taskName;
  const payload = JSON.stringify({ action: 'start', task: taskName, args: args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

async function loadWalkforwardResult() {
  const data = await fetchJson(API + '/api/walkforward');
  if (!data) return;
  const cred = document.getElementById('wfCred');
  if (cred) renderCredibilityBanner(cred, data, { allowRaw: true });
  const results = data.results || [];
  if (!results.length) return;

  const chartId = 'chart-walkforward';
  const el = document.getElementById(chartId);
  if (el) el.style.display = 'block';

  const best = results.reduce((a, b) => (a.sharpe || 0) > (b.sharpe || 0) ? a : b);
  const cum = data.cumulative || {};
  const benchCum = data.benchmark_cumulative || [];
  const cumLengths = Object.values(cum).map(a => a.length);
  const nPeriods = benchCum.length || (cumLengths.length ? Math.max(...cumLengths) : 0);
  const xData = Array.from({ length: nPeriods }, (_, i) => `P${i + 1}`);

  const series = [
    {
      name: '基准', type: 'line',
      data: benchCum.map(v => +(v * 100).toFixed(2)),
      lineStyle: { color: '#8b949e', type: 'dashed', width: 1.5 }, symbol: 'none', smooth: 0.1,
    },
    ...Object.entries(cum).map(([name, vals]) => ({
      name, type: 'line',
      data: vals.map(v => +(v * 100).toFixed(2)),
      symbol: 'none', smooth: 0.1, lineStyle: { width: 2 },
    })),
  ];

  updateChart(chartId, {
    title: { text: `最优: ${best.scheme || '-'}  年化${((best.annual_return || 0) * 100).toFixed(1)}%  Sharpe ${(best.sharpe || 0).toFixed(2)}`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['基准', ...Object.keys(cum)], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: xData, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
    series,
    grid: { left: 60, right: 20, top: 60, bottom: 30 },
  });

  // 同步刷新独立页面
  loadWfResult();
}

// ── Walk-Forward 独立页面 ────────────────────────────────────────────────────

function drawWfKpi(results, config) {
  const el = document.getElementById('wfKpi2');
  if (!el || !results.length) return;
  const best = results.reduce((a, b) => (a.sharpe || 0) > (b.sharpe || 0) ? a : b);
  const poolLabel = {all:'全部',qdii:'QDII',a_share:'A股'};
  const pool = poolLabel[config?.pool] || config?.pool || '-';
  el.innerHTML = [
    { label: '最佳方案', value: best.scheme || '-' },
    { label: '年化收益', value: pct(best.annual_return), cls: cls(best.annual_return) },
    { label: 'Sharpe', value: fmt(best.sharpe, 2), cls: cls(best.sharpe) },
    { label: '最大回撤', value: pct(best.max_drawdown), cls: 'neg' },
    { label: '胜率', value: pct(best.win_rate) },
    { label: '基金池', value: `${pool} (${config?.n_funds || '-'})` },
    { label: '方案数', value: results.length },
    { label: '周期数', value: best.n_periods || '-' },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawWfSchemeTable(results) {
  const tbody = document.querySelector('#wfSchemeTable tbody');
  if (!tbody) return;
  tbody.innerHTML = results.map(r => `<tr>
    <td>${r.scheme}</td>
    <td class="${cls(r.annual_return)}">${pct(r.annual_return)}</td>
    <td>${fmt(r.sharpe, 2)}</td>
    <td class="neg">${pct(r.max_drawdown)}</td>
    <td>${pct(r.win_rate)}</td>
    <td class="${cls(r.alpha_annual)}">${pct(r.alpha_annual)}</td>
  </tr>`).join('');
  const cnt = document.getElementById('wfSchemeCount');
  if (cnt) cnt.textContent = `(${results.length} 个)`;
}

function drawWfEquity2(cum, benchCum) {
  const cumLengths = Object.values(cum).map(a => a.length);
  const nPeriods = benchCum.length || (cumLengths.length ? Math.max(1, ...cumLengths) : 1);
  const xData = Array.from({ length: nPeriods }, (_, i) => `P${i + 1}`);
  const series = [
    {
      name: '基准', type: 'line',
      data: benchCum.map(v => +(v * 100).toFixed(2)),
      lineStyle: { color: '#8b949e', type: 'dashed', width: 1.5 }, symbol: 'none', smooth: 0.1,
    },
    ...Object.entries(cum).map(([name, vals]) => ({
      name, type: 'line',
      data: vals.map(v => +(v * 100).toFixed(2)),
      symbol: 'none', smooth: 0.1, lineStyle: { width: 2 },
    })),
  ];
  updateChart('chart-wf-equity2', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['基准', ...Object.keys(cum)], textStyle: { color: '#8b949e', fontSize: 10 }, top: 8 },
    xAxis: { type: 'category', data: xData, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
    series,
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 50, bottom: 30 },
  });
}

function drawWfPeriodBars(results, periods) {
  if (!results.length) return;
  // 每个方案的逐期收益（从 periods 推算不出来，用 cumulative 差分近似）
  // 简化：只画基准逐期
  const benchRets = periods.map(p => p.bench_ret || 0);
  updateChart('chart-wf-periods', {
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: periods.map((_, i) => `P${i + 1}`), axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '收益%', axisLabel: { color: '#8b949e' } },
    series: [{
      name: '基准收益', type: 'bar',
      data: benchRets.map(v => +(v * 100).toFixed(2)),
      itemStyle: { color: (p) => p.value >= 0 ? '#3fb950' : '#f85149' },
      barMaxWidth: 16,
    }],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 30, bottom: 30 },
  });
}

function drawWfPeriodTable(periods) {
  const tbody = document.querySelector('#wfPeriodTable tbody');
  if (!tbody) return;
  tbody.innerHTML = periods.map((p, i) => `<tr>
    <td>${i + 1}</td><td>${p.train || '-'}</td><td>${p.test || '-'}</td>
    <td class="${cls(p.bench_ret)}">${pct(p.bench_ret)}</td><td>${p.n_universe || '-'}</td>
  </tr>`).join('');
}

function drawWfWindowHeatmap(cumulative) {
  const schemes = Object.keys(cumulative);
  if (!schemes.length) return;
  // 逐窗口收益 = 累积差分
  const windowRets = {};
  let maxAbs = 0;
  for (const s of schemes) {
    const vals = cumulative[s] || [];
    windowRets[s] = vals.map((v, i) => {
      const r = i === 0 ? v : v - vals[i - 1];
      maxAbs = Math.max(maxAbs, Math.abs(r));
      return r;
    });
  }
  const nWin = Math.max(...schemes.map(s => (cumulative[s] || []).length));
  const xData = Array.from({ length: nWin }, (_, i) => `P${i + 1}`);
  const heatData = [];
  for (let si = 0; si < schemes.length; si++) {
    const rets = windowRets[schemes[si]] || [];
    for (let wi = 0; wi < rets.length; wi++) {
      heatData.push([wi, si, +(rets[wi] * 100).toFixed(2)]);
    }
  }
  if (!maxAbs) maxAbs = 1;
  updateChart('chart-wf-heatmap', {
    tooltip: {
      formatter: p => `${schemes[p.value[1]]} / ${xData[p.value[0]]}: ${p.value[2]}%`,
    },
    xAxis: { type: 'category', data: xData, axisLabel: { color: '#8b949e', fontSize: 10, interval: Math.max(0, Math.floor(nWin / 20) - 1) }, splitArea: { show: true } },
    yAxis: { type: 'category', data: schemes, axisLabel: { color: '#8b949e' } },
    visualMap: {
      min: -(maxAbs * 100).toFixed(1), max: (maxAbs * 100).toFixed(1),
      calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
      inRange: { color: ['#f85149', '#161b22', '#238636', '#3fb950'] },
      textStyle: { color: '#8b949e' },
    },
    series: [{ type: 'heatmap', data: heatData, emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.5)' } } }],
    grid: { left: 80, right: 20, top: 10, bottom: 60 },
    dataZoom: [DZ_INSIDE],
  });
}

function drawWfWindowComparison(cumulative, benchmarkCum) {
  const schemes = Object.keys(cumulative);
  if (!schemes.length || !benchmarkCum.length) return;
  // 逐窗口收益
  const benchRets = benchmarkCum.map((v, i) => i === 0 ? v : v - benchmarkCum[i - 1]);
  const nWin = benchRets.length;
  const xData = Array.from({ length: nWin }, (_, i) => `P${i + 1}`);
  const series = [
    {
      name: '基准', type: 'bar',
      data: benchRets.map(v => +(v * 100).toFixed(2)),
      itemStyle: { color: 'rgba(139,148,158,0.5)' }, barMaxWidth: 12,
    },
    ...schemes.map(s => {
      const vals = cumulative[s] || [];
      const rets = vals.map((v, i) => i === 0 ? v : v - vals[i - 1]);
      return {
        name: s, type: 'line', showSymbol: false, smooth: 0.1, lineStyle: { width: 2 },
        data: rets.map(v => +(v * 100).toFixed(2)),
      };
    }),
  ];
  updateChart('chart-wf-window-cmp', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['基准', ...schemes], textStyle: { color: '#8b949e', fontSize: 10 }, top: 0 },
    xAxis: { type: 'category', data: xData, axisLabel: { color: '#8b949e', fontSize: 10, interval: Math.max(0, Math.floor(nWin / 20) - 1) } },
    yAxis: { type: 'value', name: '收益%', axisLabel: { color: '#8b949e' } },
    series,
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
    dataZoom: [DZ_INSIDE],
  });
}

async function loadWfResult() {
  try {
    const data = await fetchJson(API + '/api/walkforward');
    if (!data) {
      ensureTabEmptyCharts('wf');
      return;
    }
    const results = data.results || [];
    if (!results.length) {
      ensureTabEmptyCharts('wf');
      return;
    }

    wfPageData.results = results;
    wfPageData.cumulative = data.cumulative || {};
    wfPageData.benchmarkCum = data.benchmark_cumulative || [];
    wfPageData.periods = data.periods || [];

    drawWfKpi(results, data.config);
    drawWfSchemeTable(results);
    drawWfEquity2(wfPageData.cumulative, wfPageData.benchmarkCum);
    drawWfPeriodBars(results, wfPageData.periods);
    drawWfPeriodTable(wfPageData.periods);
    drawWfWindowHeatmap(wfPageData.cumulative);
    drawWfWindowComparison(wfPageData.cumulative, wfPageData.benchmarkCum);
  } catch (e) {
    console.error('loadWfResult:', e);
  }
}

function wfRun() {
  if (_gateCapabilitiesFailed || (scopeDecision('walkforward') && scopeDecision('walkforward').allowed !== true)) {
    appendLog('wf', formatBlockedMessage(scopeDecision('walkforward') || { reason: 'capability_unavailable' }, 'walkforward'));
    setStatus('walkforward', 'blocked');
    applyCapabilityLocks();
    return;
  }
  initWs();
  const logEl = document.getElementById('log-wf');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('wf', 0);
  const btn = document.getElementById('wfRunBtn');
  if (btn) btn.disabled = true;

  // 重置实时数据
  wfEquity.periods = []; wfEquity.schemes = {}; wfEquity.benchmark = [];

  const args = [];
  const train = document.getElementById('wf-arg-train')?.value;
  const test = document.getElementById('wf-arg-test')?.value;
  const top = document.getElementById('wf-arg-top')?.value;
  const scheme = document.getElementById('wf-arg-scheme')?.value;
  const pool = document.getElementById('wf-arg-pool')?.value;
  if (train) args.push('--train', train);
  if (test) args.push('--test', test);
  if (top) args.push('--top', top);
  if (scheme && scheme !== 'all') args.push('--scheme', scheme);
  if (pool && pool !== 'all') args.push('--pool', pool);

  window._pendingTaskName = 'walkforward';
  const payload = JSON.stringify({ action: 'start', task: 'walkforward', args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

// ── 每日信号独立页面 ────────────────────────────────────────────────────────

async function loadDailyResult() {
  try {
    const [simpleSignal, data, aShareState, gpResearch, tfrObservation, tfrHistory] = await Promise.all([
      fetchJson(API + '/api/daily_signal/simple'),
      fetchJson(API + '/api/daily_signals'),
      fetchJson(API + '/api/a_share_market_state/latest'),
      fetchJson(API + '/api/research/a_share_market_state_gp'),
      fetchJson(API + '/api/tfr/daily_observation'),
      fetchJson(API + '/api/tfr/daily_observation/history'),
    ]);
    drawDailySimpleSignal(simpleSignal);
    drawTfrDailyObservation(tfrObservation, tfrHistory);
    drawAShareMarketState(aShareState, gpResearch);
    if (!data) {
      ensureTabEmptyCharts('daily');
      return;
    }
    const items = data.items || [];
    drawDailyKpi(items);
    drawDailySignalTable(items);
    drawDailyHistory(items);
    if (!items.length) ensureTabEmptyCharts('daily');
  } catch (e) {
    console.error('loadDailyResult:', e);
    ensureTabEmptyCharts('daily');
  }
}

function drawDailySimpleSignal(data) {
  const el = document.getElementById('dailySimpleSignalCard');
  if (!el) return;
  const d = data || {};
  const funds = Array.isArray(d.actionable_funds) ? d.actionable_funds : (Array.isArray(d.funds) ? d.funds : []);
  const watchlist = Array.isArray(d.watchlist_funds) ? d.watchlist_funds : [];
  const warnings = Array.isArray(d.warnings) ? d.warnings : [];
  const context = d.context || {};
  const aShare = context.a_share_market_state || {};
  const gp = context.gp_research || {};
  const signal = d.signal || 'unavailable';
  const badgeText = signal === 'execute' ? '按计划执行'
    : signal === 'cautious' ? '谨慎执行'
    : signal === 'hold' ? '无操作'
    : signal === 'no_action' ? '无操作'
    : '暂无信号';
  const badgeClass = signal === 'execute' ? 'pos' : (signal === 'hold' || signal === 'no_action' ? '' : 'neg');
  const riskNote = warnings.find(w => String(w).includes('最新可得净值'))
    || warnings.find(w => String(w).includes('净值'))
    || '信号基于最新可得净值下的信号，不是盘中实时数据';
  const actionText = f => {
    const amount = f.buy_amount == null || isNaN(f.buy_amount) ? null : Number(f.buy_amount).toFixed(0);
    if (f.action === 'buy') return amount == null ? '买入' : `买入 ${amount} 元`;
    if (f.action === 'hold') return amount == null ? '持有' : `持有 ${amount} 元`;
    if (f.action === 'pause') return amount == null ? '暂停' : `暂停 ${amount} 元`;
    return '暂无有效信号';
  };
  const fundHtml = funds.length ? funds.map(f => {
    return `<div style="display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:12px;align-items:baseline;border-top:1px solid var(--border);padding-top:10px;min-width:240px">
      <div style="min-width:0"><b>${htmlEscape(f.code || '-')}</b> <span style="color:var(--text2);font-size:12px">${htmlEscape(f.name || f.fund_name || '')}</span></div>
      <div style="font-size:18px;font-weight:700;white-space:nowrap">${htmlEscape(actionText(f))}</div>
      <div style="font-size:12px;color:var(--text2);white-space:nowrap">净值 ${htmlEscape(f.latest_nav_date || '-')}</div>
    </div>`;
  }).join('') : '<div style="color:var(--text2);border-top:1px solid var(--border);padding-top:10px">暂无需要执行的基金操作</div>';
  const watchlistHtml = watchlist.length ? watchlist.map(f =>
    `<div>${htmlEscape(f.code || '-')} ${htmlEscape(f.name || '')}：${htmlEscape(f.reason || '观察')}</div>`
  ).join('') : '<div>无观察池候选</div>';
  const lagHtml = funds.length ? funds.map(f =>
    `<div>${htmlEscape(f.code || '-')}：净值 ${htmlEscape(f.latest_nav_date || '-')}，滞后 ${htmlEscape(f.data_lag_days ?? '-')} 天，${htmlEscape(f.reason || '')}</div>`
  ).join('') : '<div>无可执行基金滞后数据</div>';
  const aShareLine = `A股状态 ${aShare.regime || aShare.a_share_regime || '未使用'}，分数 ${fmt(aShare.score ?? aShare.a_share_score, 2)}，旁路观察，不改变买入金额`;
  const gpLine = `GP/GA ${gp.status || 'failed'} / ${gp.reason || 'no_gp_rule'}，production_allowed=${gp.production_allowed === true}`;
  el.innerHTML = `
    <h3>今日总信号 <span class="status-badge status-pending">最新可得净值</span></h3>
    <div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap;margin-bottom:12px">
      <div>
        <div style="font-size:12px;color:var(--text2)">今日信号</div>
        <div class="${badgeClass}" style="font-size:28px;font-weight:700;line-height:1.2">${htmlEscape(d.signal_text || badgeText)}</div>
      </div>
      <div style="font-size:12px;color:var(--text2);text-align:right">
        <div>可执行基金 ${funds.length}</div>
        <div>生成日期 ${htmlEscape(d.date || '-')}</div>
      </div>
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px">${fundHtml}</div>
    <div style="font-size:12px;color:var(--text2);margin-top:12px">${htmlEscape(riskNote)}</div>
    <details style="margin-top:8px;font-size:12px;color:var(--text2)">
      <summary>细节</summary>
      <div style="line-height:1.7;margin-top:6px">
        <div style="font-weight:600;color:var(--text)">观察池</div>
        ${watchlistHtml}
        <div style="font-weight:600;color:var(--text);margin-top:6px">A股状态</div>
        <div>${htmlEscape(aShareLine)}</div>
        <div style="font-weight:600;color:var(--text);margin-top:6px">GP/GA</div>
        <div>${htmlEscape(gpLine)}</div>
        <div style="font-weight:600;color:var(--text);margin-top:6px">数据滞后</div>
        ${lagHtml}
        <div style="font-weight:600;color:var(--text);margin-top:6px">风险备注</div>
        ${warnings.map(w => `<div>${htmlEscape(w)}</div>`).join('')}
      </div>
    </details>`;
}

function ensureTfrDailyObservationCard() {
  let el = document.getElementById('tfrDailyObservationCard');
  if (el) return el;
  const anchor = document.getElementById('dailySimpleSignalCard');
  if (!anchor || !anchor.parentNode) return null;
  el = document.createElement('div');
  el.className = 'card';
  el.id = 'tfrDailyObservationCard';
  el.style.marginBottom = '16px';
  anchor.insertAdjacentElement('afterend', el);
  return el;
}

function drawTfrDailyObservation(data, historyData) {
  const el = ensureTfrDailyObservationCard();
  if (!el) return;
  const d = data || {};
  const h = historyData || {};
  const routes = Array.isArray(d.routes) ? d.routes : [];
  const historyCount = Number(h.total_count || h.history_count || 0);
  const historyLine = historyCount > 0
    ? `观察历史：已记录 ${historyCount} 天；5D/20D/60D 后验待样本成熟`
    : '尚未记录观察历史';
  const guardrails = [
    '仅研究观察',
    '不改变买入金额',
    '不构成交易建议',
  ];
  const statusLabel = status => ({
    active: 'active',
    neutral: 'neutral',
    risk: 'risk',
    unavailable: 'unavailable',
  }[status] || 'unavailable');
  const statusCls = status => status === 'active' ? 'pos' : (status === 'risk' || status === 'unavailable' ? 'neg' : '');
  const routeHtml = routes.length ? routes.map(route => {
    const evidence = Array.isArray(route.evidence) ? route.evidence.slice(0, 3) : [];
    const caveats = Array.isArray(route.caveats) ? route.caveats.slice(0, 2) : [];
    return `<div style="border-top:1px solid var(--border);padding-top:10px;min-width:240px">
      <div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start;flex-wrap:wrap">
        <div style="min-width:0">
          <div style="font-weight:700">${htmlEscape(route.route_name || route.route_id || '-')}</div>
          <div style="font-size:12px;color:var(--text2)">${htmlEscape(route.fund_pool || '-')} · ${htmlEscape(route.latest_signal_date || '-')}</div>
        </div>
        <span class="status-badge status-pending ${statusCls(route.status)}">${htmlEscape(statusLabel(route.status))}</span>
      </div>
      <div style="font-size:12px;color:var(--text2);line-height:1.7;margin-top:6px">
        ${evidence.map(item => `<div>${htmlEscape(item)}</div>`).join('') || '<div>暂无可用证据</div>'}
        ${caveats.map(item => `<div>caveat：${htmlEscape(item)}</div>`).join('')}
      </div>
    </div>`;
  }).join('') : '<div style="color:var(--text2);border-top:1px solid var(--border);padding-top:10px">暂无 TFR 观察路由</div>';
  el.innerHTML = `
    <h3>靶向因子今日观察 <span class="status-badge status-pending">research-only</span></h3>
    <div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap;margin-bottom:10px">
      <div style="font-size:13px;color:var(--text2);line-height:1.7">${htmlEscape(d.summary_text || 'TFR 观察不可用；不改变买入金额。')}</div>
      <div style="font-size:12px;color:var(--text2);text-align:right">
        <div>as_of ${htmlEscape(d.as_of || '-')}</div>
        <div>routes ${routes.length}</div>
      </div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
      ${guardrails.map(text => `<span class="status-badge status-pending">${htmlEscape(text)}</span>`).join('')}
    </div>
    <div style="font-size:12px;color:var(--text2);margin-bottom:10px">${htmlEscape(historyLine)}</div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px">${routeHtml}</div>`;
}

function drawAShareMarketState(state, gpResearch) {
  const el = document.getElementById('aShareMarketStateCard');
  if (!el) return;
  const s = state || {};
  const gp = gpResearch || {};
  const score = s.a_share_score == null || isNaN(s.a_share_score) ? '-' : Number(s.a_share_score).toFixed(2);
  const components = [
    ['趋势', s.trend_score],
    ['广度', s.breadth_score],
    ['流动性', s.liquidity_score],
    ['风格', s.style_score],
    ['风险', s.risk_score],
  ];
  const staleSymbols = Array.isArray(s.stale_symbols) ? s.stale_symbols : [];
  const staleList = staleSymbols.map(item => {
    if (typeof item === 'string') return item;
    const symbol = item?.symbol || '-';
    const lastDate = item?.last_date ? ` ${item.last_date}` : '';
    return `${symbol}${lastDate}`;
  }).join(', ');
  const gpLine = `${gp.status || 'failed'} / ${gp.reason || 'no_gp_rule'} / not trading signal`;
  el.innerHTML = `
    <h3>A股市场状态 <span class="status-badge status-pending">旁路观察，不改变买入金额</span></h3>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:10px">
      <div><div style="font-size:12px;color:var(--text2)">A股状态</div><div style="font-size:20px;font-weight:700">${htmlEscape(s.a_share_regime || '未使用')} <span style="color:var(--text2);font-size:14px">${score}</span></div></div>
      <div><div style="font-size:12px;color:var(--text2)">占优风格</div><div>${htmlEscape(s.top_style || '-')}</div></div>
      <div><div style="font-size:12px;color:var(--text2)">数据日期</div><div>${htmlEscape(s.date || '-')}</div></div>
      <div><div style="font-size:12px;color:var(--text2)">raw CSV 状态</div><div>${htmlEscape(s.raw_csv_status || 'unknown')}</div></div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
      ${components.map(([label, value]) => `<span class="status-badge status-pending">${label} ${fmt(value, 2)}</span>`).join('')}
    </div>
    <div style="font-size:13px;color:var(--text2);line-height:1.7">
      <div>${htmlEscape(s.display_text || 'A股市场状态：未使用（旁路观察；不改变买入金额；历史与 GP/GA 验证未证明其可作为稳定买入信号）')}</div>
      <div>${htmlEscape(s.data_scope_text || 'breadth 是本地 A 股样本 proxy；raw CSV 状态=unknown；不是完整市场绿灯。')}</div>
      <div>stale symbols：${staleSymbols.length}${staleList ? `（${htmlEscape(staleList)}）` : ''}</div>
      <div>GP 研究结论：${htmlEscape(gpLine)}</div>
    </div>`;
}

function drawDailyKpi(items) {
  const el = document.getElementById('dailyKpi');
  if (!el) return;
  if (!items.length) { el.innerHTML = '<div class="kpi-item"><div class="label">暂无数据</div><div class="value">-</div></div>'; return; }
  const dates = [...new Set(items.map(it => it.date))].sort();
  const latest = dates[dates.length - 1] || '-';
  const latestItems = items.filter(it => it.date === latest);
  const buyCount = latestItems.filter(it => it.action && !it.action.includes('暂停') && +it.buy_amount > 0).length;
  const pauseCount = latestItems.filter(it => it.action && it.action.includes('暂停')).length;
  el.innerHTML = [
    { label: '最新日期', value: latest },
    { label: '信号数', value: latestItems.length },
    { label: '买入', value: buyCount, cls: 'pos' },
    { label: '暂停', value: pauseCount, cls: 'neg' },
    { label: '基金总数', value: items.length },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawDailySignalTable(items) {
  const tbody = document.querySelector('#dailySignalTable tbody');
  if (!tbody) return;
  // 取每个基金最新一条
  const byFund = {};
  items.forEach(it => { byFund[it.fund_code] = it; });
  const latest = Object.values(byFund).sort((a, b) => (b.score || 0) - (a.score || 0));
  tbody.innerHTML = latest.map(it => {
    const isBuy = it.action && !it.action.includes('暂停') && +it.buy_amount > 0;
    const actionCls = isBuy ? 'pos' : 'neg';
    return `<tr>
      <td>${it.fund_code || '-'}</td>
      <td>${it.fund_name || '-'}</td>
      <td class="${actionCls}">${it.action || '-'}</td>
      <td>${it.score ? Number(it.score).toFixed(1) : '-'}</td>
      <td>${it.execution_score ? Number(it.execution_score).toFixed(1) : '-'}</td>
      <td>${it.pause_state || '-'}</td>
    </tr>`;
  }).join('');
  const cnt = document.getElementById('dailySignalCount');
  if (cnt) cnt.textContent = `(${latest.length} 只)`;
}

function drawDailyHistory(items) {
  // 按日期分组统计买入/暂停数量
  const byDate = {};
  items.forEach(it => {
    const d = it.date;
    if (!byDate[d]) byDate[d] = { buy: 0, pause: 0 };
    if (it.action && !it.action.includes('暂停') && +it.buy_amount > 0) byDate[d].buy++;
    else byDate[d].pause++;
  });
  const dates = Object.keys(byDate).sort();
  if (!dates.length) { showEmptyChart('chart-daily-history', '暂无信号历史'); return; }
  updateChart('chart-daily-history', {
    tooltip: { trigger: 'axis' },
    legend: { data: ['买入', '暂停'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '基金数', axisLabel: { color: '#8b949e' } },
    series: [
      { name: '买入', type: 'bar', stack: 'total', data: dates.map(d => byDate[d].buy), itemStyle: { color: '#3fb950' } },
      { name: '暂停', type: 'bar', stack: 'total', data: dates.map(d => byDate[d].pause), itemStyle: { color: '#f85149' } },
    ],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
  });
}

function dailyRun() {
  initWs();
  const logEl = document.getElementById('log-daily_signal');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('daily_signal', 0);
  const btn = document.getElementById('dailyRunBtn');
  if (btn) btn.disabled = true;

  const args = [];
  const fund = document.getElementById('daily-arg-fund')?.value;
  if (fund) args.push('--fund', fund);

  window._pendingTaskName = 'daily_signal';
  const payload = JSON.stringify({ action: 'start', task: 'daily_signal', args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

// ── 每日拉取 ────────────────────────────────────────────────────────────────

let dailyFetchMeta = null;
const DAILY_FETCH_LABELS = {
  policy: '政策因子',
  report_heat: '研报热力',
  sector_density: '行业密度',
  report_momentum: '研报动量',
  market: '市场因子',
};

function localDateStr(d = new Date()) {
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function fmtTime(ts) {
  if (!ts) return '-';
  const d = new Date(ts * 1000);
  if (isNaN(d.getTime())) return '-';
  return d.toLocaleString('zh-CN', { hour12: false });
}

async function loadDailyFetchPage() {
  const dateEl = document.getElementById('dailyFetchDate');
  if (dateEl && !dateEl.value) dateEl.value = localDateStr();
  await loadDailyFetchMeta();
  await loadDailyFetchStatus();
}

async function loadDailyFetchMeta() {
  const d = await fetchJson(API + '/api/daily_fetch/meta');
  if (!d) return;
  dailyFetchMeta = d;

  const profileSel = document.getElementById('dailyFetchProfile');
  if (profileSel && !profileSel.options.length) {
    profileSel.innerHTML = (d.profiles || []).map(p => `<option value="${htmlEscape(p.name)}">${htmlEscape(p.name)}</option>`).join('');
  }

  const stepBox = document.getElementById('dailyFetchSteps');
  if (stepBox && !stepBox.children.length) {
    stepBox.innerHTML = (d.steps || []).map(step =>
      `<label style="font-size:12px;color:var(--text2)"><input type="checkbox" value="${htmlEscape(step.id)}"> only ${htmlEscape(step.id)}</label>`
    ).join('');
  }

  const tbody = document.querySelector('#dailyFetchStepTable tbody');
  if (tbody) {
    tbody.innerHTML = (d.steps || []).map(step => `<tr>
      <td>${htmlEscape(step.id)}</td>
      <td>${htmlEscape(step.group)}</td>
      <td>${htmlEscape(step.timeout)}s</td>
      <td>${htmlEscape(step.desc)}</td>
    </tr>`).join('');
  }
}

async function loadDailyFetchStatus(manual = false) {
  const dateEl = document.getElementById('dailyFetchDate');
  const date = dateEl?.value || localDateStr();
  const [d, mem] = await Promise.all([
    fetchJson(API + '/api/daily_fetch/status?date=' + encodeURIComponent(date) + '&runs_limit=10'),
    fetchJson(API + '/api/system/memory'),
  ]);
  if (!d) {
    if (manual) appendLog('daily_fetch', '状态请求失败');
    return;
  }

  const outputs = d.outputs || [];
  const okOutputs = outputs.filter(o => o.exists).length;
  const groups = Object.keys(d.snapshot || {}).length;
  const runs = d.latest_runs || [];
  const last = runs[0];
  const kpi = document.getElementById('dailyFetchKpi');
  if (kpi) {
    kpi.innerHTML = [
      { label: '检查日期', value: d.date || date },
      { label: '产物连通', value: `${okOutputs}/${outputs.length}`, cls: okOutputs === outputs.length && outputs.length ? 'pos' : 'neg' },
      { label: '快照分组', value: groups },
      {
        label: '内存',
        value: mem ? `${mem.percent}%` : '-',
        cls: mem && mem.status === 'danger' ? 'neg' : (mem && mem.status === 'ok' ? 'pos' : ''),
      },
      { label: '最近运行', value: last ? `${last.ok_count || 0}/${(last.ok_count || 0) + (last.fail_count || 0)}` : '-' },
    ].map(item => `<div class="kpi-item"><div class="label">${item.label}</div><div class="value ${item.cls || ''}">${item.value}</div></div>`).join('');
  }

  const outBody = document.querySelector('#dailyFetchOutputTable tbody');
  if (outBody) {
    outBody.innerHTML = outputs.map(o => `<tr>
      <td>${htmlEscape(DAILY_FETCH_LABELS[o.name] || o.name)}</td>
      <td class="${o.exists ? 'pos' : 'neg'}">${o.exists ? '已接通' : '缺失'}</td>
      <td>${fmtTime(o.mtime)}</td>
      <td style="font-size:12px;color:var(--text2)">${htmlEscape(o.path)}</td>
    </tr>`).join('');
  }

  renderDailyFetchRuns(runs);
}

function renderDailyFetchRuns(runs) {
  const tbody = document.querySelector('#dailyFetchRunTable tbody');
  if (!tbody) return;
  tbody.innerHTML = (runs || []).map(r => {
    const total = (r.ok_count || 0) + (r.fail_count || 0);
    const ok = !r.fail_count;
    return `<tr>
      <td style="font-size:12px">${htmlEscape(r.id || '')}</td>
      <td>${htmlEscape(r.profile || '')}</td>
      <td>${htmlEscape(r.target_date || '')}</td>
      <td class="${ok ? 'pos' : 'neg'}">${r.ok_count || 0}/${total || 0}</td>
      <td>${fmt(r.elapsed_sec || 0, 1)}s</td>
      <td>${(r.changes || []).length}</td>
      <td><button class="btn btn-sm" data-run-id="${htmlEscape(r.id || '')}">详情</button></td>
    </tr>`;
  }).join('');
}

async function showDailyFetchRun(runId) {
  if (!runId) return;
  const d = await fetchJson(API + '/api/daily_fetch/runs/' + encodeURIComponent(runId));
  const logEl = document.getElementById('log-daily_fetch');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'block'; }
  if (!d || d.error) {
    appendLog('daily_fetch', d?.error || '运行详情加载失败');
    return;
  }
  appendLog('daily_fetch', `运行 ${d.id}  ${d.profile || ''}  ${d.target_date || ''}`);
  appendLog('daily_fetch', `结果 ${d.ok_count || 0} ok / ${d.fail_count || 0} failed, ${fmt(d.elapsed_sec || 0, 1)}s`);
  (d.steps || []).forEach(step => {
    appendLog('daily_fetch', `[${step.ok ? 'ok' : 'fail'}] ${step.step_id} ${fmt(step.elapsed_sec || 0, 1)}s`);
    if (step.log_path) appendLog('daily_fetch', `  full log: ${step.log_path}`);
    (step.stdout_tail || []).slice(-3).forEach(line => appendLog('daily_fetch', '  ' + line));
    (step.stderr_tail || []).slice(-3).forEach(line => appendLog('daily_fetch', '  ' + line));
    if (step.error) appendLog('daily_fetch', '  ' + step.error);
  });
  if ((d.changes || []).length) {
    appendLog('daily_fetch', 'factor changes:');
    d.changes.forEach(change => appendLog('daily_fetch', '  ' + change));
  }
}

async function dailyFetchRun() {
  const btn = document.getElementById('dailyFetchRunBtn');
  const logEl = document.getElementById('log-daily_fetch');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('daily_fetch', 0);
  setStatus('daily_fetch', 'running');
  if (btn) btn.disabled = true;

  const checkedSteps = Array.from(document.querySelectorAll('#dailyFetchSteps input:checked')).map(x => x.value);
  const body = {
    profile: document.getElementById('dailyFetchProfile')?.value || 'daily',
    days: Number(document.getElementById('dailyFetchDays')?.value || 1),
    min_reports: Number(document.getElementById('dailyFetchMinReports')?.value || 3),
    skip_llm: !!document.getElementById('dailyFetchSkipLlm')?.checked,
    skip_market: !!document.getElementById('dailyFetchSkipMarket')?.checked,
    fail_fast: !!document.getElementById('dailyFetchFailFast')?.checked,
    run_signal: !!document.getElementById('dailyFetchRunSignal')?.checked,
    signal_fund: document.getElementById('dailyFetchSignalFund')?.value?.trim() || '',
  };
  if (checkedSteps.length) body.only_steps = checkedSteps;

  try {
    const r = await fetch(API + '/api/daily_fetch/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) throw new Error(d.error || '启动失败');

    const taskName = d.task_name || 'daily_fetch';
    window._pendingTaskName = taskName;
    window._taskNameMap = window._taskNameMap || {};
    window._taskNameMap[d.task_id] = taskName;
    sendWsPayload(JSON.stringify({ action: 'subscribe', task_id: d.task_id }));
    appendLog('daily_fetch', `已启动 ${taskName}: ${d.task_id}`);
    appendLog('daily_fetch', `args: ${(d.args || []).join(' ')}`);
    await loadDailyFetchStatus();
  } catch (e) {
    setStatus('daily_fetch', 'error');
    appendLog('daily_fetch', '[ERROR] ' + e.message);
    if (btn) btn.disabled = false;
  }
}

document.querySelector('#dailyFetchRunTable tbody')?.addEventListener('click', e => {
  const btn = e.target.closest('button[data-run-id]');
  if (btn) showDailyFetchRun(btn.dataset.runId);
});

// ── 基金深度分析（NAV+买卖点 / 评分 / 持仓 / 分布）───────────────────────────

async function loadDailyDetail() {
  const code = document.getElementById('daily-detail-fund')?.value;
  if (!code) return;
  const status = document.getElementById('daily-detail-status');
  if (status) status.textContent = '加载中...';
  try {
    const data = await fetchJson(`${API}/api/daily_backtest/${code}`);
    if (!data || data.error) { if (status) status.textContent = data?.error || '无数据'; return; }
    const rows = data.data || [];
    if (!rows.length) { if (status) status.textContent = '无数据'; return; }
    if (status) status.textContent = `${data.fund_name || code} ${rows.length}条`;

    const dates = rows.map(r => r.date);
    const navs = rows.map(r => +r.nav || 0);
    const scores = rows.map(r => +r.score || 0);
    const execScores = rows.map(r => +r.execution_score || 0);
    const amounts = rows.map(r => +r.amount || 0);
    const marketValues = rows.map(r => +r.market_value || 0);
    const invested = rows.map(r => +r.invested || 0);
    const profits = rows.map(r => +r.profit || 0);
    const returnPcts = rows.map(r => +(r.return_pct || 0));
    const pauseStates = rows.map(r => r.pause_state || '');

    drawDailyNavWithMarkers(dates, navs, amounts, scores, pauseStates, data.fund_name || code);
    drawDailyScoreTimeline(dates, scores, execScores, amounts, data.fund_name || code);
    drawDailyPnlCurve(dates, marketValues, invested, profits, returnPcts, data.fund_name || code);
    drawDailyScoreDist(scores, data.fund_name || code);
  } catch (e) {
    console.error('loadDailyDetail:', e);
    if (status) status.textContent = '加载失败';
  }
}

function drawDailyNavWithMarkers(dates, navs, amounts, scores, pauseStates, fundName) {
  const sampled = downsample(dates, navs, 400);
  const buyPts = [], sellPts = [];
  for (let i = 0; i < dates.length; i++) {
    const amt = amounts[i];
    const isPause = pauseStates[i] && pauseStates[i].includes('暂停');
    if (amt > 0 && !isPause) buyPts.push([dates[i], navs[i]]);
    else if (amt > 0 && isPause) sellPts.push([dates[i], navs[i]]);
  }
  updateChart('chart-daily-nav', {
    title: { text: `${fundName} NAV + 买卖点`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 60, top: 0 },
    tooltip: {
      trigger: 'axis',
      formatter: ps => {
        const p = ps[0];
        const idx = dates.indexOf(p.axisValue);
        const amt = idx >= 0 ? amounts[idx] : 0;
        const sc = idx >= 0 ? scores[idx] : 0;
        const pause = idx >= 0 ? pauseStates[idx] : '';
        let s = `${p.axisValue}<br/>NAV: ${p.value.toFixed(4)}<br/>评分: ${sc.toFixed(1)}`;
        if (amt > 0) s += `<br/>金额: ${amt.toFixed(0)}`;
        if (pause) s += `<br/>状态: ${pause}`;
        return s;
      },
    },
    legend: { data: ['NAV', '买入', '低分买入'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: sampled.dates, axisLabel: { color: '#8b949e', fontSize: 11 }, boundaryGap: false },
    yAxis: { type: 'value', name: 'NAV', scale: true, axisLabel: { color: '#8b949e' }, splitLine: { lineStyle: { color: '#21262d' } } },
    series: [
      { name: 'NAV', type: 'line', data: sampled.values, symbol: 'none', smooth: 0.1, lineStyle: { color: '#58a6ff', width: 2 }, areaStyle: { color: 'rgba(88,166,255,.08)' } },
      { name: '买入', type: 'scatter', data: buyPts, symbol: 'triangle', symbolSize: 10, itemStyle: { color: '#3fb950' }, z: 10 },
      { name: '低分买入', type: 'scatter', data: sellPts, symbol: 'triangle', symbolSize: 10, symbolRotate: 180, itemStyle: { color: '#f85149' }, z: 10 },
    ],
    dataZoom: [DZ_INSIDE, { type: 'slider', height: 24, bottom: 8 }],
    grid: { left: 60, right: 20, bottom: 60, top: 50 },
  });
}

function drawDailyScoreTimeline(dates, scores, execScores, amounts, fundName) {
  const buyAmts = amounts.map(a => a > 0 ? a : 0);
  updateChart('chart-daily-score', {
    title: { text: `${fundName} 评分时间线`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: {
      trigger: 'axis',
      formatter: ps => {
        const d = ps[0]?.axisValue || '';
        const idx = dates.indexOf(d);
        let s = d;
        ps.forEach(p => { if (p.value != null) s += `<br/>${p.seriesName}: ${typeof p.value === 'number' ? p.value.toFixed(2) : p.value}`; });
        if (idx >= 0 && amounts[idx] > 0) s += `<br/>买入: ${amounts[idx].toFixed(0)}`;
        return s;
      },
    },
    legend: { data: ['评分', '执行评分', '买入金额'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 10 }, boundaryGap: false },
    yAxis: [
      { type: 'value', name: '评分', min: 0, max: 100, axisLabel: { color: '#8b949e' }, splitLine: { lineStyle: { color: '#21262d' } } },
      { type: 'value', name: '金额', axisLabel: { color: '#8b949e' }, splitLine: { show: false } },
    ],
    series: [
      { name: '评分', type: 'line', data: scores, symbol: 'none', smooth: 0.1, lineStyle: { color: '#58a6ff', width: 2 }, areaStyle: { color: 'rgba(88,166,255,.1)' },
        markLine: { silent: true, data: [
          { yAxis: 35, lineStyle: { color: '#f85149', type: 'dashed' }, label: { formatter: 'T买 35', color: '#f85149', fontSize: 10 } },
          { yAxis: 65, lineStyle: { color: '#3fb950', type: 'dashed' }, label: { formatter: 'T卖 65', color: '#3fb950', fontSize: 10 } },
        ]},
      },
      { name: '执行评分', type: 'line', data: execScores, symbol: 'none', smooth: 0.1, lineStyle: { color: '#8b949e', width: 1, type: 'dashed' } },
      { name: '买入金额', type: 'bar', yAxisIndex: 1, data: buyAmts, itemStyle: { color: 'rgba(63,185,80,.4)' }, barMaxWidth: 6 },
    ],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 60, top: 60, bottom: 30 },
  });
}

function drawDailyPnlCurve(dates, marketValues, invested, profits, returnPcts, fundName) {
  updateChart('chart-daily-pnl', {
    title: { text: `${fundName} 持仓收益`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: {
      trigger: 'axis',
      formatter: ps => {
        const d = ps[0]?.axisValue || '';
        const idx = dates.indexOf(d);
        let s = d;
        ps.forEach(p => { if (p.value != null) s += `<br/>${p.seriesName}: ${typeof p.value === 'number' ? p.value.toFixed(2) : p.value}`; });
        if (idx >= 0) s += `<br/>收益率: ${(returnPcts[idx] * 100).toFixed(2)}%`;
        return s;
      },
    },
    legend: { data: ['市值', '成本', '盈亏'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 10 }, boundaryGap: false },
    yAxis: [
      { type: 'value', name: '元', axisLabel: { color: '#8b949e' }, splitLine: { lineStyle: { color: '#21262d' } } },
      { type: 'value', name: '盈亏', axisLabel: { color: '#8b949e' }, splitLine: { show: false } },
    ],
    series: [
      { name: '市值', type: 'line', data: marketValues, symbol: 'none', smooth: 0.1, lineStyle: { color: '#58a6ff', width: 2 }, areaStyle: { color: 'rgba(88,166,255,.08)' } },
      { name: '成本', type: 'line', data: invested, symbol: 'none', smooth: 0.1, lineStyle: { color: '#d29922', width: 1.5, type: 'dashed' } },
      { name: '盈亏', type: 'bar', yAxisIndex: 1, data: profits.map(v => +v.toFixed(2)), itemStyle: { color: p => p.value >= 0 ? 'rgba(63,185,80,.5)' : 'rgba(248,81,73,.5)' }, barMaxWidth: 4 },
    ],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 60, top: 60, bottom: 30 },
  });
}

function drawDailyScoreDist(scores, fundName) {
  if (!scores.length) return;
  const bins = {};
  const step = 2;
  scores.forEach(s => { const b = Math.floor(s / step) * step; const key = `${b}-${b + step}`; bins[key] = (bins[key] || 0) + 1; });
  const binKeys = Object.keys(bins).sort((a, b) => parseInt(a) - parseInt(b));
  const binColors = binKeys.map(k => {
    const mid = parseInt(k) + step / 2;
    if (mid >= 60) return '#3fb950';
    if (mid >= 45) return '#58a6ff';
    if (mid >= 35) return '#d29922';
    return '#f85149';
  });
  const avg = scores.reduce((s, v) => s + v, 0) / scores.length;
  const sorted = [...scores].sort((a, b) => a - b);
  const med = sorted[Math.floor(sorted.length / 2)];
  updateChart('chart-daily-score-dist', {
    title: { text: `${fundName} 评分分布 (avg=${avg.toFixed(1)} med=${med.toFixed(1)})`, textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis', formatter: ps => `${ps[0].name}分<br/>${ps[0].value} 天` },
    xAxis: { type: 'category', data: binKeys, axisLabel: { color: '#8b949e', fontSize: 10 } },
    yAxis: { type: 'value', name: '天数', axisLabel: { color: '#8b949e' } },
    series: [{
      type: 'bar', data: binKeys.map((k, i) => ({ value: bins[k], itemStyle: { color: binColors[i] } })),
      barMaxWidth: 24,
      label: { show: true, position: 'top', color: '#8b949e', fontSize: 10, formatter: p => p.value > 0 ? p.value : '' },
    }],
    grid: { left: 60, right: 20, top: 40, bottom: 20 },
  });
}

// 加载基金列表到每日信号下拉（每日信号页 + 独立详情）
async function loadDailyFundOptions() {
  try {
  const data = await fetchJson(API + '/api/nav_list');
  if (!data) return;
  const sels = ['daily-arg-fund', 'arg-daily_signal-fund'].map(id => document.getElementById(id)).filter(Boolean);
  const detailSel = document.getElementById('daily-detail-fund');
  (data.items || []).forEach(it => {
    sels.forEach(sel => {
      const o = document.createElement('option');
      o.value = it.code;
      o.textContent = `${it.code} ${it.name}`;
      sel.appendChild(o);
    });
    if (detailSel) {
      const o2 = document.createElement('option');
      o2.value = it.code;
      o2.textContent = `${it.code} ${it.name}`;
      detailSel.appendChild(o2);
    }
  });
  // 自动加载第一个有回测数据的基金
  if (detailSel && detailSel.options.length > 1) {
    loadDailyDetail();
  }
  } catch (e) { console.error('loadDailyFundOptions:', e); }
}

// ── IC 测试独立页面 ─────────────────────────────────────────────────────────

let icSortKey = 'ic';
let icSortAsc = false;
let icPageData = [];

function drawIcKpi(data) {
  const el = document.getElementById('icKpi');
  if (!el || !data.length) return;
  const avgIc = data.reduce((s, r) => s + r.ic, 0) / data.length;
  const posPct = data.filter(r => r.ic > 0).length / data.length;
  const best = data.reduce((a, b) => a.ic > b.ic ? a : b);
  const worst = data.reduce((a, b) => a.ic < b.ic ? a : b);
  el.innerHTML = [
    { label: '因子数', value: data.length },
    { label: '平均IC', value: fmt(avgIc), cls: cls(avgIc) },
    { label: 'IC>0占比', value: pct(posPct), cls: cls(posPct - 0.5) },
    { label: '最佳IC因子', value: best.name.length > 14 ? best.name.slice(0, 12) + '..' : best.name },
    { label: '最差IC因子', value: worst.name.length > 14 ? worst.name.slice(0, 12) + '..' : worst.name },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawIcTable(data) {
  const sorted = [...data].sort((a, b) => {
    const va = a[icSortKey], vb = b[icSortKey];
    if (typeof va === 'string') return icSortAsc ? va.localeCompare(vb) : vb.localeCompare(va);
    return icSortAsc ? va - vb : vb - va;
  });
  const tbody = document.querySelector('#icRankTable tbody');
  if (!tbody) return;
  tbody.innerHTML = sorted.map(r => `<tr>
    <td title="${r.name}">${r.name.length > 28 ? r.name.slice(0, 26) + '..' : r.name}</td>
    <td class="${cls(r.ic)}">${fmt(r.ic)}</td>
    <td>${fmt(r.icir, 2)}</td>
    <td>${pct(r.positive_pct)}</td>
    <td>${r.direction > 0 ? '&#x25B2;' : '&#x25BC;'}</td>
    <td>${r.source || '-'}</td>
  </tr>`).join('');
  const cnt = document.getElementById('icFactorCount');
  if (cnt) cnt.textContent = `(${data.length} 个)`;
}

function drawIcTop(data) {
  const top = [...(data || [])].sort((a, b) => Math.abs(b.ic) - Math.abs(a.ic)).slice(0, 20);
  if (!top.length) { showEmptyChart('chart-ic-top', '暂无 IC 数据'); return; }
  updateChart('chart-ic-top', {
    tooltip: { trigger: 'axis', formatter: p => `${p[0].name}<br/>IC: ${p[0].value}` },
    xAxis: { type: 'category', data: top.map(r => r.name.length > 20 ? r.name.slice(0, 18) + '..' : r.name), axisLabel: { rotate: 45, fontSize: 10, color: '#8b949e' } },
    yAxis: { type: 'value', name: 'IC', axisLabel: { color: '#8b949e' } },
    series: [{ type: 'bar', data: top.map(r => ({ value: +r.ic.toFixed(4), itemStyle: { color: r.ic >= 0 ? '#3fb950' : '#f85149' } })) }],
    dataZoom: [DZ_INSIDE],
    grid: { bottom: 100, left: 60, right: 20, top: 20 },
  });
}

function drawIcDist(data) {
  const ics = (data || []).map(r => r.ic).filter(v => v !== 0);
  if (!ics.length) { showEmptyChart('chart-ic-dist', '暂无 IC 数据'); return; }
  const bins = {};
  ics.forEach(v => { const b = Math.round(v * 100) / 100; bins[b] = (bins[b] || 0) + 1; });
  const binKeys = Object.keys(bins).map(Number).sort((a, b) => a - b);
  updateChart('chart-ic-dist', {
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: binKeys.map(b => b.toFixed(2)), axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '频次', axisLabel: { color: '#8b949e' } },
    series: [{ type: 'bar', data: binKeys.map(b => bins[b]), itemStyle: { color: '#58a6ff' } }],
    grid: { left: 60, right: 20, top: 20 },
  });
}

async function loadIcResult() {
  try {
    const ic = await fetchJson(API + '/api/ic?source=all');
    if (!ic) return;
    const icResults = ic.results || {};
    icPageData = Object.entries(icResults).map(([name, v]) => ({
      name,
      ic: v.spearman_ic || v.mean_ic || 0,
      icir: v.spearman_icir || v.icir || 0,
      positive_pct: v.spearman_pos_pct || v.positive_pct || 0,
      direction: v.direction || 1,
      source: v.source || '-',
    }));
    if (!icPageData.length) {
      showEmptyChart('chart-ic-top', '暂无 IC 数据');
      showEmptyChart('chart-ic-dist', '暂无 IC 数据');
      return;
    }
    drawIcKpi(icPageData);
    drawIcTable(icPageData);
    drawIcTop(icPageData);
    drawIcDist(icPageData);
  } catch (e) {
    console.error('loadIcResult:', e);
    showEmptyChart('chart-ic-top', '暂无 IC 数据');
    showEmptyChart('chart-ic-dist', '暂无 IC 数据');
  }
}

// 表头排序
document.querySelectorAll('#icRankTable th[data-sort]').forEach(th => {
  th.addEventListener('click', () => {
    const key = th.dataset.sort;
    if (icSortKey === key) icSortAsc = !icSortAsc;
    else { icSortKey = key; icSortAsc = false; }
    document.querySelectorAll('#icRankTable th').forEach(h => h.textContent = h.textContent.replace(/ [▲▼]/, ''));
    th.textContent += icSortAsc ? ' ▲' : ' ▼';
    drawIcTable(icPageData);
  });
});

function icRun() {
  initWs();
  const logEl = document.getElementById('log-ic_full');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('ic_full', 0);
  setStatus('ic_full', 'running');
  const btn = document.getElementById('icRunBtn');
  if (btn) btn.disabled = true;

  const args = [];

  window._pendingTaskName = 'ic_full';
  const payload = JSON.stringify({ action: 'start', task: 'ic_full', args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

// ── IC 显著性检验 + 因子库同步 ──────────────────────────────────────────────

let icTestFactors = {};   // {name: {source, ic_status, ...}}
let icTestSelected = new Set();

async function loadIcTestFactors() {
  const d = await fetchJson(API + '/api/ic/factors');
  if (!d || !d.factors) return;
  icTestFactors = d.factors;
  // 填充来源下拉
  const srcSel = document.getElementById('icTestSourceFilter');
  if (srcSel && srcSel.options.length <= 1) {
    fillSourceSelect(srcSel, await loadFactorSourceMeta(d.factors), 'all', '全部来源');
  }
  const counts = d.status_counts || {};
  const cntEl = document.getElementById('icTestStatusCounts');
  if (cntEl) cntEl.textContent = `通过 ${counts.pass || 0} | 未通过 ${counts.fail || 0} | 未测试 ${counts.untested || 0}`;
  renderIcTestFactorTable();
}

function renderIcTestFactorTable() {
  const search = (document.getElementById('icTestSearch')?.value || '').toLowerCase();
  const srcFilter = document.getElementById('icTestSourceFilter')?.value || 'all';
  const statusFilter = document.getElementById('icTestStatusFilter')?.value || 'all';
  let entries = Object.entries(icTestFactors);
  if (search) entries = entries.filter(([n]) => n.toLowerCase().includes(search));
  if (srcFilter !== 'all') entries = entries.filter(([, f]) => f.source === srcFilter);
  if (statusFilter !== 'all') entries = entries.filter(([, f]) => f.ic_status === statusFilter);
  const tbody = document.querySelector('#icTestFactorTable tbody');
  if (!tbody) return;
  tbody.innerHTML = entries.map(([name, f]) => {
    const checked = icTestSelected.has(name) ? 'checked' : '';
    const statusIcon = f.ic_status === 'pass' ? '<span style="color:var(--green)">PASS</span>' :
                        f.ic_status === 'fail' ? '<span style="color:var(--red)">FAIL</span>' :
                        '<span style="color:var(--text2)">-</span>';
    return `<tr>
      <td><input type="checkbox" data-factor="${name}" ${checked}></td>
      <td title="${name}">${name.length > 36 ? name.slice(0, 34) + '..' : name}</td>
      <td>${f.source}</td>
      <td>${statusIcon}</td>
    </tr>`;
  }).join('');
  updateIcTestSelectedCount();
}

function updateIcTestSelectedCount() {
  const el = document.getElementById('icTestSelectedCount');
  if (el) el.textContent = `已选 ${icTestSelected.size}`;
}

// 全选/取消
document.getElementById('icTestSelectAll')?.addEventListener('change', function() {
  const boxes = document.querySelectorAll('#icTestFactorTable tbody input[type=checkbox]');
  boxes.forEach(cb => {
    cb.checked = this.checked;
    const name = cb.dataset.factor;
    if (name) { if (this.checked) icTestSelected.add(name); else icTestSelected.delete(name); }
  });
  updateIcTestSelectedCount();
});

// 行内 checkbox 事件委托
document.querySelector('#icTestFactorTable tbody')?.addEventListener('change', function(e) {
  if (e.target.type !== 'checkbox') return;
  const name = e.target.dataset.factor;
  if (!name) return;
  if (e.target.checked) icTestSelected.add(name); else icTestSelected.delete(name);
  updateIcTestSelectedCount();
});

// 搜索/筛选实时渲染
document.getElementById('icTestSearch')?.addEventListener('input', renderIcTestFactorTable);
document.getElementById('icTestSourceFilter')?.addEventListener('change', renderIcTestFactorTable);
document.getElementById('icTestStatusFilter')?.addEventListener('change', renderIcTestFactorTable);

async function runIcTest() {
  const factorNames = [...icTestSelected];
  if (!factorNames.length) {
    document.getElementById('icTestProgress').textContent = '请先选择因子';
    return;
  }
  const btn = document.getElementById('icTestRunBtn');
  const progressEl = document.getElementById('icTestProgress');
  if (btn) btn.disabled = true;
  if (progressEl) progressEl.textContent = `正在检验 ${factorNames.length} 个因子...`;
  updateProgress('ic_test', 0);
  setStatus('ic_test', 'running');

  const method = document.getElementById('icTestMethod')?.value || 'newey_west';
  const alpha = parseFloat(document.getElementById('icTestAlpha')?.value || '0.10');

  try {
    const r = await fetch(API + '/api/ic/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ factor_names: factorNames, method, alpha }),
    });
    const d = await r.json();
    if (!d.ok) {
      if (progressEl) progressEl.textContent = d.error || '检验失败';
      setStatus('ic_test', 'error');
      if (btn) btn.disabled = false;
      return;
    }
    // WebSocket 会推送进度，这里只记录 task_id
    window._icTestTaskId = d.task_id;
    if (progressEl) progressEl.textContent = '检验已启动，WebSocket 推送进度...';
  } catch (e) {
    if (progressEl) progressEl.textContent = '请求失败: ' + e.message;
    setStatus('ic_test', 'error');
    if (btn) btn.disabled = false;
  }
}

async function loadIcTestResults() {
  try {
    const [d, icData] = await Promise.all([
      fetchJson(API + '/api/ic/test_results'),
      fetchJson(API + '/api/ic?source=all'),
    ]);
    const icResults = icData?.results || {};
    if (d && d.ok && d.results && Object.keys(d.results).length) {
      renderIcTestResults(d.results, icResults);
    } else {
      showEmptyChart('chart-ic-test-result', '暂无检验结果');
    }
  } catch (e) {
    console.error('loadIcTestResults:', e);
    showEmptyChart('chart-ic-test-result', '暂无检验结果');
  }
}

function renderIcTestResults(results, icAllResults) {
  const entries = Object.entries(results).sort((a, b) => (b[1].mean_ic || 0) - (a[1].mean_ic || 0));
  const cntEl = document.getElementById('icTestResultCount');
  if (cntEl) cntEl.textContent = `(${entries.length} 个)`;
  // 更新表头增加 ICIR / Pearson IC / IC正率
  const thead = document.querySelector('#icTestResultTable thead tr');
  if (thead) thead.innerHTML = '<th>因子名</th><th>IC均值</th><th>ICIR</th><th>Pearson IC</th><th>IC正率</th><th>t值</th><th>p值</th><th>adj_p</th><th>FDR</th><th>判定</th>';
  const tbody = document.querySelector('#icTestResultTable tbody');
  if (!tbody) return;
  tbody.innerHTML = entries.map(([name, r]) => {
    const pass = r.verdict === 'pass';
    const verdictColor = pass ? 'var(--green)' : 'var(--red)';
    const verdictText = pass ? 'PASS' : 'FAIL';
    const ic = icAllResults[name] || {};
    const icir = ic.spearman_icir ?? r.icir ?? null;
    const pearsonIc = ic.pearson_ic ?? null;
    const posPct = ic.spearman_pos_pct ?? r.positive_pct ?? null;
    return `<tr>
      <td title="${name}" class="factor-name-click" data-factor="${name}" style="cursor:pointer;color:var(--accent)">${name.length > 30 ? name.slice(0, 28) + '..' : name}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(icir, 2)}</td>
      <td class="${cls(pearsonIc)}">${fmt(pearsonIc)}</td>
      <td>${pct(posPct)}</td>
      <td>${fmt(r.t_stat, 2)}</td>
      <td>${typeof r.p_value === 'number' ? r.p_value.toFixed(4) : '-'}</td>
      <td>${typeof r.adjusted_p === 'number' ? r.adjusted_p.toFixed(4) : '-'}</td>
      <td>${r.fdr_significant != null ? (r.fdr_significant ? '<span style="color:var(--green)">Y</span>' : '<span style="color:var(--red)">N</span>') : '-'}</td>
      <td style="color:${verdictColor};font-weight:bold">${verdictText}</td>
    </tr>`;
  }).join('');
  // 画结果分布图
  drawIcTestResultChart(entries);
}

function drawIcTestResultChart(entries) {
  if (!entries || !entries.length) { showEmptyChart('chart-ic-test-result', '暂无检验结果'); return; }
  const pass = entries.filter(([, r]) => r.verdict === 'pass').length;
  const fail = entries.length - pass;
  updateChart('chart-ic-test-result', {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { color: '#8b949e' } },
    series: [{
      type: 'pie', radius: ['40%', '65%'],
      label: { formatter: '{b}: {c} ({d}%)', color: '#c9d1d9' },
      data: [
        { value: pass, name: '通过', itemStyle: { color: '#3fb950' } },
        { value: fail, name: '未通过', itemStyle: { color: '#f85149' } },
      ],
    }],
  });
  // 也画 IC均值 vs t值散点
  const ics = entries.map(([, r]) => r.mean_ic || 0);
  const ts = entries.map(([, r]) => r.t_stat || 0);
  const names = entries.map(([n]) => n.length > 20 ? n.slice(0, 18) + '..' : n);
  if (entries.length > 1) {
    // 用 chart-ic-top 复用为散点图? 不, 用新 div 或复用 dist
    // 实际上用已有 chart-ic-dist 不合适，只画饼图够了
  }
}

// ── 滚动IC 独立页面 ─────────────────────────────────────────────────────────

function drawRollingKpi(data) {
  const el = document.getElementById('rollingKpi');
  if (!el) return;
  const results = data.results || [];
  const nFactors = results.length;
  const allWindows = results.length ? Math.max(...results.map(r => r.n_windows || 0)) : 0;
  const stableCount = results.filter(r => (r.stable_pct || 0) > 0.5).length;
  const stableRatio = nFactors > 0 ? stableCount / nFactors : 0;
  const avgStd = nFactors > 0 ? results.reduce((s, r) => s + (r.ic_std || 0), 0) / nFactors : 0;
  el.innerHTML = [
    { label: '因子数', value: nFactors },
    { label: '窗口数', value: allWindows },
    { label: '稳定因子占比', value: pct(stableRatio), cls: stableRatio > 0.3 ? 'pos' : 'neg' },
    { label: '平均IC标准差', value: fmt(avgStd) },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawRollingTable(results) {
  const tbody = document.querySelector('#rollingTable tbody');
  if (!tbody) return;
  tbody.innerHTML = (results || []).map(r => {
    const trendVal = r.trend || 0;
    const trendLabel = trendVal > 0.005 ? '&#x25B2; 上升' : trendVal < -0.005 ? '&#x25BC; 下降' : '&#x2500; 平稳';
    return `<tr>
      <td title="${r.factor}">${r.factor.length > 28 ? r.factor.slice(0, 26) + '..' : r.factor}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(r.ic_std)}</td>
      <td>${pct(r.stable_pct)}</td>
      <td class="${cls(trendVal)}">${trendLabel}</td>
    </tr>`;
  }).join('');
  const cnt = document.getElementById('rollingFactorCount');
  if (cnt) cnt.textContent = `(${(results || []).length} 个)`;
}

function drawRollingHeatmap(results, windowsData) {
  if (!results || !results.length || !windowsData) return;
  const topFactors = results.slice(0, 20).map(r => r.factor);
  const allDates = new Set();
  topFactors.forEach(f => (windowsData[f] || []).forEach(w => allDates.add(w.date)));
  let dates = [...allDates].sort();
  if (dates.length > 60) {
    const step = Math.ceil(dates.length / 60);
    const sampled = [];
    for (let i = 0; i < dates.length; i += step) sampled.push(dates[Math.min(i + step - 1, dates.length - 1)]);
    dates = sampled;
  }
  const heatData = [];
  topFactors.forEach((f, fi) => {
    const winMap = {};
    (windowsData[f] || []).forEach(w => { winMap[w.date] = w.ic; });
    dates.forEach((d, di) => { if (d in winMap) heatData.push([di, fi, +winMap[d].toFixed(4)]); });
  });
  const absMax = heatData.length ? Math.max(Math.abs(Math.min(...heatData.map(d => d[2]))), Math.abs(Math.max(...heatData.map(d => d[2]))), 0.05) : 0.1;
  updateChart('chart-rolling-heatmap', {
    tooltip: { formatter: p => `${topFactors[p.value[1]]}<br/>${dates[p.value[0]]}<br/>IC: ${p.value[2]}` },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 }, splitArea: { show: true } },
    yAxis: { type: 'category', data: topFactors.map(f => f.length > 24 ? f.slice(0, 22) + '..' : f), axisLabel: { color: '#8b949e', fontSize: 10 } },
    visualMap: { min: -absMax, max: absMax, calculable: true, orient: 'horizontal', left: 'center', bottom: 0, inRange: { color: ['#f85149', '#161b22', '#3fb950'] }, textStyle: { color: '#8b949e' } },
    series: [{ type: 'heatmap', data: heatData, label: { show: false }, emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.5)' } } }],
    grid: { left: 200, right: 40, top: 10, bottom: 60 },
    dataZoom: [{ ...DZ_INSIDE, xAxisIndex: 0 }],
  });
}

function drawRollingLines(results, windowsData) {
  if (!results || !results.length || !windowsData) return;
  const top5 = results.slice(0, 5).map(r => r.factor);
  const allDates = new Set();
  top5.forEach(f => (windowsData[f] || []).forEach(w => allDates.add(w.date)));
  const dates = [...allDates].sort();
  const series = top5.map(f => {
    const winMap = {};
    (windowsData[f] || []).forEach(w => { winMap[w.date] = w.ic; });
    return {
      name: f.length > 24 ? f.slice(0, 22) + '..' : f,
      type: 'line',
      data: dates.map(d => winMap[d] != null ? +winMap[d].toFixed(4) : null),
      symbol: 'none', smooth: 0.1, lineStyle: { width: 2 }, connectNulls: true,
    };
  });
  updateChart('chart-rolling-lines', {
    tooltip: { trigger: 'axis' },
    legend: { data: series.map(s => s.name), textStyle: { color: '#8b949e', fontSize: 10 }, top: 0 },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 10 }, boundaryGap: false },
    yAxis: { type: 'value', name: '滚动IC', axisLabel: { color: '#8b949e' }, splitLine: { lineStyle: { color: '#21262d' } } },
    series,
    dataZoom: [DZ_INSIDE, { type: 'slider', height: 20, bottom: 4 }],
    grid: { left: 60, right: 20, top: 40, bottom: 40 },
  });
}

async function loadRollingResult() {
  try {
    const data = await fetchJson(API + '/api/ic_rolling');
    if (!data || !data.results) return;
    drawRollingKpi(data);
    drawRollingTable(data.results);
    drawRollingHeatmap(data.results, data.windows_data || {});
    drawRollingLines(data.results, data.windows_data || {});
  } catch (e) {
    console.error('loadRollingResult:', e);
  }
}

function rollingRun() {
  initWs();
  const logEl = document.getElementById('log-ic_rolling');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('ic_rolling', 0);
  setStatus('ic_rolling', 'running');
  const btn = document.getElementById('rollingRunBtn');
  if (btn) btn.disabled = true;
  const args = [];
  const win = document.getElementById('rolling-arg-window')?.value;
  const fwd = document.getElementById('rolling-arg-forward')?.value;
  if (win) args.push('--window', win);
  if (fwd) args.push('--forward', fwd);
  window._pendingTaskName = 'ic_rolling';
  const payload = JSON.stringify({ action: 'start', task: 'ic_rolling', args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

// ── 因子缓存管理 ──────────────────────────────────────────────────────────

const CACHE_SOURCES = ['nav','tsfresh','policy','heat','momentum','market'];

async function loadCacheStatus() {
  const el = document.getElementById('cacheStatus');
  if (!el) return;
  const d = await fetchJson(API + '/api/factor_cache/info');
  if (!d || d.error) { el.textContent = ''; return; }
  el.textContent = `${d.n_factors}因子 ${d.n_dates}截面 更新于${d.built_at_str || '-'}`;
}

function openCacheModal() {
  if (document.getElementById('cacheModal')) return;
  const overlay = document.createElement('div');
  overlay.id = 'cacheModal';
  overlay.className = 'modal-overlay';
  overlay.innerHTML = `<div class="modal-box">
    <h4>构建因子缓存</h4>
    <div style="margin-bottom:10px">
      <label><input type="checkbox" id="cacheSrcAll" checked onchange="document.querySelectorAll('.cacheSrc').forEach(c=>c.checked=this.checked)"> 全选</label>
      ${CACHE_SOURCES.map(s=>`<label><input type="checkbox" class="cacheSrc" value="${s}" checked> ${s}</label>`).join('')}
    </div>
    <div style="margin-bottom:10px">
      <label>基金数量 <input type="number" id="cacheMaxFunds" value="100" min="1"></label>
    </div>
    <div id="cacheBuildMsg" style="font-size:12px;color:var(--accent);min-height:18px"></div>
    <div class="modal-actions">
      <button class="btn" onclick="closeCacheModal()">关闭</button>
      <button class="btn btn-run" id="cacheBuildBtn" onclick="startCacheBuild()">开始构建</button>
    </div>
  </div>`;
  overlay.addEventListener('click', e => { if (e.target === overlay) closeCacheModal(); });
  document.body.appendChild(overlay);
  const onEsc = e => { if (e.key === 'Escape') { closeCacheModal(); document.removeEventListener('keydown', onEsc); } };
  document.addEventListener('keydown', onEsc);
}

function closeCacheModal() {
  document.getElementById('cacheModal')?.remove();
}

async function startCacheBuild() {
  const sources = [...document.querySelectorAll('.cacheSrc:checked')].map(c => c.value);
  if (!sources.length) return;
  const maxFunds = parseInt(document.getElementById('cacheMaxFunds').value) || 100;
  const btn = document.getElementById('cacheBuildBtn');
  const msg = document.getElementById('cacheBuildMsg');
  btn.disabled = true; btn.textContent = '构建中...';
  msg.textContent = '正在构建，请稍候...';
  try {
    const r = await fetch(API + '/api/factor_cache/build', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ max_funds: maxFunds, sources })
    });
    const d = await r.json();
    if (!d.ok) { msg.textContent = '构建失败: ' + (d.error || '未知错误'); btn.disabled = false; btn.textContent = '开始构建'; return; }
    // 轮询进度
    const poll = setInterval(async () => {
      try {
        const p = await fetchJson(API + '/api/factor_cache/build_progress');
        if (p) { msg.textContent = p.msg || '构建中...'; }
        if (p && (p.status === 'done' || p.status === 'error')) {
          clearInterval(poll);
          btn.disabled = false; btn.textContent = '开始构建';
          if (p.status === 'done') loadCacheStatus();
        }
      } catch { clearInterval(poll); btn.disabled = false; btn.textContent = '开始构建'; }
    }, 1500);
  } catch { msg.textContent = '请求失败'; btn.disabled = false; btn.textContent = '开始构建'; }
}

async function clearCache() {
  if (!confirm('确认清空因子缓存?')) return;
  try {
    const r = await fetch(API + '/api/factor_cache/clear', { method: 'POST', headers: {'Content-Type':'application/json'} });
    const d = await r.json();
    if (d.ok) { document.getElementById('cacheStatus').textContent = '缓存已清空'; }
  } catch { document.getElementById('cacheStatus').textContent = '请求失败'; }
}

// ── 组合验证 / 交易流水（只读研究展示） ─────────────────────────────────────

function numValue(v) {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function tradeActionClass(action) {
  const s = String(action || '').toLowerCase();
  if (s.includes('buy') || s.includes('买')) return 'pos';
  if (s.includes('sell') || s.includes('卖')) return 'neg';
  return '';
}

async function loadPortfolioValidation() {
  const status = document.getElementById('portfolioValidationStatus');
  if (status) status.textContent = '加载中...';
  const [tradesData, navData] = await Promise.all([
    fetchJson(API + '/api/trades'),
    fetchJson(API + '/api/portfolio_nav'),
  ]);
  if (!tradesData && !navData) {
    if (status) status.textContent = '接口请求失败';
    drawPortfolioTrades([]);
    drawPortfolioNav([]);
    drawPortfolioKpi([], []);
    return;
  }
  const trades = tradesData?.items || [];
  const navRows = navData?.data || [];
  if (status) status.textContent = `交易 ${tradesData?.count ?? trades.length} 笔 / 净值 ${navData?.count ?? navRows.length} 日`;
  drawPortfolioKpi(trades, navRows);
  drawPortfolioNav(navRows);
  drawPortfolioTrades(trades);
}

function drawPortfolioKpi(trades, rows) {
  const el = document.getElementById('portfolioKpi');
  if (!el) return;
  const series = (rows || []).map(r => ({
    date: r.date || r.trade_date || '',
    value: numValue(r.portfolio_value ?? r.nav ?? r.value),
  })).filter(r => r.date && r.value != null);
  const last = series[series.length - 1];
  const base = series[0]?.value;
  const latestNorm = last && base ? last.value / base : null;
  el.innerHTML = [
    { label: '净值日数', value: series.length },
    { label: '交易笔数', value: trades.length },
    { label: '最新日期', value: last?.date || '-' },
    { label: '最新归一化', value: latestNorm == null ? '-' : fmt(latestNorm, 4) },
    { label: '验证口径', value: 'research-only' },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value">${k.value}</div></div>`).join('');
}

function drawPortfolioNav(rows) {
  const points = (rows || []).map(r => ({
    date: r.date || r.trade_date || '',
    value: numValue(r.portfolio_value ?? r.nav ?? r.value),
  })).filter(r => r.date && r.value != null);
  if (!points.length) {
    updateChart('chartPortfolioNav', {
      title: { text: '无组合净值数据', left: 'center', top: 'middle', textStyle: { color: '#8b949e', fontSize: 14 } },
    });
    return;
  }
  const dates = points.map(p => p.date);
  const values = points.map(p => p.value);
  const base = values[0] || 1;
  const normalized = values.map(v => v / base);
  const ds = downsample(dates, normalized, 500);
  updateChart('chartPortfolioNav', {
    title: { text: '只读验证: unit_nav_unadjusted_research_only', textStyle: { color: '#8b949e', fontSize: 12 }, left: 60, top: 0 },
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.name}: ${p.value}`).join('<br/>') },
    legend: { data: ['组合净值(归一化, research-only)'], textStyle: { color: '#8b949e' }, top: 18 },
    xAxis: { type: 'category', data: ds.dates, axisLabel: { color: '#8b949e', fontSize: 10 } },
    yAxis: { type: 'value', name: '归一化', axisLabel: { color: '#8b949e' }, scale: true },
    series: [{
      name: '组合净值(归一化, research-only)',
      type: 'line',
      showSymbol: false,
      lineStyle: { width: 2, color: '#58a6ff' },
      areaStyle: { color: 'rgba(88,166,255,0.08)' },
      data: ds.values.map(v => +v.toFixed(4)),
    }],
    grid: { left: 60, right: 20, top: 52, bottom: 30 },
    dataZoom: [DZ_INSIDE],
  });
}

function drawPortfolioTrades(trades) {
  const tbody = document.querySelector('#portfolioTrades tbody');
  if (!tbody) return;
  const count = document.getElementById('portfolioTradeCount');
  if (count) count.textContent = `(${trades.length} 笔)`;
  if (!trades.length) {
    tbody.innerHTML = '<tr><td colspan="9" style="color:var(--text2)">无交易流水</td></tr>';
    return;
  }
  tbody.innerHTML = trades.map(t => {
    const action = t.action || '-';
    return `<tr>
      <td>${htmlEscape(t.date || '-')}</td>
      <td>${htmlEscape(t.code || '-')}</td>
      <td>${htmlEscape(t.fund_name || '')}</td>
      <td class="${tradeActionClass(action)}">${htmlEscape(action)}</td>
      <td>${fmt(t.amount, 2)}</td>
      <td>${fmt(t.shares, 4)}</td>
      <td>${fmt(t.nav, 4)}</td>
      <td>${fmt(t.cost, 2)}</td>
      <td style="font-size:11px;color:var(--text2)">${htmlEscape(t.reason || '')}</td>
    </tr>`;
  }).join('');
}

// ── 策略对比 ────────────────────────────────────────────────────────────────

async function runCompare() {
  const fund = document.getElementById('cmp-fund').value.trim();
  if (!fund) { alert('请输入基金代码'); return; }
  const status = document.getElementById('cmp-status');
  const btn = document.getElementById('btnCompareRun');
  const cred = document.getElementById('cmpCred');
  status.textContent = '回测中...';
  if (btn && btn.dataset.gateLocked !== '1') btn.disabled = true;
  const body = {
    fund_code: fund,
    start: document.getElementById('cmp-start').value,
    end: document.getElementById('cmp-end').value,
  };
  try {
    const res = await apiRequest(API + '/api/backtest/compare', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.blocked || isBlockedPayload(res.data)) {
      status.textContent = formatBlockedMessage(res.data, 'backtest_compare');
      if (cred) renderCredibilityBanner(cred, res.data || {}, { allowRaw: true });
      return;
    }
    if (!res.ok) {
      status.textContent = '错误: ' + (res.data?.error || ('HTTP ' + res.status));
      return;
    }
    const d = res.data || {};
    if (d.error) { status.textContent = '错误: ' + d.error; return; }
    status.textContent = '完成';
    if (cred) renderCredibilityBanner(cred, d, { allowRaw: true });
    drawCompareKpi(d.strategy_a, d.strategy_b);
    drawCompareNav(d);
    drawCompareTrades('cmpTradesA', d.strategy_a.trades || []);
    drawCompareTrades('cmpTradesB', d.strategy_b.trades || []);
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
  } finally {
    restoreScopedButton('btnCompareRun');
  }
}

function drawCompareKpi(a, b) {
  const ma = a.metrics || {}, mb = b.metrics || {};
  const items = [
    { label: 'A 总收益', value: pct(ma.total_return), cls: cls(ma.total_return) },
    { label: 'B 总收益', value: pct(mb.total_return), cls: cls(mb.total_return) },
    { label: 'A Sharpe', value: fmt(ma.sharpe, 2) },
    { label: 'B Sharpe', value: fmt(mb.sharpe, 2) },
    { label: 'A 最大回撤', value: pct(ma.max_drawdown), cls: 'neg' },
    { label: 'B 最大回撤', value: pct(mb.max_drawdown), cls: 'neg' },
    { label: 'A 交易次数', value: ma.trade_count || 0 },
    { label: 'B 交易次数', value: mb.trade_count || 0 },
  ];
  document.getElementById('cmpKpi').innerHTML = items.map(k =>
    `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`
  ).join('');
}

function drawCompareNav(d) {
  const a = d.strategy_a, b = d.strategy_b;
  const allDates = [...new Set([...(a.dates || []), ...(b.dates || [])])].sort();
  const aMap = Object.fromEntries((a.dates || []).map((dt, i) => [dt, a.nav[i]]));
  const bMap = Object.fromEntries((b.dates || []).map((dt, i) => [dt, b.nav[i]]));
  const aNav0 = a.nav && a.nav[0] ? a.nav[0] : 1;
  const bNav0 = b.nav && b.nav[0] ? b.nav[0] : 1;
  const ds = downsample(allDates, allDates.map(() => 0), 400);
  const sampledDates = ds.dates;
  updateChart('chartCompareNav', {
    tooltip: { trigger: 'axis' },
    legend: { data: [d.strategy_a.name || 'A', d.strategy_b.name || 'B'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: sampledDates, axisLabel: { color: '#8b949e', fontSize: 10 } },
    yAxis: { type: 'value', name: '归一化NAV', axisLabel: { color: '#8b949e' }, scale: true },
    series: [
      { name: d.strategy_a.name || 'A', type: 'line', showSymbol: false, lineStyle: { width: 2 }, data: sampledDates.map(dt => aMap[dt] != null ? +(aMap[dt] / aNav0).toFixed(4) : null) },
      { name: d.strategy_b.name || 'B', type: 'line', showSymbol: false, lineStyle: { width: 2 }, data: sampledDates.map(dt => bMap[dt] != null ? +(bMap[dt] / bNav0).toFixed(4) : null) },
    ],
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
    dataZoom: [DZ_INSIDE],
  });
}

function drawCompareTrades(tableId, trades) {
  const tbody = document.querySelector('#' + tableId + ' tbody');
  if (!tbody) return;
  tbody.innerHTML = trades.map(t =>
    `<tr><td>${htmlEscape(t.date)}</td><td>${htmlEscape(t.action)}</td><td>${fmt(t.amount, 0)}</td><td style="font-size:11px;color:var(--text2)">${htmlEscape(t.reason || '')}</td></tr>`
  ).join('');
}

// ── 因子评价（alphalens风格） ───────────────────────────────────────────────

async function loadFactorEvalResults() {
  try {
    const d = await fetchJson(API + '/api/ic/eval_results');
    if (!d || !d.ok || !d.results) return;
    const mode = d.mode || window._evalMode || 'full';
    if (mode === 'full' || mode === 'multi_period') {
      if (d.results) renderMultiPeriodIC(d.results, d.periods || [1,5,20]);
    }
    if (mode === 'full' || mode === 'quantile') {
      if (d.results) renderQuantileReturns(d.results, d.quantiles || 5);
    }
    if (mode === 'full' || mode === 'group') {
      if (d.results) renderGroupIC(d.results, d.groups || []);
    }
    const prog = document.getElementById('evalProgress');
    if (prog) prog.textContent = `${d.n_factors || 0} 因子, 缓存=${d.using_cache}`;
  } catch (e) { console.error('loadFactorEvalResults:', e); }
}

async function runFactorEval() {
  initWs();
  const mode = document.getElementById('evalMode').value;
  const periods = document.getElementById('evalPeriods').value;
  const quantiles = parseInt(document.getElementById('evalQuantiles').value) || 5;
  const prog = document.getElementById('evalProgress');

  if (!periods) { prog.textContent = '请输入前瞻期'; return; }

  const logEl = document.getElementById('log-factor_eval');
  if (logEl) { logEl.innerHTML = ''; logEl.style.display = 'none'; }
  updateProgress('factor_eval', 0);
  setStatus('factor_eval', 'running');

  // 隐藏所有结果卡片
  document.getElementById('evalMultiPeriodCard').style.display = 'none';
  document.getElementById('evalQuantileCard').style.display = 'none';
  document.getElementById('evalGroupCard').style.display = 'none';

  const btn = document.getElementById('evalRunBtn');
  if (btn) btn.disabled = true;
  prog.textContent = '已启动，WebSocket 推送进度...';

  const args = ['--mode', mode, '--periods', periods, '--quantiles', String(quantiles)];
  window._pendingTaskName = 'factor_eval';
  window._evalMode = mode;
  const payload = JSON.stringify({ action: 'start', task: 'factor_eval', args });
  if (ws && ws.readyState === WebSocket.OPEN) { ws.send(payload); } else { initWs(); ws._pendingMsg = payload; }
}

async function fetchJson2(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return r.json();
}

function renderMultiPeriodIC(results, periods) {
  const card = document.getElementById('evalMultiPeriodCard');
  card.style.display = '';
  const tbody = document.querySelector('#evalMpTable tbody');
  const rows = [];

  for (const [fname, data] of Object.entries(results)) {
    if (!data) continue;
    const vals = periods.map(p => data[p] || {});
    rows.push({
      name: fname,
      ics: vals.map(v => v.mean_ic || 0),
      sigs: vals.map(v => v.significant || ''),
    });
  }

  rows.sort((a, b) => Math.abs(b.ics[0]) - Math.abs(a.ics[0]));
  document.getElementById('evalMpCount').textContent = `(${rows.length})`;

  tbody.innerHTML = rows.map(r =>
    `<tr><td>${r.name}</td>${r.ics.map((v, i) =>
      `<td class="${v >= 0 ? 'pos' : 'neg'}">${(v >= 0 ? '+' : '') + v.toFixed(4)}</td>`
    ).join('')}${r.sigs.map(s =>
      `<td style="text-align:center">${s ? '<span style="color:#f85149">' + s + '</span>' : '-'}</td>`
    ).join('')}</tr>`
  ).join('');

  // 柱状图：每个period一个bar
  const top = rows.slice(0, 20);
  updateChart('chart-mp-bar', {
    tooltip: { trigger: 'axis' },
    legend: { data: periods.map(p => p + 'D') },
    xAxis: { type: 'category', data: top.map(r => r.name), axisLabel: { rotate: 45, fontSize: 10 } },
    yAxis: { type: 'value', name: 'IC' },
    series: periods.map((p, i) => ({
      name: p + 'D', type: 'bar',
      data: top.map(r => r.ics[i] != null ? +r.ics[i].toFixed(4) : 0),
    })),
    grid: { left: 60, right: 20, top: 40, bottom: 80 },
  });
}

function renderQuantileReturns(results, quantiles) {
  const card = document.getElementById('evalQuantileCard');
  card.style.display = '';
  const tbody = document.querySelector('#evalQrTable tbody');
  const rows = [];

  for (const [fname, data] of Object.entries(results)) {
    if (!data || !data.mean_by_quantile) continue;
    const qr = data.mean_by_quantile;
    const qVals = [];
    for (let q = 1; q <= quantiles; q++) qVals.push(qr[q] || 0);
    rows.push({
      name: fname,
      qVals,
      longShort: data.long_short || 0,
      monotonicity: data.monotonicity || 0,
      nPeriods: data.n_periods || 0,
    });
  }

  rows.sort((a, b) => Math.abs(b.longShort) - Math.abs(a.longShort));
  document.getElementById('evalQrCount').textContent = `(${rows.length})`;

  tbody.innerHTML = rows.map(r =>
    `<tr><td>${r.name}</td>${r.qVals.map(v =>
      `<td class="${v >= 0 ? 'pos' : 'neg'}">${pct(v)}</td>`
    ).join('')}<td class="${r.longShort >= 0 ? 'pos' : 'neg'}">${pct(r.longShort)}</td><td>${fmt(r.monotonicity, 2)}</td><td>${r.nPeriods}</td></tr>`
  ).join('');

  // Top因子分位柱状图
  const top = rows.slice(0, 10);
  const qNames = [];
  for (let q = 1; q <= quantiles; q++) qNames.push('Q' + q);
  updateChart('chart-qr-bar', {
    tooltip: { trigger: 'axis' },
    legend: { data: top.map(r => r.name.slice(0, 20)) },
    xAxis: { type: 'category', data: qNames },
    yAxis: { type: 'value', name: '收益率', axisLabel: { formatter: v => (v * 100).toFixed(1) + '%' } },
    series: top.map(r => ({
      name: r.name.slice(0, 20), type: 'bar',
      data: r.qVals.map(v => +v.toFixed(6)),
    })),
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
  });

  // 多空收益分布
  const lsSorted = [...rows].sort((a, b) => b.longShort - a.longShort).slice(0, 30);
  updateChart('chart-qr-ls', {
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: lsSorted.map(r => r.name), axisLabel: { rotate: 45, fontSize: 10 } },
    yAxis: { type: 'value', name: '多空收益', axisLabel: { formatter: v => (v * 100).toFixed(1) + '%' } },
    series: [{ type: 'bar', data: lsSorted.map(r => ({ value: +r.longShort.toFixed(6), itemStyle: { color: r.longShort >= 0 ? '#3fb950' : '#f85149' } })) }],
    grid: { left: 60, right: 20, top: 20, bottom: 80 },
  });
}

function renderGroupIC(results, groups) {
  const card = document.getElementById('evalGroupCard');
  card.style.display = '';
  const tbody = document.querySelector('#evalGiTable tbody');
  const rows = [];

  // 收集所有组名
  const allGroups = new Set(groups);
  for (const data of Object.values(results)) {
    if (data) Object.keys(data).forEach(g => allGroups.add(g));
  }
  const gList = [...allGroups].sort();

  for (const [fname, data] of Object.entries(results)) {
    if (!data) continue;
    rows.push({ name: fname, groupIcs: gList.map(g => data[g]?.mean_ic || 0) });
  }

  rows.sort((a, b) => {
    const amax = Math.max(...a.groupIcs.map(Math.abs));
    const bmax = Math.max(...b.groupIcs.map(Math.abs));
    return bmax - amax;
  });
  document.getElementById('evalGiCount').textContent = `(${rows.length})`;

  tbody.innerHTML = rows.map(r =>
    `<tr><td>${r.name}</td><td>${r.groupIcs.map((v, i) =>
      `<span style="margin-right:8px"><b>${gList[i]}</b>: <span class="${v >= 0 ? 'pos' : 'neg'}">${(v >= 0 ? '+' : '') + v.toFixed(4)}</span></span>`
    ).join('')}</td></tr>`
  ).join('');

  // 热力图
  const hmData = [];
  const top = rows.slice(0, 30);
  top.forEach((r, yi) => {
    r.groupIcs.forEach((v, xi) => {
      hmData.push([xi, yi, +v.toFixed(4)]);
    });
  });

  updateChart('chart-gi-heatmap', {
    tooltip: { formatter: p => `${top[p.data[1]].name} / ${gList[p.data[0]]}<br>IC: ${p.data[2]}` },
    xAxis: { type: 'category', data: gList },
    yAxis: { type: 'category', data: top.map(r => r.name), axisLabel: { fontSize: 10 } },
    visualMap: { min: -0.1, max: 0.1, calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
      inRange: { color: ['#f85149', '#161b22', '#3fb950'] } },
    series: [{ type: 'heatmap', data: hmData, label: { show: true, fontSize: 10, formatter: p => p.data[2].toFixed(3) } }],
    grid: { left: 120, right: 20, top: 10, bottom: 60 },
  });
}

// ── 政策五维雷达图 ─────────────────────────────────────────────────────────

const POLICY_DIMS = [
  { key: 'policy_fund_scale', label: '资金规模' },
  { key: 'policy_landing_speed', label: '落地速度' },
  { key: 'policy_duration', label: '持续时间' },
  { key: 'policy_certainty', label: '确定性' },
  { key: 'policy_surprise', label: '意外程度' },
];

async function loadPolicyRadar() {
  try {
    const rangeSel = document.getElementById('radarTrendRange');
    const days = rangeSel ? parseInt(rangeSel.value) || 90 : 90;
    const d = await fetchJson(API + '/api/daily_factor_range?start=' + dateOffset(days) + '&end=' + todayStr());
    if (!d || !d.data) return;

    const items = d.data.filter(it => POLICY_DIMS.some(dim => (it[dim.key] || 0) > 0));
    if (!items.length) return;

    // 最近有数据的一天做雷达图
    const latest = items[items.length - 1];
    drawPolicyRadar(latest);
    drawPolicyRadarTrend(items);
  } catch (e) { console.error('loadPolicyRadar:', e); }
}

function dateOffset(days) {
  const d = new Date(); d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}
function todayStr() { return new Date().toISOString().slice(0, 10); }

function drawPolicyRadar(item) {
  const dateEl = document.getElementById('policyRadarDate');
  if (dateEl) dateEl.textContent = item.date || '';
  // 读当天详细数据（含维度分数）
  fetchJson(API + '/api/daily_factor/' + item.date).then(detail => {
    if (!detail) return;
    const values = POLICY_DIMS.map(dim => detail[dim.key] || 0);
    updateChart('chartPolicyRadar', {
      tooltip: {},
      radar: {
        indicator: POLICY_DIMS.map(dim => ({ name: dim.label, max: 10 })),
        shape: 'polygon',
        axisName: { color: '#c9d1d9' },
        splitArea: { areaStyle: { color: ['rgba(88,166,255,.05)', 'rgba(88,166,255,.1)'] } },
        splitLine: { lineStyle: { color: '#30363d' } },
        axisLine: { lineStyle: { color: '#30363d' } },
      },
      series: [{
        type: 'radar',
        data: [{
          value: values,
          name: '五维评分',
          areaStyle: { color: 'rgba(88,166,255,.25)' },
          lineStyle: { color: '#58a6ff' },
          itemStyle: { color: '#58a6ff' },
        }],
        label: { show: true, color: '#c9d1d9', fontSize: 12, formatter: p => p.value },
      }],
    });
  }).catch(e => console.error('drawPolicyRadar:', e));
}

function drawPolicyRadarTrend(items) {
  const dates = items.map(it => it.date);
  updateChart('chartPolicyRadarTrend', {
    tooltip: { trigger: 'axis' },
    legend: { data: POLICY_DIMS.map(d => d.label), textStyle: { color: '#8b949e' }, bottom: 0 },
    xAxis: { type: 'category', data: dates, axisLabel: { color: '#8b949e', fontSize: 10, rotate: 30 } },
    yAxis: { type: 'value', name: '评分', axisLabel: { color: '#8b949e' } },
    series: POLICY_DIMS.map((dim, i) => ({
      name: dim.label, type: 'line', stack: 'total', areaStyle: { opacity: 0.3 },
      data: items.map(it => it[dim.key] || 0),
      lineStyle: { width: 1 },
    })),
    dataZoom: [DZ_INSIDE],
    grid: { left: 50, right: 20, top: 20, bottom: 60 },
  });
}

document.getElementById('radarTrendRange')?.addEventListener('change', loadPolicyRadar);

// ── 因子详情弹窗 ──────────────────────────────────────────────────────────

async function showFactorDetail(factorName) {
  const modal = document.getElementById('factorDetailModal');
  if (!modal) return;
  modal.style.display = 'flex';
  document.getElementById('factorDetailTitle').textContent = factorName;
  document.getElementById('factorDetailMeta').innerHTML = '加载中...';
  updateChart('chartFactorDetailIc', {});

  try {
    const d = await fetchJson(API + '/api/ic/detail?factor=' + encodeURIComponent(factorName));
    if (!d || d.error) {
      document.getElementById('factorDetailMeta').innerHTML = `<span style="color:var(--red)">${d?.error || '加载失败'}</span>`;
      return;
    }
    const baseMeta = [
      `<b>来源:</b> ${d.source || '-'}`,
      `<b>方向:</b> ${d.direction > 0 ? '&#x25B2;' : '&#x25BC;'}`,
      `<b>ICIR:</b> ${fmt(d.spearman_icir, 2)}`,
      `<b>Pearson IC:</b> ${fmt(d.pearson_ic)}`,
      `<b>IC正率:</b> ${pct(d.spearman_pos_pct)}`,
      `<b>期数:</b> ${d.n_periods || '-'}`,
    ].join('&nbsp;&nbsp;|&nbsp;&nbsp;');
    const icSourceName = String(d.ic_source || '').split(/[\\/]/).pop();
    const oosSourceName = String(d.oos_source || '').split(/[\\/]/).pop();
    document.getElementById('factorDetailMeta').innerHTML = baseMeta +
      '<br>' + [
        `<b>OOS IC:</b> ${fmt(d.wf_oos_ic)}`,
        `<b>OOS ICIR:</b> ${fmt(d.wf_oos_icir, 2)}`,
        `<b>OOS 衰减:</b> ${fmt(d.wf_oos_decay, 2)}`,
        `<b>OOS 月数:</b> ${d.oos_months || '-'}`,
        `<b>生命周期:</b> ${d.lifecycle || '-'}`,
        `<b>OOS 状态:</b> ${d.oos_validation_status || '-'}`,
        `<b>生产者:</b> ${d.producer || '-'}`,
        `<b>IC 源:</b> ${icSourceName || '-'}`,
        `<b>OOS 源:</b> ${oosSourceName || '-'}`,
      ].join('&nbsp;&nbsp;|&nbsp;&nbsp;');

    // 多方法 IC 对比柱状图
    const icMethods = d.ic_methods || {};
    const methodNames = Object.keys(icMethods);
    if (methodNames.length) {
      updateChart('chartFactorDetailIc', {
        tooltip: { trigger: 'axis' },
        legend: { data: ['IC', 'ICIR'], textStyle: { color: '#8b949e' }, bottom: 0 },
        xAxis: { type: 'category', data: methodNames, axisLabel: { color: '#8b949e' } },
        yAxis: { type: 'value', axisLabel: { color: '#8b949e' } },
        series: [
          { name: 'IC', type: 'bar', data: methodNames.map(m => ({ value: +(icMethods[m].ic || 0).toFixed(4), itemStyle: { color: '#58a6ff' } })) },
          { name: 'ICIR', type: 'bar', data: methodNames.map(m => ({ value: +(icMethods[m].icir || 0).toFixed(4), itemStyle: { color: '#3fb950' } })) },
        ],
        grid: { left: 50, right: 20, top: 20, bottom: 40 },
      });
    }
  } catch (e) {
    document.getElementById('factorDetailMeta').innerHTML = `<span style="color:var(--red)">请求失败: ${e.message}</span>`;
  }
}

// 事件委托：点击因子名弹出详情
document.querySelector('#icTestResultTable tbody')?.addEventListener('click', e => {
  const td = e.target.closest('.factor-name-click');
  if (td) showFactorDetail(td.dataset.factor);
});
document.querySelector('#factorTable tbody')?.addEventListener('click', e => {
  const td = e.target.closest('td[data-factor]');
  if (td) showFactorDetail(td.dataset.factor);
});

// ── 相关性矩阵热力图 ──────────────────────────────────────────────────────

async function loadCorrelationMatrix() {
  const card = document.getElementById('corrMatrixCard');
  if (!card) return;
  card.style.display = '';
  const infoEl = document.getElementById('corrMatrixInfo');
  if (infoEl) infoEl.textContent = '加载中...';

  try {
    const d = await fetchJson(API + '/api/factor/correlation?max_factors=50');
    if (!d || d.error) {
      if (infoEl) infoEl.textContent = d?.error || '加载失败';
      return;
    }
    const { factors, matrix } = d;
    if (infoEl) infoEl.textContent = `(${factors.length} 因子)`;

    const hmData = [];
    for (let i = 0; i < factors.length; i++) {
      for (let j = 0; j < factors.length; j++) {
        const v = matrix[i][j];
        if (v !== null || i === j) hmData.push([j, i, v]);
      }
    }

    const shortNames = factors.map(f => f.length > 16 ? f.slice(0, 14) + '..' : f);
    updateChart('chartCorrMatrix', {
      tooltip: { formatter: p => `${factors[p.data[1]]} × ${factors[p.data[0]]}<br>相关系数: ${p.data[2]}` },
      xAxis: { type: 'category', data: shortNames, axisLabel: { rotate: 90, fontSize: 9, color: '#8b949e' } },
      yAxis: { type: 'category', data: shortNames, axisLabel: { fontSize: 9, color: '#8b949e' } },
      visualMap: {
        min: -1, max: 1, calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
        inRange: { color: ['#f85149', '#161b22', '#3fb950'] },
        textStyle: { color: '#8b949e' },
      },
      series: [{
        type: 'heatmap', data: hmData,
        label: { show: factors.length <= 30, fontSize: 8, formatter: p => p.data[2].toFixed(2) },
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.5)' } },
      }],
      grid: { left: 120, right: 20, top: 10, bottom: 120 },
    });
  } catch (e) {
    if (infoEl) infoEl.textContent = '请求失败';
  }
}

async function refreshCorrelationCache() {
  const btn = document.getElementById('btnCorrRefresh');
  const logEl = document.getElementById('corrBuildLog');
  const infoEl = document.getElementById('corrMatrixInfo');
  if (!btn || !logEl) return;

  btn.disabled = true;
  btn.textContent = '构建中...';
  logEl.style.display = '';
  logEl.innerHTML = '<div style="color:var(--accent)">启动缓存构建...</div>';

  try {
    // 启动构建
    const res = await fetch(API + '/api/factor_cache/build', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({max_funds: 100}),
    });
    const data = await res.json();
    if (!data.ok) {
      logEl.innerHTML += `<div style="color:var(--red)">启动失败: ${data.error}</div>`;
      btn.disabled = false;
      btn.textContent = '刷新缓存';
      return;
    }

    // 轮询进度
    const poll = setInterval(async () => {
      try {
        const prog = await fetchJson(API + '/api/factor_cache/build_progress');
        if (!prog) return;

        // 显示日志
        if (prog.lines && prog.lines.length > 0) {
          logEl.innerHTML = prog.lines.map(l => `<div>${l}</div>`).join('');
          logEl.scrollTop = logEl.scrollHeight;
        }

        if (prog.status === 'done') {
          clearInterval(poll);
          logEl.innerHTML += `<div style="color:var(--green);margin-top:4px">✓ 构建完成，重新计算相关矩阵...</div>`;
          btn.textContent = '完成';
          btn.disabled = false;
          // 重载相关矩阵
          await loadCorrelationMatrix();
          setTimeout(() => { logEl.style.display = 'none'; }, 3000);
        } else if (prog.status === 'error') {
          clearInterval(poll);
          logEl.innerHTML += `<div style="color:var(--red)">✗ ${prog.msg}</div>`;
          btn.disabled = false;
          btn.textContent = '刷新缓存';
        }
      } catch (e) {
        // 继续轮询
      }
    }, 1500);

  } catch (e) {
    logEl.innerHTML += `<div style="color:var(--red)">请求失败: ${e.message}</div>`;
    btn.disabled = false;
    btn.textContent = '刷新缓存';
  }
}

// ── 因子组合 ──────────────────────────────────────────────────────────────

let combineFactors = {};  // {name: {ic, source}}

async function loadCombineFactors() {
  const d = await fetchJson(API + '/api/ic?source=all');
  if (!d) return;
  const results = d.results || {};
  combineFactors = {};
  for (const [name, v] of Object.entries(results)) {
    combineFactors[name] = {
      ic: v.spearman_ic || v.mean_ic || 0,
      source: v.source || '-',
    };
  }
  renderCombineFactorTable();
}

function renderCombineFactorTable() {
  const tbody = document.querySelector('#combineFactorTable tbody');
  if (!tbody) return;
  const entries = Object.entries(combineFactors).sort((a, b) => Math.abs(b[1].ic) - Math.abs(a[1].ic));
  tbody.innerHTML = entries.map(([name, f]) => {
    const checked = window._combineSelected?.has(name) ? 'checked' : '';
    return `<tr>
      <td><input type="checkbox" data-cfactor="${name}" ${checked}></td>
      <td title="${name}">${name.length > 30 ? name.slice(0, 28) + '..' : name}</td>
      <td class="${cls(f.ic)}">${fmt(f.ic)}</td>
      <td>${f.source}</td>
    </tr>`;
  }).join('');
}

window._combineSelected = new Set();

document.querySelector('#combineFactorTable tbody')?.addEventListener('change', e => {
  if (e.target.type !== 'checkbox') return;
  const name = e.target.dataset.cfactor;
  if (!name) return;
  if (e.target.checked) window._combineSelected.add(name); else window._combineSelected.delete(name);
});

document.getElementById('combineSelectAll')?.addEventListener('change', function () {
  const boxes = document.querySelectorAll('#combineFactorTable tbody input[type=checkbox]');
  boxes.forEach(cb => {
    cb.checked = this.checked;
    const name = cb.dataset.cfactor;
    if (name) { if (this.checked) window._combineSelected.add(name); else window._combineSelected.delete(name); }
  });
});

function combineSelectDefault() {
  window._combineSelected = new Set();
  for (const [name, f] of Object.entries(combineFactors)) {
    if (Math.abs(f.ic) > 0.03) window._combineSelected.add(name);
  }
  renderCombineFactorTable();
}
function combineSelectAll() {
  window._combineSelected = new Set(Object.keys(combineFactors));
  renderCombineFactorTable();
}
function combineClearAll() {
  window._combineSelected = new Set();
  renderCombineFactorTable();
}

async function runCombine() {
  const names = [...window._combineSelected];
  if (names.length < 2) {
    document.getElementById('combineStatus').textContent = '请至少选择2个因子';
    return;
  }
  const btn = document.getElementById('combineBtn');
  const statusEl = document.getElementById('combineStatus');
  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = '计算中...';

  const method = document.getElementById('combineMethod')?.value || 'equal';
  try {
    const d = await fetchJson2(API + '/api/factor/combine', { factor_names: names, method });
    if (!d || !d.ok) {
      if (statusEl) statusEl.textContent = d.error || '组合失败';
      if (btn) btn.disabled = false;
      return;
    }
    if (statusEl) statusEl.textContent = `${d.method} | ${d.factors.length} 因子 | ${d.n_periods} 期`;
    renderCombineResult(d);
  } catch (e) {
    if (statusEl) statusEl.textContent = '请求失败: ' + e.message;
  }
  if (btn) btn.disabled = false;
}

function renderCombineResult(d) {
  const resultDiv = document.getElementById('combineResult');
  if (resultDiv) resultDiv.style.display = '';

  const kpiEl = document.getElementById('combineKpi');
  if (kpiEl) {
    kpiEl.innerHTML = [
      { label: '组合IC', value: fmt(d.mean_ic), cls: cls(d.mean_ic) },
      { label: 'ICIR', value: fmt(d.icir, 2) },
      { label: 'IC正率', value: pct(d.positive_pct) },
      { label: '年化收益', value: pct(d.annual_return), cls: cls(d.annual_return) },
      { label: '最大回撤', value: pct(d.max_drawdown), cls: 'neg' },
    ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
  }

  // 组合IC序列图
  const ics = d.combo_ic_series || [];
  if (ics.length) {
    updateChart('chartCombineIc', {
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: ics.map((_, i) => i + 1), axisLabel: { color: '#8b949e' } },
      yAxis: { type: 'value', name: 'IC', axisLabel: { color: '#8b949e' } },
      series: [
        { type: 'bar', data: ics.map(v => ({ value: +v.toFixed(4), itemStyle: { color: v >= 0 ? '#3fb950' : '#f85149' } })) },
        { type: 'line', data: ics.map(() => d.mean_ic), lineStyle: { color: '#d29922', type: 'dashed' }, symbol: 'none', name: '均值' },
      ],
      grid: { left: 50, right: 20, top: 20, bottom: 30 },
    });
  }
}

// ── 统一回测 ──────────────────────────────────────────────────────────────

async function runUnifiedBt() {
  const status = document.getElementById('ubt-status');
  const btn = document.getElementById('ubtRunBtn');
  const cred = document.getElementById('ubtCred');
  status.textContent = '回测中...';
  if (btn && btn.dataset.gateLocked !== '1') btn.disabled = true;
  const body = {
    mode: document.getElementById('ubt-mode').value,
    start: document.getElementById('ubt-start').value,
    end: document.getElementById('ubt-end').value,
    top_k: parseInt(document.getElementById('ubt-top').value) || 5,
    cost_bps: parseFloat(document.getElementById('ubt-cost').value) || 20,
    min_confidence: parseFloat(document.getElementById('ubt-conf').value) || 0,
  };
  try {
    const res = await apiRequest(API + '/api/backtest/unified', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.blocked || isBlockedPayload(res.data)) {
      status.textContent = formatBlockedMessage(res.data, 'backtest_unified');
      if (cred) renderCredibilityBanner(cred, res.data || {}, { allowRaw: true });
      return;
    }
    const d = res.data;
    if (!res.ok || !d || !d.ok) {
      status.textContent = '错误: ' + ((d && d.error) || ('HTTP ' + res.status));
      return;
    }
    if (!d.months || !d.months.length) { status.textContent = '无结果（日期范围无数据）'; return; }
    status.textContent = '完成 (' + d.summary.n_months + '月)';
    if (cred) renderCredibilityBanner(cred, d, { allowRaw: true });
    drawUnifiedKpi(d.summary);
    drawUnifiedNav(d.months);
    drawUnifiedExcess(d.months);
    renderUnifiedFundTable(d.months);
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
  } finally {
    restoreScopedButton('ubtRunBtn');
  }
}


function drawUnifiedKpi(s) {
  document.getElementById('ubtKpi').innerHTML = [
    { label: '累计收益', value: pct(s.cum_return), cls: cls(s.cum_return) },
    { label: '年化收益', value: pct(s.ann_return), cls: cls(s.ann_return) },
    { label: '基准累计', value: pct(s.benchmark_cum), cls: cls(s.benchmark_cum) },
    { label: '超额累计', value: pct(s.excess_cum), cls: cls(s.excess_cum) },
    { label: '月度胜率', value: pct(s.win_rate) },
    { label: '超额最大回撤', value: pct(s.max_excess_dd), cls: 'neg' },
    { label: '月数', value: s.n_months },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawUnifiedNav(months) {
  const mLabels = months.map(m => m.month);
  const sCum = [], bCum = [];
  let sProd = 1, bProd = 1;
  for (const m of months) {
    sProd *= (1 + m.strategy_return);
    bProd *= (1 + m.benchmark_return);
    sCum.push(+((sProd - 1) * 100).toFixed(2));
    bCum.push(+((bProd - 1) * 100).toFixed(2));
  }
  updateChart('chartUbtNav', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['策略', '基准'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: mLabels, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
    series: [
      { name: '策略', type: 'line', data: sCum, lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'circle', symbolSize: 6 },
      { name: '基准', type: 'line', data: bCum, lineStyle: { color: '#8b949e', width: 1, type: 'dashed' }, symbol: 'diamond', symbolSize: 4 },
    ],
    grid: { left: 50, right: 20, top: 40, bottom: 30 },
  });
}

function drawUnifiedExcess(months) {
  const mLabels = months.map(m => m.month);
  const excess = months.map(m => +((m.excess_return) * 100).toFixed(2));
  updateChart('chartUbtExcess', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    xAxis: { type: 'category', data: mLabels, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '超额%', axisLabel: { color: '#8b949e' } },
    series: [{
      type: 'bar', name: '超额收益', data: excess.map(v => ({
        value: v, itemStyle: { color: v >= 0 ? '#3fb950' : '#f85149' },
      })),
    }],
    grid: { left: 50, right: 20, top: 20, bottom: 30 },
  });
}

function renderUnifiedFundTable(months) {
  const tbody = document.querySelector('#ubtFundTable tbody');
  if (!tbody) return;
  const rows = [];
  for (const m of months) {
    for (const f of m.funds || []) {
      rows.push(`<tr>
        <td>${htmlEscape(m.month)}</td>
        <td>${htmlEscape(f.code)}</td>
        <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${htmlEscape(f.name)}</td>
        <td>${htmlEscape(f.sector || '')}</td>
        <td>${fmt(f.quality_score, 3)}</td>
        <td>${(f.position_pct * 100).toFixed(0)}%</td>
        <td class="${f.forward_return >= 0 ? 'pos' : 'neg'}">${f.forward_return >= 0 ? '+' : ''}${f.forward_return.toFixed(2)}%</td>
        <td style="font-size:11px;color:var(--text2);max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${f.top_holdings || ''}</td>
      </tr>`);
    }
  }
  tbody.innerHTML = rows.join('');
}

// ── 双策略（QDII + 国内） ──────────────────────────────────────────────────

async function runDualBt() {
  const status = document.getElementById('dual-status');
  const btn = document.getElementById('dualRunBtn');
  const cred = document.getElementById('dualCred');
  status.textContent = '回测中...';
  if (btn && btn.dataset.gateLocked !== '1') btn.disabled = true;
  const body = {
    start: document.getElementById('dual-start').value,
    end: document.getElementById('dual-end').value,
    top_k: parseInt(document.getElementById('dual-top').value) || 5,
    cost_bps: parseFloat(document.getElementById('dual-cost').value) || 20,
    domestic_weight: parseFloat(document.getElementById('dual-dom-w').value) || 0.6,
    qdii_weight: parseFloat(document.getElementById('dual-qdii-w').value) || 0.4,
    domestic: {
      select: document.getElementById('dual-dom-select').value,
      score: document.getElementById('dual-dom-score').value,
      position: document.getElementById('dual-dom-pos').value,
    },
    qdii: {
      score: document.getElementById('dual-qdii-score').value,
      position: document.getElementById('dual-qdii-pos').value,
    },
  };
  try {
    const res = await apiRequest(API + '/api/backtest/dual', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.blocked || isBlockedPayload(res.data)) {
      status.textContent = formatBlockedMessage(res.data, 'backtest_dual');
      if (cred) renderCredibilityBanner(cred, res.data || {}, { allowRaw: true });
      return;
    }
    const d = res.data;
    if (!res.ok || !d || !d.ok) {
      status.textContent = '错误: ' + ((d && d.error) || ('HTTP ' + res.status));
      return;
    }
    const n = d.blend.n_months;
    status.textContent = '完成 (' + n + '月)';
    if (cred) renderCredibilityBanner(cred, d, { allowRaw: true });
    drawDualBlendKpi(d.blend);
    drawDualSideKpi(d.domestic.summary, d.qdii.summary);
    drawDualSideNav(d.domestic.months, d.qdii.months);
    drawDualBlendNav(d.blend);
    drawDualMonthly(d.domestic.months, d.qdii.months, d.blend.months, d.config.domestic_weight, d.config.qdii_weight);
    renderDualFundTable(d.domestic.months, d.qdii.months);
    const dw = Math.round(d.config.domestic_weight * 100);
    const qw = Math.round(d.config.qdii_weight * 100);
    document.getElementById('dualDomPct').textContent = dw;
    document.getElementById('dualQdiiPct').textContent = qw;
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
  } finally {
    restoreScopedButton('dualRunBtn');
  }
}


function drawDualBlendKpi(b) {
  document.getElementById('dualBlendKpi').innerHTML = [
    { label: '混合累计', value: pct(b.cum_return), cls: cls(b.cum_return) },
    { label: '混合年化', value: pct(b.ann_return), cls: cls(b.ann_return) },
    { label: '混合最大回撤', value: pct(b.max_drawdown), cls: 'neg' },
    { label: '月数', value: b.n_months },
  ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
}

function drawDualSideKpi(dom, qdii) {
  const render = (el, s) => {
    document.getElementById(el).innerHTML = [
      { label: '累计', value: pct(s.cum_return), cls: cls(s.cum_return) },
      { label: '年化', value: pct(s.ann_return), cls: cls(s.ann_return) },
      { label: '胜率', value: pct(s.win_rate) },
      { label: '回撤', value: pct(s.max_drawdown), cls: 'neg' },
    ].map(k => `<div class="kpi-item"><div class="label">${k.label}</div><div class="value ${k.cls || ''}">${k.value}</div></div>`).join('');
  };
  render('dualDomKpi', dom);
  render('dualQdiiKpi', qdii);
}

function drawDualSideNav(domMonths, qdiiMonths) {
  const drawOne = (chartId, months, color) => {
    const labels = months.map(m => m.month);
    const cum = []; let prod = 1;
    for (const m of months) { prod *= (1 + m.strategy_return); cum.push(+((prod - 1) * 100).toFixed(2)); }
    updateChart(chartId, {
      tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.value}%`).join('<br/>') },
      xAxis: { type: 'category', data: labels, axisLabel: { color: '#8b949e', fontSize: 10 } },
      yAxis: { type: 'value', name: '收益%', axisLabel: { color: '#8b949e' } },
      series: [{ type: 'line', data: cum, lineStyle: { color, width: 2 }, symbol: 'circle', symbolSize: 4,
        areaStyle: { color: color.replace(')', ',0.08)').replace('rgb', 'rgba') } }],
      grid: { left: 45, right: 10, top: 10, bottom: 25 },
    });
  };
  drawOne('chartDualDomNav', domMonths, '#58a6ff');
  drawOne('chartDualQdiiNav', qdiiMonths, '#d29922');
}

function drawDualBlendNav(blend) {
  const labels = blend.months;
  const cum = []; let prod = 1;
  for (let i = 0; i < blend.returns.length; i++) { prod *= (1 + blend.returns[i]); cum.push(+((prod - 1) * 100).toFixed(2)); }
  updateChart('chartDualBlendNav', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${p.value}%`).join('<br/>') },
    legend: { data: ['混合净值'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: labels, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '累计收益%', axisLabel: { color: '#8b949e' } },
    series: [{ name: '混合净值', type: 'line', data: cum, lineStyle: { color: '#3fb950', width: 2 },
      areaStyle: { color: 'rgba(63,185,80,0.08)' }, symbol: 'circle', symbolSize: 6 }],
    grid: { left: 50, right: 20, top: 30, bottom: 30 },
    dataZoom: [DZ_INSIDE],
  });
}

function drawDualMonthly(domMonths, qdiiMonths, allMonths, domWeight, qdiiWeight) {
  const domMap = Object.fromEntries(domMonths.map(m => [m.month, m.strategy_return]));
  const qdiiMap = Object.fromEntries(qdiiMonths.map(m => [m.month, m.strategy_return]));
  updateChart('chartDualMonthly', {
    tooltip: { trigger: 'axis', formatter: ps => ps.map(p => `${p.seriesName}: ${(p.value * 100).toFixed(2)}%`).join('<br/>') },
    legend: { data: ['国内', 'QDII', '混合'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: allMonths, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: '月收益', axisLabel: { color: '#8b949e', formatter: v => (v * 100).toFixed(0) + '%' } },
    series: [
      { name: '国内', type: 'bar', data: allMonths.map(m => domMap[m] || 0), itemStyle: { color: '#58a6ff' } },
      { name: 'QDII', type: 'bar', data: allMonths.map(m => qdiiMap[m] || 0), itemStyle: { color: '#d29922' } },
      { name: '混合', type: 'line', data: allMonths.map(m => (domMap[m] || 0) * domWeight + (qdiiMap[m] || 0) * qdiiWeight),
        lineStyle: { color: '#3fb950', width: 2 }, symbol: 'circle', symbolSize: 5 },
    ],
    grid: { left: 50, right: 20, top: 40, bottom: 30 },
  });
}

function renderDualFundTable(domMonths, qdiiMonths) {
  const fillTable = (tableId, months, showSector) => {
    const tbody = document.querySelector(`#${tableId} tbody`);
    if (!tbody) return;
    const rows = [];
    for (const m of months) {
      for (const f of m.funds || []) {
        const cols = [
          `<td>${m.month}</td>`, `<td>${f.code}</td>`,
          `<td style="max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${f.name}</td>`,
        ];
        if (showSector) cols.push(`<td>${f.sector || ''}</td>`);
        cols.push(
          `<td>${fmt(f.quality_score, 3)}</td>`,
          `<td>${(f.position_pct * 100).toFixed(0)}%</td>`,
          `<td class="${f.forward_return >= 0 ? 'pos' : 'neg'}">${f.forward_return >= 0 ? '+' : ''}${f.forward_return.toFixed(2)}%</td>`,
        );
        rows.push(`<tr>${cols.join('')}</tr>`);
      }
    }
    tbody.innerHTML = rows.join('');
  };
  fillTable('dualDomTable', domMonths, true);
  fillTable('dualQdiiTable', qdiiMonths, false);
}

// ── 启动 ────────────────────────────────────────────────────────────────────

ensureTabEmptyCharts('overview');
ensureTabEmptyCharts('backtest');
ensureTabEmptyCharts('ic');
loadOverview();
loadBacktestFactors();
loadFactors();
loadNavList();
loadIcResult();
loadIcTestFactors();
loadCacheStatus();
initWs();
loadCapabilities();
// 其余 tab 首次打开时懒加载（见 _tabLoaders）

// ponytail: onclick="runCompare()" already in HTML, removed duplicate addEventListener
