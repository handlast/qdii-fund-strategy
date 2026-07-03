// ── 常量 & 工具 ─────────────────────────────────────────────────────────────

const API = '';
const fmt = (v, d = 4) => (v == null || isNaN(v)) ? '-' : Number(v).toFixed(d);
const pct = (v) => (v == null || isNaN(v)) ? '-' : (v * 100).toFixed(2) + '%';
const cls = (v) => (v == null || isNaN(v)) ? '' : v >= 0 ? 'pos' : 'neg';

// ponytail: 禁用 inside dataZoom 的滚轮，改用 DOM 层拦截 Ctrl+wheel
const DZ_INSIDE = { type: 'inside', zoomOnMouseWheel: false, moveOnMouseWheel: false };

async function fetchJson(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    return await r.json();
  } catch { return null; }
}

// ── ECharts 实例管理 ────────────────────────────────────────────────────────

/** 所有图表实例，用于全局 resize */
const charts = {};

function getChart(id) {
  if (!charts[id]) {
    const el = document.getElementById(id);
    if (!el) return null;
    charts[id] = echarts.init(el, null, { useDirtyRect: true });
  }
  return charts[id];
}

function updateChart(id, option) {
  const c = getChart(id);
  if (c) c.setOption(option, true);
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
  const delta = e.deltaY > 0 ? 3 : -3;
  chart.dispatchAction({ type: 'dataZoom', start: Math.max(0, (dz.start || 0) + delta), end: Math.min(100, (dz.end || 100) - delta) });
}, { capture: true, passive: false });

window.addEventListener('resize', () => {
  Object.values(charts).forEach(c => c && c.resize());
});

// tab 切换后 resize
document.querySelectorAll('.tab').forEach(t => t.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelectorAll('.section').forEach(x => x.classList.remove('active'));
  t.classList.add('active');
  document.getElementById('sec-' + t.dataset.tab).classList.add('active');
  setTimeout(() => Object.values(charts).forEach(c => c && c.resize()), 50);
}));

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
    const [factors, ic, wf] = await Promise.all([
      fetchJson(API + '/api/factors'),
      fetchJson(API + '/api/ic?source=all'),
      fetchJson(API + '/api/walkforward'),
    ]);
    if (!factors || !ic || !wf) return;

    const fCount = factors.n_factors || Object.keys(factors.factors || {}).length;
    const results = wf.results || [];
    const best = results.length ? results.reduce((a, b) => (a.sharpe || 0) > (b.sharpe || 0) ? a : b) : {};

    document.getElementById('kpiRow').innerHTML = [
      { label: '因子总数', value: fCount },
      { label: 'IC 测试因子', value: ic.factors_tested || '-' },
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
    }
  } catch (e) {
    console.error('loadOverview:', e);
  }
}

// ── 因子库 ──────────────────────────────────────────────────────────────────

let factorData = null;

async function loadFactors() {
  try {
  factorData = await fetchJson(API + '/api/factors');
  if (!factorData) return;
  const factors = factorData.factors || {};
  const sources = [...new Set(Object.values(factors).map(f => f.source || 'unknown'))].sort();
  const sel = document.getElementById('factorSource');
  sources.forEach(s => { const o = document.createElement('option'); o.value = s; o.textContent = s; sel.appendChild(o); });
  sel.addEventListener('change', renderFactorTable);
  document.getElementById('factorSort').addEventListener('change', renderFactorTable);
  renderFactorTable();
  } catch (e) { console.error('loadFactors:', e); }
}

