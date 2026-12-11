"use strict";

const $ = selector => document.querySelector(selector);
const icon = name => `<i class="ph ph-${name}" aria-hidden="true"></i>`;
const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[c]);
const money = n => Number(n).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 4});
const closePrice = n => Number(n).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
function currencySign(currency) {
  if (!/^[A-Z]{3}$/.test(currency)) return "";
  return new Intl.NumberFormat("en-US", {style:"currency", currency, currencyDisplay:"narrowSymbol"})
    .formatToParts(0).find(part=>part.type==="currency").value;
}
const count = n => Number(n).toLocaleString("en-US");
const date = (iso, year = false) => new Date(iso.slice(0,10) + "T12:00:00Z").toLocaleDateString(
  "en-US", {timeZone: "UTC", month: "short", day: "numeric", year: year ? "numeric" : undefined}
);
const eastern = (iso, timeOnly = false) => new Date(iso).toLocaleString("en-US", {
  timeZone: "America/New_York", ...timeOnly ? {} : {month: "short", day: "numeric"},
  hour: "numeric", minute: "2-digit", hour12: true
}) + " ET";
const strategies = () => data.options?.strategies ?? [];
const contracts = () => data.options?.contracts ?? [];
const focused = () => strategies().filter(row => row.matches);
const pages = {overview: "Market overview", options: "Options", markets: "Markets", sources: "Sources"};
let data, view = 0, range = "3M", strategy, expiry, marketFilter = "All", page = 0;
let selectedChart = 0, chartObserver, currentReview;

function theme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $('[data-act="theme"]').innerHTML = icon(dark ? "sun" : "moon");
  if (data) drawPrice();
}

async function load(index) {
  $("#content").setAttribute("aria-busy", "true");
  try {
    const res = await fetch(`/api/scan?view=${index}`);
    if (!res.ok) throw new Error("Unavailable");
    data = await res.json();
    view = index;
    strategy = null;
    expiry = null;
    page = selectedChart = 0;
    currentReview = null;
    marketFilter = "All";
    render();
  } catch (error) {
    console.error(error);
    data = null;
    $("#heading").innerHTML = "";
    $("#footer").innerHTML = "";
    $("#content").innerHTML = `<div class="card empty">Archive view unavailable.
      <button data-act="retry" class="btn primary">Retry</button></div>`;
  } finally {
    $("#content").removeAttribute("aria-busy");
  }
}

function currentPage() {
  const hash = location.hash.slice(1);
  return Object.hasOwn(pages, hash) ? hash : "overview";
}