function renderFactorTable() {
  if (!factorData) return;
  const factors = factorData.factors || {};
  const src = document.getElementById('factorSource').value;
  const sortKey = document.getElementById('factorSort').value === 'icir' ? 'icir' : 'mean_ic';
  let rows = Object.entries(factors).map(([id, f]) => ({ id, ...f }));
  if (src !== 'all') rows = rows.filter(r => r.source === src);
  rows.sort((a, b) => Math.abs(b[sortKey] || 0) - Math.abs(a[sortKey] || 0));

  document.getElementById('factorCount').textContent = `(${rows.length})`;
  document.querySelector('#factorTable tbody').innerHTML = rows.map(r => {
    const name = r.name || r.feature_name || r.id;
    const comp = r.computation || '';
    const compShort = comp.length > 50 ? comp.slice(0, 48) + '..' : comp;
    return `<tr>
      <td title="${r.id}">${name.slice(0, 36)}</td>
      <td>${r.source || '-'}</td>
      <td>${r.category || '-'}</td>
      <td title="${comp}">${compShort}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(r.icir, 2)}</td>
      <td>${pct(r.positive_pct)}</td>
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
    '<th>因子</th><th>来源</th><th>类别</th><th>计算</th><th>IC</th><th>ICIR</th><th>正IC%</th><th>方向</th><th>显著性</th>';
  document.querySelector('#factorTable tbody').innerHTML = rows.map(r => {
    const name = r.name || r.feature_name || r.id;
    const comp = r.computation || '';
    const compShort = comp.length > 50 ? comp.slice(0, 48) + '..' : comp;
    const sig = sigResults[r.id] || sigResults[name];
    let sigCell = '-';
    if (sig) {
      const pass = sig.verdict === 'pass' && sig.fdr_significant !== false;
      const pv = typeof sig.p_value === 'number' ? sig.p_value.toFixed(4) : '?';
      const adjP = typeof sig.adjusted_p === 'number' ? sig.adjusted_p.toFixed(4) : '?';
      const icon = pass ? '&#x2713;' : '&#x2717;';
      const color = pass ? 'var(--green)' : 'var(--red)';
      sigCell = `<span style="color:${color}">${icon}</span> <span style="color:var(--text2);font-size:11px">p=${pv} adj=${adjP}</span>`;
    }
    return `<tr>
      <td title="${r.id}">${name.slice(0, 36)}</td>
      <td>${r.source || '-'}</td>
      <td>${r.category || '-'}</td>
      <td title="${comp}">${compShort}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
      <td>${fmt(r.icir, 2)}</td>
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
  status.textContent = '回测中...';
  btn.disabled = true;
  const body = {
    fund_code: fund,
    start: document.getElementById('bt-start').value,
    end: document.getElementById('bt-end').value,
    initial_cash: parseFloat(document.getElementById('bt-cash').value) || 100000,
    strategy: document.getElementById('bt-strategy').value,
  };
  try {
    const r = await fetch(API + '/api/backtest/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    if (d.error) { status.textContent = '错误: ' + d.error; return; }
    if (!d.dates || !d.dates.length) { status.textContent = '无数据（基金无NAV或日期范围无交集）'; return; }
    status.textContent = `完成 (${d.dates.length}天)`;
    drawBacktestKpi(d);
    drawBacktestNav(d);
    drawBacktestTrades(d.trades || []);
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
  } finally {
    btn.disabled = false;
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
      <td>${t.date}</td>
      <td class="${isBuy ? 'pos' : 'neg'}">${t.action}</td>
      <td>${fmt(t.amount, 0)}</td>
      <td>${fmt(t.nav, 4)}</td>
      <td style="font-size:11px;color:var(--text2)">${t.reason || ''}</td>
    </tr>`;
  }).join('');
}

// ── 政策因子 ────────────────────────────────────────────────────────────────

async function loadPolicy() {
  try {
  const days = document.getElementById('policyRange').value;
  const end = new Date();
  const start = new Date(end.getTime() - days * 86400000);
  const toStr = d => d.toISOString().slice(0, 10);
  const data = await fetchJson(`${API}/api/daily_factor_range?start=${toStr(start)}&end=${toStr(end)}`);
  if (!data) return;
  const rows = data.data || [];
  if (!rows.length) return;

  updateChart('chartPolicy', {
    tooltip: { trigger: 'axis' },
    legend: { data: ['政策总分', '综合分', '条目数'], textStyle: { color: '#8b949e' } },
    xAxis: { type: 'category', data: rows.map(r => r.date), axisLabel: { color: '#8b949e' } },
    yAxis: [
      { type: 'value', name: '分数', axisLabel: { color: '#8b949e' } },
      { type: 'value', name: '条目', axisLabel: { color: '#8b949e' } },
    ],
    series: [
      { name: '政策总分', type: 'line', data: rows.map(r => r.policy_total_score), symbol: 'none', lineStyle: { color: '#58a6ff', width: 2 }, smooth: 0.1 },
      { name: '综合分', type: 'line', data: rows.map(r => r.policy_composite_score), symbol: 'none', lineStyle: { color: '#3fb950', width: 2 }, smooth: 0.1 },
      { name: '条目数', type: 'bar', yAxisIndex: 1, data: rows.map(r => r.item_count), itemStyle: { color: 'rgba(210,153,34,.3)' }, barMaxWidth: 4 },
    ],
    dataZoom: [DZ_INSIDE],
    grid: { left: 60, right: 60, bottom: 40, top: 40 },
  });

  // 最新一天详情
  const latest = rows[rows.length - 1];
  if (!latest) return;
  document.getElementById('policyDate').textContent = latest.date;
  const detail = await fetchJson(`${API}/api/daily_factor/${latest.date}`);
  if (!detail || detail.error) return;
  const keys = Object.keys(detail).filter(k => typeof detail[k] === 'number' && !isNaN(detail[k]));
  if (!keys.length) return;

  updateChart('chartPolicyDetail', {
    tooltip: {},
    xAxis: { type: 'category', data: keys, axisLabel: { color: '#8b949e', rotate: 30, fontSize: 10 } },
    yAxis: { type: 'value', axisLabel: { color: '#8b949e' } },
    series: [{ type: 'bar', data: keys.map(k => +detail[k].toFixed(2)), itemStyle: { color: '#58a6ff' } }],
    grid: { left: 60, right: 20, bottom: 100 },
  });
  } catch (e) { console.error('loadPolicy:', e); }
}

document.getElementById('policyRange').addEventListener('change', loadPolicy);

// ── 行业信号热力图 ─────────────────────────────────────────────────────────

async function loadHeatmap() {
  try {
    const days = document.getElementById('heatmapRange').value;
    const d = await fetchJson(`${API}/api/policy/heatmap?days=${days}`);
    if (!d || !d.dates || !d.dates.length) return;

    const { dates, sectors, matrix } = d;
    const maxVal = matrix.length ? Math.max(...matrix.map(m => m[2])) : 1;

    updateChart('chartHeatmap', {
      tooltip: {
        formatter: p => {
          if (!p.data) return '';
          const [di, si, val] = p.data;
          return `${dates[di]}<br>${sectors[si]}: ${val}`;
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
        inRange: { color: ['#161b22', '#0d419d', '#58a6ff', '#3fb950', '#d29922', '#f85149'] },
        textStyle: { color: '#8b949e' },
      },
      series: [{
        type: 'heatmap', data: matrix,
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.5)' } },
      }],
      grid: { left: 80, right: 20, bottom: 60, top: 10 },
      dataZoom: [DZ_INSIDE],
    });
  } catch (e) { console.error('loadHeatmap:', e); }
}

document.getElementById('heatmapRange').addEventListener('change', loadHeatmap);

// ── 政策事件时间线 ─────────────────────────────────────────────────────────

async function loadEvents() {
  try {
    const days = document.getElementById('eventsRange').value;
    const d = await fetchJson(`${API}/api/policy/events?days=${days}`);
    if (!d || !d.events || !d.events.length) return;

    const events = d.events;
    // 按日期分组，取每天最高分事件
    const byDate = {};
    events.forEach(ev => {
      if (!byDate[ev.date] || Math.abs(ev.score) > Math.abs(byDate[ev.date].score)) {
        byDate[ev.date] = ev;
      }
    });
    const sorted = Object.values(byDate).sort((a, b) => a.date.localeCompare(b.date));

    updateChart('chartEvents', {
      tooltip: {
        formatter: p => {
          const ev = sorted[p.dataIndex];
          if (!ev) return '';
          const dir = ev.direction === 'positive' ? '&#x25B2;' : ev.direction === 'negative' ? '&#x25BC;' : '&#x25CF;';
          return `${ev.date} ${dir}<br>分数: ${ev.score}<br>${ev.title}<br>行业: ${ev.sectors.join(', ') || '-'}`;
        },
      },
      xAxis: {
        type: 'category', data: sorted.map(e => e.date),
        axisLabel: { color: '#8b949e', fontSize: 9, rotate: 45 },
      },
      yAxis: { type: 'value', name: '信号分数', axisLabel: { color: '#8b949e' } },
      series: [{
        type: 'scatter', symbolSize: (val, params) => Math.max(8, Math.abs(sorted[params.dataIndex].score) * 4),
        data: sorted.map((e, i) => ({
          value: e.score,
          itemStyle: { color: e.direction === 'positive' ? '#3fb950' : e.direction === 'negative' ? '#f85149' : '#d29922' },
        })),
      }],
      grid: { left: 60, right: 20, bottom: 80, top: 20 },
      dataZoom: [DZ_INSIDE],
    });
  } catch (e) { console.error('loadEvents:', e); }
}

document.getElementById('eventsRange').addEventListener('change', loadEvents);

// ── LLM评分分布 ────────────────────────────────────────────────────────────

async function loadLlmScores() {
  try {
    const days = document.getElementById('llmRange').value;
    const d = await fetchJson(`${API}/api/policy/llm_scores?days=${days}`);
    if (!d) return;

    // 左图：评分分布饼图
    const dist = d.total_distribution || {};
    const distData = Object.entries(dist)
      .sort((a, b) => Number(a[0]) - Number(b[0]))
      .map(([k, v]) => ({
        name: k > 0 ? `+${k}` : String(k),
        value: v,
        itemStyle: { color: Number(k) > 0 ? '#3fb950' : Number(k) < 0 ? '#f85149' : '#8b949e' },
      }));

    // 右图（同容器下部）：趋势折线
    const rows = d.data || [];

    // 用一个容器放两个子图：饼图 + 趋势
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
  } catch (e) { console.error('loadLlmScores:', e); }
}

document.getElementById('llmRange').addEventListener('change', loadLlmScores);

// ── 信号与NAV关联 ──────────────────────────────────────────────────────────

let corrFundCode = '';

async function loadCorrelation() {
  try {
    const params = new URLSearchParams({ days: '365' });
    if (corrFundCode) params.set('fund_code', corrFundCode);
    const d = await fetchJson(`${API}/api/policy/nav_correlation?${params}`);
    if (!d || !d.data || !d.data.length) return;

    const rows = d.data;
    const corr = d.correlation;
    const label = document.getElementById('corrLabel');
    if (corr) {
      label.innerHTML = `Spearman: <b style="color:${corr.spearman >= 0 ? '#3fb950' : '#f85149'}">${corr.spearman}</b> (p=${corr.p_value})`;
    } else {
      label.textContent = '';
    }

    // 双Y轴：左=政策总分，右=NAV
    const dates = rows.map(r => r.date);
    // NAV 归一化到起始=100
    const navBase = rows[0].nav || 1;
    const navNorm = rows.map(r => (r.nav / navBase * 100).toFixed(2));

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
  } catch (e) { console.error('loadCorrelation:', e); }
}

// NAV 搜索框复用
(function initCorrSearch() {
  const input = document.getElementById('corrNavSearch');
  const dd = document.getElementById('corrNavDropdown');
  if (!input || !dd) return;

  input.addEventListener('focus', () => {
    if (navItems.length) dd.classList.add('show');
  });
  input.addEventListener('input', () => {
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
    input.value = corrFundCode + ' ' + (navNameMap[corrFundCode] || '');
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
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws/task`);
  ws.onopen = () => console.log('ws connected');
  ws.onclose = () => setTimeout(initWs, 3000);
  ws.onmessage = (e) => {
    try { handleWsMsg(JSON.parse(e.data)); } catch (err) { console.error('ws parse error:', err); }
  };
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
  if (!gaData.bestFit.length) return;
  const series = [
    { name: 'Fitness', type: 'line', data: gaData.bestFit.map(v => +(v || 0).toFixed(4)), lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'none', smooth: 0.1 },
  ];
  if (gaData.avgFit.length) {
    series.push({ name: '平均', type: 'line', data: gaData.avgFit.map(v => +(v || 0).toFixed(4)), lineStyle: { color: '#8b949e', width: 1 }, symbol: 'none', smooth: 0.1 });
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
  if (!gaData.windows.length) return;
  updateChart('chart-ga-oos', {
    title: { text: 'Walk-Forward OOS IC', textStyle: { color: '#8b949e', fontSize: 12 }, left: 40, top: 0 },
    tooltip: { trigger: 'axis' },
    legend: { data: ['窗口IC', '累计IC'], textStyle: { color: '#8b949e', fontSize: 10 }, top: 24 },
    xAxis: { type: 'category', data: gaData.windows, axisLabel: { color: '#8b949e' } },
    yAxis: { type: 'value', name: 'IC', axisLabel: { color: '#8b949e' } },
    series: [
      { name: '窗口IC', type: 'bar', data: gaData.oosIc.map(v => +(v || 0).toFixed(4)), itemStyle: { color: (p) => p.value >= 0 ? '#3fb950' : '#f85149' }, barMaxWidth: 20 },
      { name: '累计IC', type: 'line', data: gaData.cumIc.map(v => +(v || 0).toFixed(4)), lineStyle: { color: '#58a6ff', width: 2 }, symbol: 'none', smooth: 0.1 },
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
  const entries = Object.entries(weights).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return;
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
    const ic = e.avg_oos_ic || 0;
    return `<tr><td style="font-size:12px;max-width:400px;overflow:hidden;text-overflow:ellipsis" title="${e.expression}">${renderExpr(e.expression)}</td>` +
      `<td class="${ic >= 0 ? 'pos' : 'neg'}">${fmt(ic)}</td><td>${fmt(e.avg_train_fitness, 3)}</td><td>${e.complexity || '-'}</td></tr>`;
  }).join('');
  const cnt = document.getElementById('gaFactorCount');
  if (cnt) cnt.textContent = `(${(expressions || []).length} 个)`;
}

// GP 因子注册
function gpRegister(idx) {
  const exprs = gaData.allExpressions || (window._lastGaResult?.result?.top_expressions) || [];
  const expr = exprs[idx];
  if (!expr) return;
  const defaultName = `gp_evolved_${idx + 1}`;
  const name = prompt(`因子名称:`, defaultName);
  if (!name) return;
  const direction = confirm('因子方向：\n确定 = 正向(越大越好)\n取消 = 反向(越小越好)') ? 1 : -1;
  fetch(API + '/api/gp_register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ expression: expr.expression, name, direction, oos_ic: expr.avg_oos_ic || 0 }),
  }).then(r => r.json()).then(d => {
    if (d.ok) alert(`因子 "${name}" 已注册！`);
    else alert('注册失败: ' + (d.error || 'unknown'));
  }).catch(e => alert('注册失败: ' + e));
}

async function loadGaResult() {
  try {
    // 优先用流式收到的结果（避免旧磁盘文件覆盖）
    const isGpMode = (document.getElementById('ga-arg-mode')?.value || 'weight') === 'gp';
    const ga = window._lastGaResult || await fetchJson(API + '/api/ga_result' + (isGpMode ? '?mode=gp' : ''));
    const [ic] = await Promise.all([
      fetchJson(API + '/api/ic?source=all'),
    ]);
    if (!ga || !ga.result) return;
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
      gaData.bestFit.push(w.fitness || 0);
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

// 加载因子来源列表，填充GA筛选下拉框
function loadFactorSources() {
  fetchJson(API + '/api/factor_sources').then(d => {
    const sel = document.getElementById('ga-arg-source');
    if (!sel || !d?.sources) return;
    // 保留"全部来源"选项，追加各来源
    for (const s of d.sources) {
      const opt = document.createElement('option');
      opt.value = s.name;
      opt.textContent = `${s.name} (${s.count})`;
      sel.appendChild(opt);
    }
  }).catch(() => {});
}

function gaRun() {
  initWs();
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
  const src = document.getElementById('ga-arg-source')?.value;
  const funds = document.getElementById('ga-arg-funds')?.value;
  const mode = document.getElementById('ga-arg-mode')?.value || 'weight';
  if (funds && parseInt(funds) < 30) { appendLog(activeTask || 'factor_mine', '错误: 基金数最少30（IC计算需要）'); return; }
  if (topn) args.push('--top-n', topn);
  if (gen) args.push('--gen', gen);
  if (src) args.push('--source', src);
  if (funds) args.push('--max-funds', funds);

  const taskName = mode === 'gp' ? 'gp_evolve' : 'factor_mine';
  window._pendingTaskName = taskName;
  window._uiTaskName = 'factor_mine';  // GP模式复用factor_mine的UI元素
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: taskName, args }));
}

function handleWsMsg(msg) {
  if (!msg) return;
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
    gaData.bestFit.push(msg.best_fitness || 0);
    gaData.avgFit.push(msg.avg_fitness || 0);
    if (msg.top_weights) gaData.weightHistory.push({ gen: msg.gen, ...msg.top_weights });
    drawGaFitness();
    return;
  }

  if (msg.type === 'ga_window') {
    gaData.windows.push(`W${msg.window}`);
    gaData.oosIc.push(msg.oos_ic || 0);
    gaData.bestFit.push(msg.fitness || 0);
    gaData.gens.push(msg.window);
    gaData.windowDetails = gaData.windowDetails || [];
    const wDetail = { test_start: msg.test_start, test_end: msg.test_end, oos_ic: msg.oos_ic, fitness: msg.fitness };
    if (msg.best_expression) wDetail.best_expression = msg.best_expression;
    gaData.windowDetails.push(wDetail);
    if (msg.top3_expressions) gaData.top3PerWindow.push(msg.top3_expressions);
    if (msg.top_weights) {
      gaData.weightHistory.push({ gen: `W${msg.window}`, ...msg.top_weights });
      gaData.cumIc.push(msg.cumulative_ic || 0);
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
      appendLog(activeTask, `W${msg.window}: OOS_IC=${(msg.oos_ic || 0).toFixed(4)}  ${msg.best_expression}`);
    }
    return;
  }

  if (msg.type === 'ga_result') {
    window._lastGaResult = msg;
    const isGp = msg.mode === 'gp';
    // 持久化到磁盘（防进程被kill丢失结果）
    fetch(API + '/api/ga_save', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ mode: msg.mode || '', params: msg.params || {}, result: msg.result || {} }) }).catch(() => {});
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
    appendLog(taskName || tid, msg.line);
    if (msg.progress != null) updateProgress(taskName || tid, msg.progress);
  }

  if (msg.type === 'done') {
    const uiName = (taskName === 'gp_evolve') ? 'factor_mine' : taskName;
    setStatus(uiName || tid, 'done');
    if (taskName === 'walkforward') {
      loadWalkforwardResult();
      const wfBtn = document.getElementById('wfRunBtn');
      if (wfBtn) wfBtn.disabled = false;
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
    } else if (taskName === 'register') {
      loadFactors();
    }
  }

  if (msg.type === 'error') {
    const uiName = (taskName === 'gp_evolve') ? 'factor_mine' : taskName;
    setStatus(uiName || tid, 'error');
    appendLog(uiName || tid, '[ERROR] ' + msg.msg);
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
  if (!badge) return;
  badge.className = 'status-badge status-' + status;
  const labels = { pending: '空闲', running: '运行中', done: '完成', error: '失败' };
  badge.textContent = labels[status] || status;
  const btn = badge.closest('.task-card')?.querySelector('.btn-run');
  if (btn) btn.disabled = (status === 'running');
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
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: taskName, args: args }));
}