function render() {
  if (!data) return;
  const name = currentPage();
  document.title = `Northline — ${pages[name]}`;
  document.querySelectorAll("nav a").forEach(a => {
    if (a.hash === "#" + name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  $("#heading").innerHTML = `<div class="title"><h1>${pages[name]}</h1><span class="mode">
      ${icon("flask")}Paper mode</span></div>
    <div class="actions"><button class="btn" data-act="date">${icon("calendar-blank")}
      <span>${date(data.at, true)}<small>${data.scans[view].label === "Morning brief" ? "Brief" : data.scans[view].label === "Archived research" ? "Archive" : "As of"} · ${eastern(data.at,true)}</small></span>
      ${icon("caret-down")}</button>
    <button class="btn brief-button" data-act="brief">${icon("file-text")}View brief</button></div>`;
  $("#content").innerHTML = ({overview, options: optionsPage, markets, sources})[name]();
  listingResults();
  const asOf = eastern(data.at);
  $("#footer").innerHTML = `<span>${icon("clock")}${data.scans[view].label} as of ${asOf}</span>
    <span>Prior-close data · Equity rules in calibration</span>`;
  chartObserver?.disconnect();
  if ($("#price-chart")) {
    chartObserver = new ResizeObserver(() => drawPrice());
    chartObserver.observe($("#price-chart"));
    drawPrice();
  }
  if ($("#radar")) drawRadar();
}

function overview() {
  return `<section class="grid">
    <div class="card equity">${chartCard()}</div>
    ${radar()}
    <div class="card watch">
      <div class="row"><h2>Strategy watch</h2><a class="link" href="#options">View all ${icon("arrow-right")}</a></div>
      ${watchList()}
    </div>
    ${coverage()}
  </section>`;
}

function series() {
  const chart = data.charts[selectedChart];
  const periods = {"1W": 5, "1M": 21, "3M": 63};
  return chart?.history.slice(-(periods[range] || chart.history.length)) ?? [];
}

function chartCard() {
  const chart = data.charts[selectedChart];
  if (!chart) return `<h2>Price history</h2><div class="empty">${icon("chart-line")}
    <h3>Daily history unavailable</h3><p>No verified series for this scope and cutoff.</p>
    <a href="#markets" class="btn">Browse markets</a></div>`;
  const bars = series();
  const sign = currencySign(chart.currency);
  const last = bars.at(-1);
  const change = last[1] - bars[0][1];
  const plus = change >= 0;
  const closes = bars.map(row => row[1]);
  const chartName = `${escapeHTML(chart.name)} ${escapeHTML(chart.symbol)}`;
  return `<div class="row">
    <button class="company" data-act="chart-asset" aria-label="View ${chartName} details">
      <span class="asset-logo" aria-hidden="true">${escapeHTML(chart.symbol[0])}</span>
      <span><strong>${escapeHTML(chart.name)}</strong>
        <small>${escapeHTML(chart.symbol)} <b>·</b> ${escapeHTML(chart.mic === "XNAS" ? "Nasdaq" : chart.mic)}</small></span>
      ${icon("caret-down")}</button>
    <div class="segment" aria-label="Chart period">${["1W","1M","3M","All"].map(label =>
      `<button data-act="range" data-value="${label}" aria-pressed="${range === label}">${label}</button>`).join("")}
    </div></div>
    <div class="price-row"><strong>${sign}${closePrice(last[1])}</strong> <span>${escapeHTML(chart.currency)}</span>
      <span class="movement ${plus ? "" : "down"}">${icon(plus ? "arrow-up-right":"arrow-down-right")}
      ${plus ? "+" : "−"}${closePrice(Math.abs(change))} (${Math.abs(change / bars[0][1] * 100).toFixed(2)}%)</span>
    </div>
    <div class="chart-wrap"><canvas id="price-chart" tabindex="0" role="img"
      aria-label="${chartName} adjusted close, ${date(bars[0][0])} to ${date(last[0])}, ${chart.currency} ${closePrice(last[1])}. Use arrow keys to explore."></canvas>
      <output id="tooltip" hidden></output></div>
    <div class="metrics">
      <div><span>Period high</span><strong>${sign}${closePrice(Math.max(...closes))}</strong></div>
      <div><span>Period low</span><strong>${sign}${closePrice(Math.min(...closes))}</strong></div>
      <button data-act="rsi"><span>RSI 14 · Paper ${icon("info")}</span>
        <strong>${chart.rsi == null ? "Flat" : chart.rsi.toFixed(2)}</strong></button>
      <div><span>Last close</span><strong>${date(last[0])}</strong></div>
    </div>`;
}

function drawPrice() {
  const canvas = $("#price-chart");
  if (!canvas) return;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const bars = series(), ratio = window.devicePixelRatio || 1;
  const sign = currencySign(data.charts[selectedChart].currency);
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  const c = canvas.getContext("2d");
  c.scale(ratio, ratio);
  const ink = getComputedStyle(document.documentElement);
  const line = ink.getPropertyValue("--plot"), top = 14, bottom = h - 34, right = w - 63;
  const closes = bars.map(v => v[1]);
  const low = Math.min(...closes), high = Math.max(...closes);
  const step = Math.max(0.01, (high - low) / 4);
  const unit = 10 ** Math.floor(Math.log10(step));
  const tick = [1, 2, 2.5, 5, 10].map(x => x * unit).find(x => x >= step * .8) || step;
  const lo = Math.floor(low / tick) * tick;
  const hi = Math.max(lo + tick, Math.ceil(high / tick) * tick);
  const x = idx => 2 + (right - 2) * idx / (bars.length - 1);
  const y = val => top + (hi-val)/(hi-lo)*(bottom-top);
  const tooltip = $("#tooltip");
  let active = null;
  function paint(idx) {
    active = idx;
    c.clearRect(0, 0, w, h);
    c.lineWidth = 1;
    c.font = '500 12px "DM Sans", sans-serif';
    c.textBaseline = "middle";
    c.textAlign = "right";
    c.fillStyle = ink.getPropertyValue("--muted");
    for (let val = lo; val <= hi + tick * .01; val += tick) {
      c.beginPath();
      c.strokeStyle = ink.getPropertyValue("--grid");
      c.setLineDash([4, 5]);
      c.moveTo(0, y(val)); c.lineTo(right + 4, y(val)); c.stroke();
      if (Math.abs(y(val)-y(bars.at(-1)[1])) > 21) {
        c.fillText(sign + Number(val.toFixed(2)), w - 3, y(val));
      }
    }
    c.setLineDash([]);
    const ticks = Math.min(bars.length, w < 480 ? 4 : 6);
    for (let i = 0; i < ticks; i++) {
      const ix = Math.round(i * (bars.length - 1)/(ticks-1));
      c.textAlign = i === 0 ? "left" : "center";
      c.fillText(date(bars[ix][0]), x(ix), h - 10);
    }
    const path = new Path2D();
    bars.forEach((bar, i) => path.lineTo(x(i), y(bar[1])));
    const area = new Path2D(path);
    area.lineTo(right, bottom); area.lineTo(2, bottom); area.closePath();
    const gradient = c.createLinearGradient(0, top, 0, bottom);
    gradient.addColorStop(0, "rgba(135,222,91,0.36)");
    gradient.addColorStop(1, "rgba(151,228,100,0.015)");
    c.fillStyle = gradient;
    c.fill(area);
    c.lineJoin = "round"; c.lineCap = "round";
    c.strokeStyle = line; c.lineWidth = 2.6;
    c.stroke(path);
    const last = y(bars.at(-1)[1]);
    c.fillStyle = ink.getPropertyValue("--badge");
    c.beginPath(); c.roundRect(w - 54, last - 12, 54, 24, 6); c.fill();
    c.fillStyle = ink.getPropertyValue("--badgeText"); c.textAlign = "center";
    c.font = '700 11.5px "DM Sans", sans-serif';
    c.fillText(sign+closePrice(bars.at(-1)[1]), w - 27, last);
    if (idx !== null) {
      c.lineWidth = 1; c.setLineDash([3,4]);
      c.beginPath(); c.moveTo(x(idx), top); c.lineTo(x(idx), bottom); c.stroke();
      c.setLineDash([]);
      tooltip.textContent = `${date(bars[idx][0])}  ·  ${sign}${closePrice(bars[idx][1])}`;
      tooltip.hidden = false;
      tooltip.style.left = Math.max(72, Math.min(w - 72, x(idx))) + "px";
      tooltip.style.top = Math.max(-18, y(bars[idx][1])-49) + "px";
    } else tooltip.hidden = true;
    const i = idx ?? bars.length - 1;
    c.fillStyle = line;
    c.beginPath(); c.arc(x(i),y(bars[i][1]),5,0,2*Math.PI); c.fill();
    c.strokeStyle = ink.getPropertyValue("--surface"); c.lineWidth = 2; c.stroke();
  }
  paint(null);
  canvas.onpointermove = e => paint(Math.min(bars.length-1, Math.max(0, Math.round((bars.length-1)*e.offsetX/right))));
  canvas.onpointerleave = canvas.onblur = () => paint(null);
  canvas.onkeydown = e => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      paint(Math.max(0, Math.min(bars.length-1, (active ?? bars.length - 1) + (e.key === "ArrowLeft" ? -1 : 1))));
    }
    if (e.key === "Escape") paint(null);
  };
}

function radar() {
  const vix = data.options?.vix;
  const hits = focused().length;
  return `<section class="card radar">
    <canvas id="radar" width="840" height="840" aria-hidden="true"></canvas>
    <h2>${icon("crosshair")} Options radar</h2>
    <div class="vix"><small>VIX close</small>
      <strong>${vix ? Number(vix.close).toFixed(2) : "—"}</strong>
      <small>${vix ? date(vix.session_date, true) : "Unavailable at cutoff"}</small>
    </div>
    <div class="opportunity">
      <h3>${vix ? `${hits} ${hits === 1 ? "strategy matches" : "strategies match"} VIX` : "Waiting for data"}</h3>
      <p>${contracts().length ? `${contracts().length} contracts · ${new Set(contracts().map(c => c.expiry)).size} expirations` : "No matching option chain at this cutoff"}</p>
    </div>
    <a href="#options" class="btn primary">Explore options ${icon("arrow-right")}</a>
  </section>`;
}

function drawRadar() {
  const c = $("#radar").getContext("2d");
  c.clearRect(0,0,840,840);
  c.save();
  c.translate(420,420);
  const tau = Math.PI*2;
  const sweep = -Math.PI * .32;
  const line = (x1,y1,x2,y2) => {
    c.beginPath(); c.moveTo(x1,y1); c.lineTo(x2,y2); c.stroke();
  };
  const disk = (x,y,r,stroke=false) => {
    c.beginPath(); c.arc(x,y,r,0,tau);
    if (stroke) c.stroke(); else c.fill();
  };
  const haze = c.createRadialGradient(0,0,0,0,0,403);
  haze.addColorStop(0,"#408341"); haze.addColorStop(.57,"#25552f85"); haze.addColorStop(1,"#234a2200");
  c.fillStyle = haze; disk(0,0,405);
  c.lineWidth = 1.5;
  for (let radius = 64; radius <= 385; radius += 64) {
    c.strokeStyle = `rgba(167,236,123,${.47-radius*.00086})`;
    disk(0,0,radius,true);
  }
  for (let i=0; i<192; i++) {
    const a = tau*i/192;
    const x = Math.cos(a), y = Math.sin(a);
    c.strokeStyle = i%4 ? "#a4db7340" : "#c7ff8b90";
    line(x*318,y*318,x*(i%4 ? 311 : 304),y*(i%4 ? 311 : 304));
    if (i%16 === 0) {
      c.strokeStyle = "#bbff8031"; line(0,0,x*384,y*384);
    }
  }
  const gradient = c.createConicGradient(sweep-1.52,0,0);
  gradient.addColorStop(0,"#8ef26100");
  gradient.addColorStop(.12,"#93ff5c29");
  gradient.addColorStop(.22,"#aeff60a8");
  gradient.addColorStop(.24,"#cbff88de");
  gradient.addColorStop(.241,"#cbff8800");
  c.fillStyle = gradient; disk(0,0,319);
  c.shadowColor = "#afff67"; c.shadowBlur = 14;
  c.strokeStyle = "#d1ff8f"; c.lineWidth = 3;
  line(0,0,319*Math.cos(sweep),319*Math.sin(sweep));
  for (const [x,y,r] of [[0,0,8],[-104,-137,9],[64,-157,6],[-172,70,7],[57,95,9],[-45,-53,4]]) {
    c.fillStyle = "#caff86"; disk(x,y,r);
    c.fillStyle = "#baff7b33"; disk(x,y,r*2.25);
    c.strokeStyle = "#aef17666"; c.lineWidth=1.5;
    if (r >= 7) disk(x,y,r*3.5,true);
  }
  c.restore();
}

function styleIcon(key) {
  const glyph = {long_call:"trend-up",long_put:"trend-down",cash_secured_put:"coins",covered_call:"shield-check"}[key];
  return `<span class="symbol ${key}">${icon(glyph)}</span>`;
}

function setupStatus(s) {
  if (s.matches == null) return `<span class="pill">No data</span>`;
  return s.matches ? `<span class="pill match">VIX match</span>` : `<span class="pill">Watching</span>`;
}

function watchList() {
  if (!strategies().length) return `<p class="empty">No verified setups in scope at this cutoff.</p>`;
  const rows = [...strategies()].sort((a,b) => Number(b.matches)-Number(a.matches));
  return `<div class="watch-table"><div class="watch-head">
      <span>Strategy</span><span>Outlook</span><span>VIX guide</span><span>Status</span><span></span>
    </div>${rows.map(s => `<button class="watch-row" data-act="setup" data-value="${s.key}">
      <span class="row-label">${styleIcon(s.key)}<span><b>${s.title}</b><small>${s.outlook} · VIX ${s.guide.toLowerCase()}</small></span></span>
      <span>${s.outlook}</span><span>${s.guide}</span><span>${setupStatus(s)}</span>
      ${icon("caret-right")}</button>`).join("")}</div>`;
}

function coverage() {
  function country(code, label) {
    const rows = data.venues.filter(r => r.country === code);
    if (!rows.length) return "";
    const priced = rows.reduce((n,row) => n+row.priced,0);
    const listed = rows.reduce((n,row) => n+row.total,0);
    return `<button class="country" data-act="market" data-value="${code}">
      <span class="country-flag" aria-hidden="true">${code === "US" ? "🇺🇸" : "🇨🇦"}</span>
      <span><b>${label}</b><small>${count(listed)} listings</small></span>
      <span class="count"><b>${count(priced)}</b><small>${priced === 1 ? "close" : "closes"}</small></span>
      ${icon("caret-right")}</button>`;
  }
  return `<section class="card coverage">
    <div class="row"><h2>Market coverage</h2><span class="pill ${data.coverage === "partial" ? "amber": ""}">${data.coverage === "partial" ? "Partial" : "Unavailable"}</span></div>
    ${country("US","United States")}${country("CA","Canada")}
    ${!data.venues.length ? '<p class="empty">No open venues in this snapshot.</p>' : ""}
    <button class="link coverage-link" data-act="gaps">Coverage details ${icon("arrow-right")}</button>
  </section>`;
}

function markets() {
  const filters = ["All", ...new Set(data.venues.map(v => v.country))];
  return `<section class="card market-list"><div class="row"><h2>Listings</h2><div class="segment">
    ${filters.map(f => `<button aria-pressed="${marketFilter === f}" data-act="filter" data-value="${f}">${f === "CA"?"Canada":f}</button>`).join("")}
    </div></div>
    <div class="filter-line"><label class="input-icon">${icon("magnifying-glass")}<input autocomplete="off" id="market-search" type="search" placeholder="Symbol or company" aria-label="Search listings"></label>
    <label><input type="checkbox" id="only-priced" checked> With closing prices</label></div>
    <div id="results"></div></section>`;
}

function listingResults() {
  const input = $("#market-search");
  if (!input) return;
  const query = input.value.toLowerCase().trim();
  const pricedOnly = $("#only-priced").checked;
  const venues = data.venues.filter(v=>marketFilter==="All" || marketFilter===v.country).map(v=>v.mic);
  const matches = data.assets.map((asset,index)=>({asset,index})).filter(({asset:a}) =>
    (!pricedOnly || a[4]) && venues.includes(a[2]) && (a[0]+" "+a[1]).toLowerCase().includes(query));
  const portion = matches.slice(page*20,(page+1)*20);
  $("#results").innerHTML = `<div class="result-head"><span>Symbol</span><span>Company</span><span>Listing MIC</span><span>Prior close</span><span></span></div>
    ${portion.map(({asset:a,index})=>`<button class="result" data-act="asset" data-value="${index}">
      <b>${escapeHTML(a[0])}</b><span>${escapeHTML(a[1])}</span><span>${escapeHTML(a[2])}</span>
      <span>${a[4] ? money(a[4])+" "+escapeHTML(a[3]): "Unavailable"}</span>${icon("caret-right")}</button>`).join("")}
    <div class="pagination"><span>${matches.length ? `${page*20+1}–${page*20+portion.length} of ${count(matches.length)}` : "No matching listings"}</span>
      <button data-act="prev" class="circle" aria-label="Previous page" ${page===0?"disabled":""}>${icon("caret-left")}</button>
      <button data-act="next" class="circle" aria-label="Next page" ${(page+1)*20>=matches.length?"disabled":""}>${icon("caret-right")}</button></div>
    <p class="note">Canadian prices reflect trading on the CSE. Select a listing to check its venue and currency.</p>`;
}

function sources() {
  const rows = new Map();
  for (const [id,url] of Object.entries(data.equity.teaching_urls||{})) {
    rows.set(id, {url, title: "Equity research", summary: data.equity.teaching_sources[id]});
  }
  for (const [id,record] of Object.entries(data.options?.sources||{})) {
    const equity = rows.get(id);
    rows.set(id,equity ? {...record,summary:equity.summary+" "+record.summary} : record);
  }
  return `<section class="card sources"><div class="row"><h2>Verified lessons</h2>
    <button class="link" data-act="gaps">Data coverage ${icon("arrow-right")}</button></div>
    ${Array.from(rows.entries()).sort(([a],[b])=>a.localeCompare(b)).map(([id,r])=>
      `<a class="source" target="_blank" rel="noopener noreferrer" href="${escapeHTML(r.url)}">
        <span class="lesson">${escapeHTML(id)}</span>
        <span><b>${escapeHTML(r.title)}</b>${r.published_at?`<small>${date(r.published_at,true)}</small>`:""}
        <p>${escapeHTML(r.summary)}</p></span>${icon("arrow-up-right")}</a>`).join("")}
    ${rows.size ? "" : '<div class="empty">See the brief for evidence available at this cutoff.</div>'}
  </section>`;
}

const rationale = {
  long_call: "Allow time for the move. Compare the debit against the rise needed to break even.",
  long_put: "Compare the premium at risk with the drop needed to break even by expiry.",
  cash_secured_put: "Compare the cost of acquiring shares after credit with the full cash needed on assignment.",
  covered_call: "Compare income with the price you would accept for your shares before the next catalyst."
};

function activeSetup() {
  return strategies().find(s => s.key === strategy) || focused()[0] || strategies()[0];
}

function optionsPage() {
  const s = activeSetup(), o = data.options;
  if (!s) return `<section class="card empty"><h2>No options screen at this cutoff</h2>
    <p>${escapeHTML(o?.gaps?.join(" ") || "The options lessons were verified after this snapshot.")}</p>
    <button class="btn" data-act="date">Choose snapshot</button></section>`;
  const rows = contracts().filter(c=>c.right===s.right);
  const sign = currencySign(o.underlying?.currency);
  const dates = [...new Set(rows.map(c=>c.expiry))].sort();
  const covered = s.key === "covered_call";
  if (!dates.includes(expiry)) expiry = covered ? dates[0] : dates.at(-1);
  const canReview = s.matches && rows.length && o.rationale_available;
  return `<div class="options-layout"><section class="card setup-list"><h2>Strategies</h2>
      <p>VIX close · ${o.vix ? Number(o.vix.close).toFixed(2) : "Unavailable"}</p>
      ${strategies().map(item => `<button data-act="setup" data-value="${item.key}" aria-pressed="${item.key===s.key}">
        ${styleIcon(item.key)}<span><b>${item.title}</b><small>${item.outlook} · ${item.guide}</small></span>${icon("caret-right")}</button>`).join("")}
      <button class="link" data-act="gaps">Coverage details ${icon("arrow-right")}</button></section>
    <section class="card chain">
      <div class="row"><h2>${s.title}</h2>${setupStatus(s)}</div>
      <p>${rationale[s.key]} ${s.condition}
      <a class="link" target="_blank" rel="noopener noreferrer" href="${escapeHTML(o.sources[s.lesson].url)}">${s.lesson} ${icon("arrow-up-right")}</a></p>
      ${!s.matches ? `<p class="notice">Review paused. The volatility guide for this setup is ${s.guide.toLowerCase()}.</p>` : ""}
      ${rows.length ? `<div class="row quote-head">
        <div><h3>${escapeHTML(o.underlying.ticker)} · ${sign}${money(o.underlying.spot)} ${escapeHTML(o.underlying.currency)}</h3>
        <small>${escapeHTML(o.underlying.mic)} · ${date(o.session,true)} close</small></div>
        ${canReview ? `<button data-act="review" class="btn primary">Find a paper trade ${icon("arrow-right")}</button>`:""}</div>
      <div class="expiries"><span>Expiry</span>${dates.map(day=>`<button data-act="expiry" data-value="${day}" aria-pressed="${day===expiry}">${date(day,true)}</button>`).join("")}</div>
      ${contractTable(s, rows.filter(c=>c.expiry===expiry))}
      <p class="note">${s.side==="Buy"?"Ask × 100":"Bid × 100"} for one contract before fees. ${covered?"Break-even uses the underlying close. ":""}
        Prior-close sample captured ${eastern(o.chain_at)} from ${escapeHTML(o.quote_source)}. Select a strike to compare expiries.</p>` :
        `<div class="empty">No verified ${s.right} quotes for this snapshot.
          <p>The free feed releases the prior close at 9:30:01 AM ET. Morning briefs stay frozen.</p>
          ${data.can_collect ? '<button class="btn primary" data-act="collect">Collect prior-close quotes</button>' : ""}
          <p id="collect-status" role="status"></p></div>`}
      <div class="evidence"><h3>Why this setup?</h3><p>${escapeHTML(o.sources[s.lesson].summary)}</p>
      <p>${!o.rationale_available ? "The worked comparisons were verified later." : covered ? "The worked example used a quiet window ahead of earnings and accepted less premium to preserve upside." :
        "The examples usually gave the thesis more time. The longest captured expiry is shown first."}</p></div>
      ${!o.vix ? '<p class="notice">A verified VIX close is required to review a trade.</p>' : ""}
    </section></div>`;
}

function contractTable(s, rows) {
  const sign = currencySign(data.options.underlying.currency);
  const buying = s.side === "Buy";
  const secured = s.key === "cash_secured_put";
  return `<div class="table-frame"><table><thead><tr><th>Strike</th><th>Bid</th><th>Ask</th><th>Delta</th>
    <th>${buying ? "Debit" : "Credit"}</th><th>${secured?"Net cost / share":"Break-even"}</th></tr></thead>
    <tbody>${rows.sort((a,b)=>a.strike-b.strike).map(c=>{
      const price = Number(buying ? c.ask : c.bid);
      const basis = s.key==="covered_call" ? Number(data.options.underlying.spot) : Number(c.strike);
      return `<tr><td><button data-act="strike" data-value="${Number(c.strike)}">${sign}${money(c.strike)}</button></td>
        <td>${money(c.bid)}</td><td>${money(c.ask)}</td><td>${c.delta===null?"—":Number(c.delta).toFixed(3)}</td>
        <td>${sign}${money(price*100)}</td><td>${sign}${money(basis+(s.key==="long_call"?price:-price))}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

const dialog = $("dialog");
function modal(title, body, wide = false) {
  dialog.classList.toggle("wide",wide);
  $("#dialog-body").innerHTML = `<div class="row dialog-head"><h2 id="dialog-title">${escapeHTML(title)}</h2>
    <button class="circle" data-act="close" aria-label="Close">${icon("x")}</button></div>${body}`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  (dialog.querySelector("input") || dialog.querySelector("button")).focus({preventScroll:true});
}
function download(name, value) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([value], {type:"text/plain;charset=utf-8"}));
  a.download = `northline-${name}-${data.at.slice(0,10)}.txt`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function chooseDate() {
  modal("Research snapshots", `<p>Morning briefs use the 8:45 AM cutoff. Research views include later observations up to the regular close. All times are Eastern.</p>
    ${data.scans.map((scan,index) => `<button class="choice" data-act="view" data-value="${index}">
      <span><b>${date(scan.at,true)}</b><small>${scan.label} · ${eastern(scan.at,true)}</small></span>
      ${icon(index === view ? "check-circle" : "caret-right")}</button>`).join("")}`);
}
function find(query) {
  const q = query.trim().toLowerCase();
  const matches = data.assets.map(([ticker,name],index)=>({index,label:(ticker+" "+name).toLowerCase()}))
    .filter(a => a.label.includes(q)).sort((a,b) => a.label.indexOf(q)-b.label.indexOf(q)).slice(0,9);
  $("#suggestions").innerHTML = matches.map(({index}) => {
    const [ticker, name, mic, currency, price] = data.assets[index];
    return `<button class="choice" data-act="asset" data-value="${index}">
      <span><b>${escapeHTML(ticker)} · ${escapeHTML(mic)}</b><small>${escapeHTML(name)}</small></span>
      ${price ? money(price)+" "+escapeHTML(currency) : icon("caret-right")}</button>`;
  }).join("") || '<p class="empty">No matching listings</p>';
}
function search() {
  if (!data || dialog.open) return;
  modal("Search symbols",`<label class="input-icon">${icon("magnifying-glass")}<input type="search" id="query"
    aria-label="Company or symbol" placeholder="Company or symbol" autocomplete="off"></label><div id="suggestions"></div>`);
  find("");
}
function showAsset(index) {
  const [ticker,name,mic,currency,price,venue] = data.assets[index];
  const chart = data.charts.findIndex(c=>c.symbol===ticker && c.mic===mic && c.currency===currency);
  const listing = data.venues.find(v=>v.mic===mic);
  modal(ticker, `<h3>${escapeHTML(name)}</h3><p>${escapeHTML(listing.name)} · ${escapeHTML(mic)} · ${escapeHTML(currency)}</p>
    <div class="notice"><b>${price ? money(price)+" "+escapeHTML(currency) : "Close unavailable"}</b>
      <small>${date(listing.session,true)}${price ? " · "+escapeHTML(venue || mic) + " close" : ""}</small>
      ${price && listing.country==="CA"?"<p>Price reflects only trades on the Canadian Securities Exchange.</p>":""}</div>
    ${chart===-1 ? "<p>Verified daily history unavailable. This directory listing alone cannot qualify an equity.</p>" :
    `<p>${data.charts[chart].history.length} consecutive split-adjusted closes. Equity rules are in calibration.</p>
    <button class="btn primary" data-act="show-chart" data-value="${chart}">View price chart ${icon("chart-line")}</button>`}`);
}
function showGaps() {
  const gaps = [...data.gaps, ...(data.options?.gaps || [])];
  modal("Market coverage",`<p>${data.captured ? "Captured "+eastern(data.captured) : "No valid capture"}. Prices are prior closes. Market coverage and eligibility are separate checks.</p>
    <div class="table-frame"><table><thead><tr><th>Listing MIC</th><th>Listings</th><th>Closes</th></tr></thead>
    <tbody>${data.venues.map(v=>`<tr><td>${escapeHTML(v.mic)}</td><td>${count(v.total)}</td><td>${count(v.priced)}</td></tr>`).join("")}</tbody></table></div>
    <ul>${gaps.map(g=>`<li>${escapeHTML(g)}</li>`).join("")}</ul>
    <button class="link" data-act="brief">Read the full brief ${icon("arrow-right")}</button>`);
}
function compare(strike) {
  const s = activeSetup(), buy = s.side === "Buy";
  const sign = currencySign(data.options.underlying.currency);
  const rows = contracts().filter(c => Number(c.strike)===strike && c.right===s.right).sort((a,b) => a.expiry.localeCompare(b.expiry));
  modal(`${s.title} · ${sign}${money(strike)}`,`<p>${escapeHTML(data.options.underlying.ticker)} · ${escapeHTML(data.options.underlying.currency)} · ${date(data.options.session,true)} close. One contract at ${buy?"ask":"bid"}, before fees.</p>
    <div class="table-frame"><table><thead><tr><th>Expiry</th><th>Days</th><th>Spread</th><th>${buy?"Debit":"Credit"}</th></tr></thead>
      <tbody>${rows.map(c => `<tr><td>${date(c.expiry,true)}</td>
        <td>${Math.round((Date.parse(c.expiry)-Date.parse(data.options.day))/86400000)}</td>
        <td>${sign}${money(c.ask-c.bid)}</td><td>${sign}${money(100*(buy?c.ask:c.bid))}</td></tr>`).join("")}</tbody>
    </table></div><p>${rationale[s.key]}</p>
    <p>${buy?"The entire debit is at risk.":s.key==="covered_call"?"Keep 100 shares available throughout. Shares can be called away early.":"Full cash obligation on assignment is "+sign+money(100*strike)+"."}</p>`);
}

function reviewForm() {
  const s = activeSetup(), o = data.options;
  const unit = escapeHTML(o.underlying.currency);
  const put = s.key==="cash_secured_put", covered = s.key==="covered_call";
  const target = put ? "Highest purchase strike" : covered ? "Lowest sale strike" : "Forecast price at expiry";
  function number(name,label) {
    return `<label>${label}<input name="${name}" autocomplete="off" inputmode="${name==="shares"?"numeric":"decimal"}" required maxlength="15"></label>`;
  }
  modal(s.title + " review", `<p>${escapeHTML(o.underlying.ticker)} · ${date(o.session,true)} close · One paper contract in ${unit}.
    Use only evidence known by ${eastern(data.at)}. The comparison considers all captured expiries.</p>
    <form id="review-form" autocomplete="off">
      <label>Observed setup<select name="pattern" required><option value="">Choose a verified pattern</option>
        ${s.patterns.map(p=>`<option>${escapeHTML(p)}</option>`).join("")}</select></label>
      <div class="fields">
        ${number("target",target)}
        <label>${covered?"Last quiet day before catalyst":"Earliest acceptable expiry"}<input type="date" name="horizon" required min="${new Date(Date.parse(o.day)+86400000).toISOString().slice(0,10)}"></label>
        ${number("loss_limit","Maximum loss in "+unit)}${number("entry_fee","Total entry fee in "+unit)}
        ${put ? number("reserved_cash","Cash reserved in "+unit) : covered ? number("shares","Unencumbered shares") : ""}
      </div>
      <label>When will you exit or reassess?<input name="exit" required maxlength="180" placeholder="Your exit plan"></label>
      ${covered?`<label class="check"><input type="checkbox" name="iv_falling" required>I verified that implied volatility is high and declining, and checked the next catalyst.</label>`:""}
      <label class="check"><input type="checkbox" name="confirmed" required>I verified the pattern, fundamentals and flows for this view and accept the quoted premiums.
        ${put?"I would buy 100 shares on assignment and keep the full cash available.":covered?"I will keep 100 shares available and accept an early sale.":"I can lose the full premium."}</label>
      <small>Inputs stay in this session. Paper research only. No orders.</small>
      <p role="alert" id="form-error" hidden></p>
      <button class="btn primary">Compare contracts ${icon("arrow-right")}</button>
    </form>`,true);
}

async function evaluatePaper(form) {
  const button = form.querySelector("button");
  button.disabled = true;
  const error = $("#form-error");
  error.hidden = true;
  const values = Object.fromEntries(new FormData(form));
  const inputs = {...values, at:data.at, chain_id:data.options.chain_id, vix_at:data.options.vix.observed_at,
    strategy:activeSetup().key, confirmed:!!values.confirmed, iv_falling:!!values.iv_falling};
  try {
    const response = await fetch("/api/review", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(inputs)});
    const result = await response.json();
    if (!dialog.open || !form.isConnected) return;
    if (!response.ok) throw new Error(result.error || "Review unavailable.");
    currentReview = {inputs, result};
    showRecommendation(result);
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
    button.disabled = false;
  }
}
function showRecommendation(r) {
  const t = escapeHTML;
  const sign = currencySign(r.currency);
  modal("Paper recommendation",`<div id="recommendation">
    <small>${t(r.strategy)} · ${t(r.lesson)} · ${t(r.currency)} · ${t(r.mic)}</small>
    <h3>${t(r.action)} ${r.quantity} ${t(r.ticker)} ${sign}${money(r.strike)} ${t(r.right)} · ${date(r.expiry,true)}</h3>
    <p>${t(r.option_symbol)} · ${sign}${money(r.price)} per share at ${eastern(r.quote_at)}. Historical quote only.</p>
    <div class="notice">${t(r.flow)} ${sign}${t(r.net)} · Break-even ${sign}${t(r.breakeven)} · Maximum loss ${sign}${t(r.max_loss)}</div>
    <h3>Why this contract?</h3><p>${t(r.pattern)}. ${t(r.reason)}</p>
    <p>${t(r.risk)}</p><p>Exit plan · ${t(r.exit)}</p>
    ${r.alternatives.length?`<h3>Other eligible comparisons</h3>
      <div class="table-frame"><table><thead><tr><th>Expiry</th><th>Strike</th><th>${t(r.flow)}</th><th>Max loss</th><th>Break-even</th></tr></thead>
      <tbody>${r.alternatives.map(c=>`<tr><td>${date(c.expiry,true)}</td><td>${sign}${money(c.strike)}</td>
        <td>${sign}${t(c.net)}</td><td>${sign}${t(c.max_loss)}</td><td>${sign}${t(c.breakeven)}</td></tr>
        <tr class="alternative"><td colspan="5"><b>${t(c.option_symbol)}</b> · ${t(c.reason)}</td></tr>`).join("")}</tbody></table></div>`:""}
    <p class="note">Conditional simulation as of ${eastern(data.at)}. Includes your entry fee. Excludes future fees, slippage and taxes. No order or fill.</p></div>
    <button class="btn primary" data-act="save-plan">${icon("download-simple")} Save paper plan</button>`,true);
}