async function loadWalkforwardResult() {
  const data = await fetchJson(API + '/api/walkforward');
  if (!data) return;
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
    if (!data) return;
    const results = data.results || [];
    if (!results.length) return;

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
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: 'walkforward', args }));
}

// ── 每日信号独立页面 ────────────────────────────────────────────────────────

async function loadDailyResult() {
  try {
    const data = await fetchJson(API + '/api/daily_signals');
    if (!data) return;
    const items = data.items || [];
    drawDailyKpi(items);
    drawDailySignalTable(items);
    drawDailyHistory(items);
  } catch (e) {
    console.error('loadDailyResult:', e);
  }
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
  if (!dates.length) return;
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
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: 'daily_signal', args }));
}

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

// 加载基金列表到每日信号下拉（独立页面 + 策略引擎）
async function loadEngineFundList() {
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
  } catch (e) { console.error('loadEngineFundList:', e); }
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
  const top = [...data].sort((a, b) => Math.abs(b.ic) - Math.abs(a.ic)).slice(0, 20);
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
  const ics = data.map(r => r.ic).filter(v => v !== 0);
  if (!ics.length) return;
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
    if (!icPageData.length) return;
    drawIcKpi(icPageData);
    drawIcTable(icPageData);
    drawIcTop(icPageData);
    drawIcDist(icPageData);
  } catch (e) {
    console.error('loadIcResult:', e);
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
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: 'ic_full', args }));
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
    const sources = [...new Set(Object.values(d.factors).map(f => f.source))].sort();
    sources.forEach(s => { const o = document.createElement('option'); o.value = s; o.textContent = s; srcSel.appendChild(o); });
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
      return;
    }
    if (progressEl) progressEl.textContent = `完成: ${d.passed} 通过 / ${d.failed} 未通过 (共 ${d.tested})`;
    renderIcTestResults(d.results);
    // 同步因子库状态
    await loadIcTestFactors();
  } catch (e) {
    if (progressEl) progressEl.textContent = '请求失败: ' + e.message;
  }
  if (btn) btn.disabled = false;
}

function renderIcTestResults(results) {
  const entries = Object.entries(results).sort((a, b) => (b[1].mean_ic || 0) - (a[1].mean_ic || 0));
  const cntEl = document.getElementById('icTestResultCount');
  if (cntEl) cntEl.textContent = `(${entries.length} 个)`;
  const tbody = document.querySelector('#icTestResultTable tbody');
  if (!tbody) return;
  tbody.innerHTML = entries.map(([name, r]) => {
    const pass = r.verdict === 'pass';
    const verdictColor = pass ? 'var(--green)' : 'var(--red)';
    const verdictText = pass ? 'PASS' : 'FAIL';
    return `<tr>
      <td title="${name}">${name.length > 30 ? name.slice(0, 28) + '..' : name}</td>
      <td class="${cls(r.mean_ic)}">${fmt(r.mean_ic)}</td>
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
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ action: 'start', task: 'ic_rolling', args }));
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
    if (d.ok) { msg.textContent = `完成: ${d.n_factors}因子 ${d.n_dates}截面 ${d.elapsed}`; loadCacheStatus(); }
    else { msg.textContent = '构建失败: ' + (d.error || '未知错误'); }
  } catch { msg.textContent = '请求失败'; }
  btn.disabled = false; btn.textContent = '开始构建';
}

async function clearCache() {
  if (!confirm('确认清空因子缓存?')) return;
  try {
    const r = await fetch(API + '/api/factor_cache/clear', { method: 'POST', headers: {'Content-Type':'application/json'} });
    const d = await r.json();
    if (d.ok) { document.getElementById('cacheStatus').textContent = '缓存已清空'; }
  } catch { document.getElementById('cacheStatus').textContent = '请求失败'; }
}

// ── 策略对比 ────────────────────────────────────────────────────────────────

async function runCompare() {
  const fund = document.getElementById('cmp-fund').value.trim();
  if (!fund) { alert('请输入基金代码'); return; }
  const status = document.getElementById('cmp-status');
  status.textContent = '回测中...';
  const body = {
    fund_code: fund,
    start: document.getElementById('cmp-start').value,
    end: document.getElementById('cmp-end').value,
  };
  try {
    const r = await fetch(API + '/api/backtest/compare', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    if (d.error) { status.textContent = '错误: ' + d.error; return; }
    status.textContent = '完成';
    drawCompareKpi(d.strategy_a, d.strategy_b);
    drawCompareNav(d);
    drawCompareTrades('cmpTradesA', d.strategy_a.trades || []);
    drawCompareTrades('cmpTradesB', d.strategy_b.trades || []);
  } catch (e) {
    status.textContent = '请求失败: ' + e.message;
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
    `<tr><td>${t.date}</td><td>${t.action}</td><td>${fmt(t.amount, 0)}</td><td style="font-size:11px;color:var(--text2)">${t.reason || ''}</td></tr>`
  ).join('');
}

// ── 启动 ────────────────────────────────────────────────────────────────────

loadOverview();
loadFactors();
loadNavList();
loadFactorSources();
loadPolicy();
loadHeatmap();
loadEvents();
loadLlmScores();
loadCorrelation();
loadGaResult();
loadWfResult();
loadDailyResult();
loadIcResult();
loadIcTestFactors();
loadRollingResult();
loadEngineFundList();
loadCacheStatus();
initWs();

// 策略对比按钮 — 显式绑定（保险，防止 inline onclick 因缓存/失效）
document.getElementById('btnCompareRun')?.addEventListener('click', runCompare);