async function collect(button) {
  button.disabled = true;
  const status = $("#collect-status");
  status.textContent = "Checking the free feed…";
  try {
    const response = await fetch("/api/collect", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({market_id:data.options.market_id})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    if (button.isConnected) await load(0);
  } catch (err) {
    status.textContent = err.message || "Collection unavailable.";
    button.disabled = false;
  }
}

function navigate(name) {
  if (dialog.open) dialog.close();
  if (currentPage() === name) render();
  else location.hash = name;
}
document.addEventListener("click", e => {
  if (e.target===dialog) {
    const box = dialog.getBoundingClientRect();
    if (e.clientX<box.left || e.clientX>box.right || e.clientY<box.top || e.clientY>box.bottom) dialog.close();
    return;
  }
  const button = e.target.closest("[data-act]");
  if (!button) return;
  const {act,value} = button.dataset;
  if (!data && !["theme","retry"].includes(act)) return;
  switch (act) {
    case "retry": load(0); break;
    case "collect": collect(button); break;
    case "theme": {
      const dark = !document.documentElement.classList.contains("dark");
      theme(dark);
      try { localStorage.setItem("theme",dark?"dark":"light"); } catch {}
      break;
    }
    case "date": chooseDate(); break;
    case "view": dialog.close(); load(Number(value)); break;
    case "brief": modal("Research brief",`<button class="btn primary" data-act="download">${icon("download-simple")}Download text</button>
      <pre>${escapeHTML(data.brief)}</pre>`,true); break;
    case "download": download("brief",data.brief); break;
    case "close": dialog.close(); break;
    case "gaps": showGaps(); break;
    case "search": search(); break;
    case "asset": showAsset(Number(value)); break;
    case "chart-asset": {
      const chart = data.charts[selectedChart];
      showAsset(data.assets.findIndex(a=>a[0]===chart.symbol && a[2]===chart.mic && a[3]===chart.currency));
      break;
    }
    case "show-chart": selectedChart=Number(value); navigate("overview"); break;
    case "rsi": modal("Standard 14-day Wilder RSI",
      `<p>Paper observation only. Based on ${data.charts[selectedChart].history.length} consecutive split-adjusted daily closes, regardless of the chart range.</p>
      <p>The modified accumulation formula remains unverified. Standard RSI has zero weight in eligibility and contract selection.</p>`); break;
    case "range": range=value; render(); $(`[data-act="range"][data-value="${value}"]`).focus({preventScroll:true}); break;
    case "setup": strategy=value; expiry=null; navigate("options"); break;
    case "market": marketFilter=value; page=0; navigate("markets"); break;
    case "filter":
      marketFilter=value;
      document.querySelectorAll('[data-act="filter"]').forEach(b=>b.setAttribute("aria-pressed",b===button));
      page=0; listingResults(); break;
    case "prev": case "next":
      page+=act==="prev"?-1:1; listingResults(); $("#results").scrollIntoView({block:"start"}); break;
    case "expiry": expiry=value; render(); break;
    case "strike": compare(Number(value)); break;
    case "review": reviewForm(); break;
    case "save-plan": download("paper-plan",`Northline · Paper recommendation\n${$("#recommendation").innerText}\n\nReview inputs\n${JSON.stringify(currentReview.inputs,null,2)}\n`); break;
  }
});
document.addEventListener("submit", e=>{
  if (e.target.id==="review-form") {
    e.preventDefault();
    evaluatePaper(e.target);
  }
});
document.addEventListener("input", e=>{
  if (e.target.id==="query") find(e.target.value);
  if (["market-search","only-priced"].includes(e.target.id)) {page=0; listingResults();}
});
document.addEventListener("keydown", e=>{
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase()==="k") {e.preventDefault(); search();}
  if (e.key==="Enter" && e.target.id==="query") {
    e.preventDefault();
    $("#suggestions button")?.click();
  }
});
window.addEventListener("hashchange",()=>{
  dialog.close();
  page=0;
  render();
  window.scrollTo(0,0);
});
let darkMode = false;
try { darkMode = localStorage.getItem("theme")==="dark"; } catch {}
theme(darkMode);
document.fonts.ready.then(()=>{ if(data) drawPrice(); });
load(0);
