"use strict";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const copy = (value) => structuredClone(value);
const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const pct = (value, digits=2) => Number.isFinite(value) ? `${(value * 100).toFixed(digits)}%` : "—";
const number = (value, digits=2) => Number.isFinite(value) ? value.toLocaleString(undefined, {maximumFractionDigits:digits}) : "—";
const money = (value) => Number.isFinite(value) ? new Intl.NumberFormat(undefined, {style:"currency",currency:"USD",maximumFractionDigits:2}).format(value) : "—";
const get = (object, path) => path.split(".").reduce((o,k) => o[k], object);
function set(object, path, value) { const keys=path.split("."); const last=keys.pop(); keys.reduce((o,k) => o[k],object)[last]=value; }
const state = {configuration:null, configurations:[], data:[], history:[], specs:{}, valid:false, dirty:false,
  jsonDirty:false, job:null, selected:null, chartField:"nav_usd", chartHidden:new Set(), result:null, descriptionRequest:0,
  checked:new Set(), trash:[], showTrash:false, backendCompatible:false, recommendedAction:false, jobStayOnWorkspace:false,
  preview:{enabled:false,inFlight:false,pending:false,timer:null,revision:0,completedRevision:-1,result:null,chartField:"nav_usd",chartHidden:new Set(),savedKey:null,savingKey:null}};
let descriptionTimer;

async function api(path, body) {
  const options = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-Quanttrade-Token":$('meta[name="api-token"]').content},body:JSON.stringify(body)};
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) {const error=new Error(result.error || `Request failed (${response.status})`);error.status=response.status;error.body=result;throw error;}
  return result;
}

function message(text, kind="error") {
  const element=$("#global-message");
  element.textContent=text; element.className=`notice ${kind}`;
  if (!text) element.classList.add("hidden");
}

function view(name) {
  if (!["workspace","data","results"].includes(name)) name="workspace";
  if(state.job && state.job.status!=="running") $("#job-panel").classList.add("hidden");
  $$(".view").forEach(el=>el.classList.toggle("hidden",el.id!==`view-${name}`));
  $$(".nav-button").forEach(el=>{el.classList.toggle("active",el.dataset.view===name); if(el.dataset.view===name) el.setAttribute("aria-current","page"); else el.removeAttribute("aria-current");});
  $("#breadcrumb").textContent={workspace:"Workspace / Strategy",data:"Workspace / Data library",results:"Workspace / Results"}[name];
  if (location.hash!==`#${name}`) history.replaceState(null,"",`#${name}`);
  if(name==="workspace" && state.preview.enabled)queuePreview();
  if(name==="workspace" && state.preview.result && $("#preview-chart"))drawChart("preview");
}

function buttons() {
  const busy=state.job?.status==="running";
  $("#run-study").disabled=!state.backendCompatible || busy || state.preview.inFlight || !state.valid || state.jsonDirty;
  $("#save-config").disabled=!state.backendCompatible || !state.valid || state.jsonDirty;
  $("#run-study").innerHTML=busy ? "Study in progress…" : $("#action").value==="diagnostic" ? "Run diagnostic <span aria-hidden='true'>→</span>" : "Run study <span aria-hidden='true'>→</span>";
  $("#config-state").textContent=state.jsonDirty ? "Unapplied JSON edits" : state.dirty ? "Unsaved edits" : state.configuration?.illustrative ? "Illustrative settings" : "Research configuration";
  $("#json-state").textContent=state.jsonDirty ? "Apply or discard before running" : "In sync with the form";
  $("#delete-selected").disabled=!state.backendCompatible || busy || !state.checked.size || state.showTrash;
  $("#clear-refused").disabled=!state.backendCompatible || busy || !state.history.some(r=>r.status==="refused" && !r.parent_id && r.deletable);
  $("#preview-once").disabled=!state.backendCompatible || busy || state.preview.inFlight || !state.valid || state.jsonDirty;
  $("#preview-live").disabled=!state.backendCompatible;
  $("#preview-save").disabled=!freshPreview() || busy || state.preview.inFlight || state.preview.savedKey===state.preview.result?.preview.key;
  $("#preview-save").textContent=state.preview.savedKey && state.preview.savedKey===state.preview.result?.preview.key ? "Saved" : "Save this backtest";
}

function configurationOptions(selected="default") {
  $("#config-select").innerHTML=state.configurations.map(c=>`<option value="${escape(c.id)}">${escape(c.title)} · ${escape(c.source)}</option>`).join("");
  $("#config-select").value=selected;
}

function fillConfiguration(configuration) {
  state.configuration=copy(configuration); state.valid=false; state.dirty=false; state.jsonDirty=false;
  state.warmupAutoAdjusted=false;
  invalidatePreview();
  $$("[data-path]").forEach(input=>{
    const value=get(configuration,input.dataset.path);
    if(input.type==="checkbox") input.checked=value;
    else input.value=typeof value==="number" ? Number((value * Number(input.dataset.scale || 1)).toFixed(10)) : value;
  });
  const weight=(configuration.assets.SPY || 0)*100;
  $("#spy-weight").value=weight; allocationLabels(weight);
  stages(); syncJSON(); readiness(); strategyVisibility();ruleHelp();describeNow(); buttons();
}

function allocationLabels(weight) { $("#spy-label").textContent=`SPY ${number(weight)}%`; $("#qqq-label").textContent=`QQQ ${number(100-weight)}%`; }
function strategyVisibility() {
  const buy=state.configuration.strategy==="buy_hold";
  $("#volatility-settings").classList.toggle("hidden",buy);
  $("#signal").disabled=buy;$("#initial").disabled=buy;
  $("#initial").value=buy?100:state.configuration.initial_exposure*100;
}
function syncJSON() { if(!state.jsonDirty) $("#config-json").value=JSON.stringify(state.configuration,null,2); }
function changed() {state.dirty=true;state.valid=false;state.descriptionRequest++;invalidatePreview();syncJSON();strategyVisibility();readiness();ruleHelp();buttons();clearTimeout(descriptionTimer);descriptionTimer=setTimeout(describeNow,250);}

async function describeNow() {
  const request=++state.descriptionRequest;
  const error=$("#config-error");
  try {
    const result=await api("/api/describe",state.configuration);
    if(request!==state.descriptionRequest) return;
    state.valid=true; $("#description").textContent=result.description; error.classList.add("hidden");
    queuePreview();
  } catch(e) {
    if(request!==state.descriptionRequest) return;
    state.valid=false; error.textContent=e.message; error.classList.remove("hidden");
    $("#description").textContent="Review the configuration fields below before running this study.";
    $("#preview-status").textContent="Fix the configuration above before updating the preview.";
  }
  buttons();
}

function stages() {
  const p=state.configuration.parameters;
  $("#stage-list").innerHTML=p.thresholds.map((level,i)=>`<div class="stage-row"><span class="stage-label">Stage ${i+1}</span><input type="number" min="0.1" step="0.1" aria-label="Stage ${i+1} index level" data-stage="${i}" data-stage-field="thresholds" value="${Number(level)}"><input type="number" min="0" max="100" step="1" aria-label="Stage ${i+1} exposure percent" data-stage="${i}" data-stage-field="targets" value="${Number((p.targets[i]*100).toFixed(8))}"><button class="remove-stage" data-remove-stage="${i}" aria-label="Remove stage ${i+1}" ${p.thresholds.length===1?"disabled":""}>×</button></div>`).join("");
}

function requiredSymbols() {
  const c=state.configuration;
  const signals=c.strategy==="buy_hold" ? [] : c.signal==="max(VIX,VXN)" ? ["VIX","VXN"] : [c.signal];
  return [...new Set([...Object.keys(c.assets),...c.benchmarks,...signals])];
}

function readiness() {
  if(!state.configuration) return;
  const required=requiredSymbols();
  let ready=0;
  $("#readiness-list").innerHTML=required.map(symbol=>{
    const item=state.data.find(d=>d.symbol===symbol);
    const good=item?.status==="stored" && item?.authorization==="documented";
    ready+=good ? 1 : 0;
    return `<div class="readiness-line"><span><span class="symbol-icon">${escape(symbol)}</span>${escape(symbol)}</span><span class="badge ${good?"green":"amber"}">${!item || item.status!=="stored"?"Needs data":good?"Stored · permission recorded":"Permission unresolved"}</span></div>`;
  }).join("");
  const badge=$("#readiness-badge");badge.textContent=`${ready}/${required.length} source permissions recorded`;badge.className=`badge ${ready===required.length?"green":"amber"}`;
}

function dataCards() {
  $("#data-count").textContent=state.data.filter(d=>d.status==="stored").length;
  $("#data-cards").innerHTML=state.data.map(d=>`<section class="card data-card"><div class="data-card-title"><h2>${escape(d.symbol)}</h2><span class="badge ${d.status==="stored"?"green":"amber"}">${d.status==="stored"?"Stored locally":"Needs attention"}</span></div><p class="quiet">${escape(d.provider || "No usable snapshot")}</p><div class="data-details"><div><small>First observation</small><strong>${escape(d.first_date || "—")}</strong></div><div><small>Latest observation</small><strong>${escape(d.last_date || "—")}</strong></div><div><small>Daily observations</small><strong>${number(d.rows,0)}</strong></div><div><small>Source permission</small><strong>${d.authorization==="documented"?"Documented":"Unresolved"}</strong></div></div>${d.update_check_due?'<p class="notice">An update check is due. This does not imply a gap in a historical interval.</p>':""}${d.authorization_issue || d.error?`<details><summary>Source findings</summary><p class="quiet">${escape(d.authorization_issue || d.error)}</p></details>`:""}${d.snapshot?`<details><summary>Snapshot identifier</summary><p class="quiet">${escape(d.snapshot)}</p></details>`:""}</section>`).join("");
  readiness();
}

const actionHelp={backtest:"Daily strategy plus the configured buy-and-hold benchmarks on the same interval. Requires documented source-use evidence.",diagnostic:"Software diagnostic using existing local snapshots only. Missing source-use evidence remains a warning, not a permission grant. All data-integrity checks still apply; output is marked DIAGNOSTIC ONLY and is not accepted research.",validate:"Checks data, source evidence and coverage without generating performance.",compare:"Compare your current strategy with the other supported strategy using the same basket and assumptions.",sweep:"Explore the declared parameter grid; results are exploratory and do not select a winner.",evaluate:"Evaluate a single preselected configuration on the chronological holdout.",optimize:"Choose parameters using training data only, then freeze them for the holdout.","walk-forward":"Select on training windows, evaluate subsequent nonoverlapping test windows. Fresh account per fold.",robustness:"Inspect costs, nearby parameters, execution timing and historical subperiods without selecting a winner."};
function actionChanged() {
  const action=$("#action").value;
  $("#action-help").textContent=actionHelp[action];
  const preset={sweep:"sweep",optimize:"holdout",evaluate:"evaluate","walk-forward":"walk-forward",robustness:"robustness"}[action];
  $("#spec-details").classList.toggle("hidden",!preset);
  $("#experiment-json").value=preset ? JSON.stringify(state.specs[preset] || {},null,2) : "";
  $("#diagnostic-note").classList.toggle("hidden",action!=="diagnostic");
  $("#workflow-recommendation").textContent=state.recommendedAction ? "Diagnostic mode is preselected because local snapshots exist but source-use evidence remains unresolved. It does not grant data rights." : "";
  buttons();
}

async function save() {
  if(!state.valid || state.jsonDirty) return;
  try {
    const saved=await api("/api/configurations",{title:$("#config-name").value,configuration:state.configuration});
    state.configurations.push(saved); configurationOptions(saved.id);state.dirty=false;buttons();
    message("Saved a new local configuration version. Existing files were preserved.","success");
  } catch(e) {message(e.message);}
}

async function startJob(options={}) {
  if(!state.valid || state.jsonDirty) return;
  const action=options.action || $("#action").value;
  try {
    const payload={action,configuration:options.configuration || state.configuration};
    if(["sweep","evaluate","optimize","walk-forward","robustness"].includes(action)) payload.specification=JSON.parse($("#experiment-json").value);
    state.jobStayOnWorkspace=options.stayOnWorkspace===true;
    state.job={status:"running"}; buttons();
    state.job=await api("/api/jobs",payload);message("");showJob(state.job);pollJob(state.job.id);
  } catch(e) {state.job=null;state.preview.savingKey=null;buttons();message(e.message);}
}

function showJob(job) {
  $("#job-panel").classList.remove("hidden");
  const status=$("#job-status");status.textContent={running:"Running",completed:"Completed",refused:"Refused",failed:"Failed"}[job.status] || job.status;
  status.className=`badge ${job.status==="completed"?"green":job.status==="running"?"neutral":"amber"}`;
  $("#job-title").textContent=`${job.action || "Research"} · local study`;
  $("#dismiss-job").classList.toggle("hidden",job.status==="running");
  const errors=job.validation?.errors || (job.error?[job.error]:[]);
  const panel=$("#job-message");panel.replaceChildren();
  const text=document.createElement("p");text.textContent=job.status==="running" ? "Processing the frozen configuration. The app will show the result when it is ready." : job.status==="completed" ? job.action==="diagnostic" ? "Diagnostic completed using local snapshots. The output is not accepted research; review source-use warnings." : "Study completed. Open its results to inspect the evidence and assumptions." : "The requested study did not produce accepted performance. Review the details below.";panel.append(text);
  if(errors.length){const list=document.createElement("ul");errors.forEach(error=>{const item=document.createElement("li");item.textContent=error;list.append(item);});panel.append(list);}
  if(job.result_id && ["completed","refused"].includes(job.status)){const button=document.createElement("button");button.className="button secondary";button.textContent="View result";button.onclick=()=>{view("results");openResult(job.result_id);};panel.append(button);}
  $("#job-log-details").classList.toggle("hidden",!job.log?.length);$("#job-log").textContent=(job.log || []).join("\n");
  buttons();
}

async function pollJob(id) {
  try {
    const job=await api(`/api/job?id=${encodeURIComponent(id)}`);state.job=job;showJob(job);
    if(job.status==="running") {setTimeout(()=>pollJob(id),900);return;}
    await refreshHistory();
    if(state.jobStayOnWorkspace){
      const output=$("#preview-save-status");
      if(job.status==="completed"){
        state.preview.savedKey=state.preview.savingKey;
        output.innerHTML=`Saved with the full ledger and reproducibility files. <button class="text-button" data-view="results" data-result="${escape(job.result_id)}">Open saved study</button>`;
      }else output.textContent=job.error || "The saved study could not be completed.";
      state.preview.savingKey=null;state.jobStayOnWorkspace=false;$("#job-panel").classList.add("hidden");buttons();queuePreview();
    }else if(["completed","refused"].includes(job.status)) {view("results");await openResult(job.result_id);}
  } catch(e) {
    state.job=null;buttons();message(`Cannot read job status: ${e.message}. Refresh history after the server is available.`);
  }
}

async function refreshHistory() {state.history=await api("/api/history");historyList();}
function visibleHistory() {
  const query=$("#history-filter").value.toLowerCase();
  return state.history.filter(r=>($("#include-substudies").checked || !r.parent_id) && `${r.name} ${r.title || ""}`.toLowerCase().includes(query));
}
function historyList() {
  $("#run-count").textContent=state.history.filter(r=>!r.parent_id).length;
  $("#trash-toggle").textContent=state.showTrash?"Back to saved studies":"Open Trash";
  $("#selection-controls").classList.toggle("hidden",state.showTrash);
  if(state.showTrash){
    $("#history-list").innerHTML=state.trash.length?state.trash.map(t=>`<div class="trash-item"><strong>${escape(t.name)}</strong><small>Deleted ${escape(t.deleted_utc.slice(0,10))}</small><button class="button secondary" data-restore-study="${escape(t.trash_id)}">Restore</button></div>`).join(""):'<p class="history-empty">Trash is empty. Deleting a study here is reversible.</p>';
  }else{
    const rows=visibleHistory();
    $("#history-list").innerHTML=rows.length?rows.map(r=>`<div class="history-row"><input type="checkbox" aria-label="Select ${escape(r.name)} for deletion" data-check-study="${escape(r.id)}" ${state.checked.has(r.id)?"checked":""} ${r.deletable?"":"disabled"}><button class="history-item ${r.id===state.selected?"active":""}" data-result="${escape(r.id)}"><strong>${escape(r.name)}</strong><small>${escape(r.start && r.end?`${r.start} → ${r.end}`:r.title || (r.kind==="job"?"Research job":"Data validation"))}</small><span class="badge ${r.diagnostic || r.status!=="completed"?"amber":"green"}">${r.diagnostic?"Diagnostic completed":r.status==="refused"?"Refused":r.status==="failed"?"Failed":r.kind==="validation"?"Validation passed":"Completed"}</span></button></div>`).join(""):'<p class="history-empty">No matching studies. New runs will be saved here.</p>';
  }
  $("#delete-selected").textContent=`Delete selected${state.checked.size?` (${state.checked.size})`:""}`;
  buttons();
}

async function deleteStudies(ids) {
  if(!ids.length)return;
  try{
    const result=await api("/api/studies/trash",{ids});
    state.checked.clear();await refreshHistory();state.trash=await api("/api/trash");
    if(state.selected && !state.history.some(r=>r.id===state.selected)){
      state.selected=null;state.result=null;$("#result-panel").innerHTML='<div class="card empty-state"><h2>Study moved to Trash</h2><p>You can restore it from Open Trash. Market data and saved configurations were preserved.</p></div>';
    }
    message(`${result.count} study folder(s) moved to local Trash. Use Open Trash to restore them.`,"success");historyList();
  }catch(e){message(e.message);await refreshHistory();}
}

async function restoreStudy(id) {
  try{await api("/api/studies/restore",{trash_id:id});await refreshHistory();state.trash=await api("/api/trash");historyList();message("Study restored. Its original files were preserved.","success");}catch(e){message(e.message);}
}

function permissionOnly(validation) {
  if(!validation || validation.passed!==false || !validation.errors?.length)return false;
  return validation.source_use?.issues?.length===validation.errors.length || validation.errors.every(e=>/permission for .* (?:not documented|not established)/i.test(e));
}

async function diagnosticRetry() {
  const configuration=state.result?.configuration;
  if(!configuration)return;
  clearTimeout(descriptionTimer);fillConfiguration(configuration);state.recommendedAction=false;
  $("#action").value="diagnostic";actionChanged();view("workspace");
  await describeNow();
  if(state.valid) await startJob();
}

async function openResult(id) {
  state.selected=id;historyList();
  $("#result-panel").innerHTML='<div class="card empty-state"><h2>Loading study…</h2></div>';
  try {
    const result=await api(`/api/result?id=${encodeURIComponent(id)}`);
    if(state.selected!==id) return;
    state.result=result;state.chartField="nav_usd";state.chartHidden=new Set();renderResult();
  } catch(e) {$("#result-panel").innerHTML=`<div class="notice error">${escape(e.message)}</div>`;}
}

function artifact(file) {return `/api/artifact?id=${encodeURIComponent(state.result.id)}&file=${encodeURIComponent(file)}`;}
function table(headers, rows) {return `<div class="table-wrap"><table><thead><tr>${headers.map(h=>`<th>${escape(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${escape(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;}
function warningBlock(validation) {
  if(!validation) return "";
  const errors=validation.errors || [], warnings=validation.warnings || [];
  return `${errors.length?`<div class="notice error result-panel-notice"><strong>Run refused</strong><ul>${errors.map(e=>`<li>${escape(e)}</li>`).join("")}</ul></div>`:""}<details class="card"><summary>Validation, data coverage and assumptions</summary>${warnings.length?`<ul class="quiet">${warnings.map(w=>`<li>${escape(w)}</li>`).join("")}</ul>`:""}<pre class="result-detail">${escape(JSON.stringify(validation,null,2))}</pre></details>`;
}

function renderResult() {
  const r=state.result, c=r.content;
  let html=`<div class="result-heading"><div><h2>${escape(c.portfolios?"Daily backtest":c.kind || "Data validation")}</h2><p>${escape(r.name)}</p></div><div class="button-row">${r.files.includes("report.html")?`<a class="button secondary" href="${artifact("report.html")}" target="_blank" rel="noopener">Open full report ↗</a>`:""}<button class="button secondary" id="delete-current-study">Delete study</button></div></div>`;
  if(r.diagnostic) html+='<div class="notice result-panel-notice"><strong>DIAGNOSTIC ONLY · source-use review may remain unresolved</strong><p>This output tests the software using local snapshots. It does not grant data rights and is not an accepted historical research result.</p></div>';
  if(c.portfolios) html+=dailyResult(c);
  else if(c.rows) html+=researchResult(c);
  else if(c.action) html+=`<div class="notice error result-panel-notice"><strong>${escape(c.status)}</strong><p>${escape(c.error || "Review the local job log.")}</p></div><pre class="card result-detail">${escape((c.log || []).join("\n"))}</pre>`;
  else html+=warningBlock(c);
  if(permissionOnly(c) && r.configuration)html+='<section class="card"><h2>Test these settings with local snapshots</h2><p>The data-use review remains unresolved. A diagnostic uses the same configuration, keeps source warnings and every integrity check, and labels its output as diagnostic.</p><button class="button primary" id="retry-diagnostic">Run diagnostic with these settings</button></section>';
  if(r.children?.length)html+=`<section class="card"><h2>Fold and scenario reports</h2><div class="download-links">${r.children.map(child=>`<button class="button secondary" data-result="${escape(child.id)}">${escape(child.name)}</button>`).join("")}</div></section>`;
  html+=`<section class="card"><h2>Files and reproducibility</h2><p class="quiet">Complete records and effective configurations are saved locally. Return metrics use fractions in JSON and CSV.</p><div class="download-links">${r.files.map(file=>`<a href="${artifact(file)}" ${file.endsWith(".html")?'target="_blank" rel="noopener"':""}>${escape(file)}</a>`).join("")}</div>${c.provenance?`<details><summary>Code, data and runtime versions</summary><pre class="result-detail">${escape(JSON.stringify(c.provenance,null,2))}</pre></details>`:""}</section>`;
  $("#result-panel").innerHTML=html;
  $("#delete-current-study").disabled=!state.backendCompatible || state.job?.status==="running";
  $("#delete-current-study").onclick=()=>deleteStudies([r.id]);
  if($("#retry-diagnostic"))$("#retry-diagnostic").onclick=diagnosticRetry;
  if(c.portfolios || c.rows) drawChart();
}

function dailyResult(c) {
  const main=c.portfolios[0], m=main.metrics;
  let html=`<div class="metric-grid"><div class="metric-card"><span>Total return</span><strong>${pct(m.total_return)}</strong></div><div class="metric-card"><span>CAGR</span><strong>${pct(m.cagr)}</strong></div><div class="metric-card"><span>Maximum drawdown</span><strong>${pct(m.maximum_drawdown)}</strong></div><div class="metric-card"><span>Sharpe ratio</span><strong>${Number.isFinite(m.sharpe)?m.sharpe.toFixed(2):"—"}</strong></div></div><section class="card chart-card"><div class="chart-toolbar"><h2 id="chart-title">Equity · USD</h2><div class="segments" aria-label="Chart metric">${[["nav_usd","Equity"],["drawdown","Drawdown"],["exposure","Exposure"],["cash_allocation","Cash"]].map(([key,label])=>`<button data-chart="${key}" class="${key===state.chartField?"active":""}">${label}</button>`).join("")}</div></div><div id="chart" class="chart-container"></div><div id="chart-legend" class="chart-legend"></div><p class="footnote">${escape(c.configuration.start)} → ${escape(c.configuration.end)} · ${number(c.validation.duration_years)} years · all idle periods included. No end liquidation.</p></section>`;
  html+='<section class="card"><h2>Benchmark comparison</h2>'+table(["Portfolio","Total return","CAGR","Volatility","Max drawdown","Sharpe","Sortino","Final value"],c.portfolios.map(p=>[p.name,pct(p.metrics.total_return),pct(p.metrics.cagr),pct(p.metrics.volatility),pct(p.metrics.maximum_drawdown),number(p.metrics.sharpe),number(p.metrics.sortino),money(p.metrics.final_nav_usd)]))+'<p class="footnote">Same interval, starting cash and cost/distribution model. Undefined metrics appear as —.</p></section>';
  html+='<section class="card"><h2>Exposure, cash and activity</h2>'+table(["Portfolio","Average exposure","Adjustments","Exposure episodes","Turnover","Commission","Slippage","Spread"],c.portfolios.map(p=>[p.name,pct(p.metrics.average_exposure),number(p.metrics.adjustment_days,0),number(p.metrics.exposure_episodes,0),number(p.metrics.turnover_one_way),money(p.metrics.commission_usd),money(p.metrics.slippage_usd),money(p.metrics.spread_usd)]))+`<p class="footnote">Evidence: ${escape(m.evidence_status || "Review event counts")}. Event concentration and exact metric conventions are recorded in results.json.</p></section>`;
  html+='<section class="card"><h2>Annual returns</h2>'+table(["Year",...c.portfolios.map(p=>p.name)],Object.keys(m.annual_returns).map(year=>[year,...c.portfolios.map(p=>pct(p.metrics.annual_returns[year]))]))+'</section>';
  html+='<section class="card"><h2>Trade ledger</h2><p class="quiet">Most recent 100 fills for the strategy. Download the full CSV below.</p>'+table(["Execution date","Signal date","ETF","Shares","Fill price","Commission","Status"],main.fills.slice(-100).reverse().map(f=>[f.date,f.signal_date,f.symbol,number(f.quantity,6),money(f.fill_price),money(f.commission_usd),f.status]))+'</section>';
  html+=`<details class="card"><summary>Strategy decisions · most recent 50</summary><pre class="result-detail">${escape(JSON.stringify(main.decisions.slice(-50),null,2))}</pre></details>`;
  return html+warningBlock(c.validation);
}

function researchResult(c) {
  let html=`<section class="card"><h2>Experiment overview</h2><p class="quiet">${number(c.experiment_count,0)} training or sensitivity trials. ${escape(c.multiple_testing)}</p><p class="footnote">${escape(c.account_continuity || "Exploratory results; do not use the test period to choose parameters or assumptions.")}</p></section><section class="card chart-card"><h2>Parameter sensitivity · CAGR</h2><div id="chart" class="chart-container"></div><div id="chart-legend" class="chart-legend"></div><p class="footnote">Trial positions map to the configurations in the table below. Return ratios are displayed as percentages.</p></section><section class="card"><h2>Trial results</h2>`;
  html+=table(["Trial","Fold","Parameters / scenario","CAGR","Sharpe","Max drawdown","Adjustment days","Evidence"],c.rows.map(r=>[r.trial,r.fold ?? "—",JSON.stringify(r.changes || {}),pct(r.metrics?.cagr),number(r.metrics?.sharpe),pct(r.metrics?.maximum_drawdown),number(r.metrics?.adjustment_days,0),r.sufficient===false?"Insufficient":r.sufficient===true?"Protocol minimum met":"Review counts"]));
  html+='</section>';
  if(c.folds) html+='<section class="card"><h2>Out-of-sample folds</h2>'+table(["Fold","Training","Test interval","Selected trial","Status","Test CAGR","Test drawdown"],c.folds.map(f=>[f.fold,`${f.train_start} → ${f.train_end}`,`${f.test_start} → ${f.test_end}`,f.selected_trial ?? "—",f.status,pct(f.test_metrics?.cagr),pct(f.test_metrics?.maximum_drawdown)]))+'</section>';
  html+=`<details class="card"><summary>Predeclared experiment specification</summary><pre class="result-detail">${escape(JSON.stringify(c.specification,null,2))}</pre></details>`;
  return html;
}

function portfolioLabel(name) {
  return {volatility:"Your volatility strategy",buy_hold:"Buy & hold basket",buy_hold_SPY:"Buy & hold SPY",buy_hold_QQQ:"Buy & hold QQQ"}[name] || name;
}

function ruleHelp() {
  const c=state.configuration;if(!c)return;
  const p=c.parameters, first=p.targets[0], invested=c.initial_cash_usd*first;
  const shares=Object.entries(c.assets).map(([symbol,weight])=>`${money(invested*weight)} ${symbol}`).join(" + ");
  $("#buy-rule-help").textContent=p.sizing==="target" ? "When the index reaches a level, request this total share of your account invested. It is not an additional purchase of that size." : "Advanced incremental mode: each stage adds the shown percentage points to the target exposure, capped at 100%.";
  $("#stage-example").textContent=p.sizing==="target" ? `Example: ${pct(first,0)} of ${money(c.initial_cash_usd)} is ${money(invested)} invested (${shares}), before costs and share rounding.` : `A ${pct(first,0)} stage adds ${pct(first,0)} of account exposure to the existing target; higher stages can add more.`;
  const sell=p.reduction===1 ? `Move the exposure target to ${pct(p.baseline,0)} after ${p.exit_days} consecutive trading days below ${p.exit_level}.` : `Reduce the target's excess above ${pct(p.baseline,0)} by ${pct(p.reduction,0)} after every ${p.exit_days} consecutive trading days below ${p.exit_level}.`;
  $("#sell-summary").textContent=`Sell instruction: ${sell}${state.warmupAutoAdjusted?` Earlier observations were increased to ${c.warmup_sessions} to support this rule.`:""}`;
  $("#simple-description").textContent=c.strategy==="buy_hold" ? "Buy the selected ETF basket at the first session's execution price, subject to costs and cash. Hold it through the period. The volatility rules are not used." : `Start ${pct(c.initial_exposure,0)} invested. Watch completed daily ${c.signal} levels. ${p.trigger==="crossing"?"Buy only when a level is crossed from below.":"An unused buy level can trigger when the index is at or above it."} ${p.jump==="highest"?"A jump handles all newly reached stages in one adjustment.":"A jump consumes the lowest eligible stage first."} ${sell} ${p.reset==="exit"?"Buy stages become available again after the low-volatility exit.":"A stage becomes available again after the index falls below its level."}`;
  const defaults=state.configurations.find(item=>item.id==="default")?.configuration;
  const advanced=["strategy","initial_exposure","parameters.trigger","parameters.sizing","parameters.jump","parameters.reset","parameters.baseline","parameters.reduction","parameters.cooldown_days","warmup_sessions","execution","metrics","benchmarks","snapshot_ids"];
  const count=defaults?advanced.filter(path=>JSON.stringify(get(c,path))!==JSON.stringify(get(defaults,path))).length:0;
  $("#advanced-settings-badge").textContent=count?`${count} custom group${count===1?"":"s"}`:"Defaults";
  $("#advanced-settings-badge").className=`badge ${count?"amber":"neutral"}`;
}

function freshPreview() {
  return !!state.preview.result && state.preview.completedRevision===state.preview.revision && state.valid && !state.jsonDirty;
}

function invalidatePreview() {
  const p=state.preview;p.revision++;p.pending=true;clearTimeout(p.timer);
  $("#preview-error").classList.add("hidden");
  if(p.result){
    $("#preview-result").classList.add("preview-stale");
    $("#preview-freshness").textContent="Previous settings - this result is out of date.";
    $("#preview-freshness").classList.remove("hidden");
  }
  $("#preview-status").textContent=p.enabled?"Waiting for valid settings and a pause in editing...":"Settings changed. Preview once or enable automatic updates.";
  buttons();
}

function queuePreview(delay=650) {
  const p=state.preview;
  if(!p.enabled || !state.valid || state.jsonDirty || !state.backendCompatible)return;
  if($("#view-workspace").classList.contains("hidden") || state.job?.status==="running"){p.pending=true;return;}
  clearTimeout(p.timer);p.pending=true;
  if(p.inFlight)return;
  $("#preview-status").textContent="Waiting briefly for your edits...";
  p.timer=setTimeout(()=>calculatePreview(),delay);
}

async function calculatePreview(manual=false) {
  const p=state.preview;
  if((!p.enabled && !manual) || p.inFlight || !state.valid || state.jsonDirty || !state.backendCompatible || state.job?.status==="running")return;
  clearTimeout(p.timer);p.inFlight=true;p.pending=false;
  const revision=p.revision, configuration=copy(state.configuration);
  $("#preview-status").textContent="Calculating the historical backtest...";
  $("#preview-result").setAttribute("aria-busy","true");buttons();
  let retry=false;
  try{
    const result=await api("/api/preview",configuration);
    if(revision!==p.revision){p.pending=true;return;}
    p.result=result;p.completedRevision=revision;
    $("#preview-error").classList.add("hidden");
    renderPreview();
  }catch(e){
    if(revision!==p.revision){p.pending=true;return;}
    if(e.status===409){$("#preview-status").textContent="Another local calculation is finishing. Preview will retry when available.";retry=true;}
    else{
      $("#preview-status").textContent="Current settings could not be previewed.";
      const errors=e.body?.validation?.errors || [e.message];
      $("#preview-error").innerHTML=`<strong>Preview not available for these settings</strong><ul>${errors.map(item=>`<li>${escape(item)}</li>`).join("")}</ul>`;
      $("#preview-error").classList.remove("hidden");
    }
  }finally{
    p.inFlight=false;$("#preview-result").setAttribute("aria-busy","false");buttons();
    if(p.enabled && (p.pending || revision!==p.revision || retry))queuePreview(retry?1000:650);
  }
}

function renderPreview() {
  const result=state.preview.result, main=result.portfolios[0], m=main.metrics, c=result.configuration;
  const metrics=`<div class="metric-grid preview-metrics"><div class="metric-card"><span>Total return</span><strong>${pct(m.total_return)}</strong><small>Includes time spent in cash.</small></div><div class="metric-card"><span>Yearly growth (CAGR)</span><strong>${pct(m.cagr)}</strong><small>Annualized across the full period.</small></div><div class="metric-card"><span>Worst fall from a peak</span><strong>${pct(m.maximum_drawdown)}</strong><small>Maximum drawdown.</small></div><div class="metric-card"><span>ETF purchases / sales</span><strong>${number(m.trade_count,0)}</strong><small>Each ETF fill counts as one trade.</small></div></div>`;
  let html=`<section class="card chart-card"><div class="chart-toolbar"><h2 id="preview-chart-title">Equity - USD</h2><div class="segments" aria-label="Live preview chart metric">${[["nav_usd","Account value"],["drawdown","Drawdown"],["exposure","Invested %"]].map(([key,label])=>`<button data-chart="${key}" data-chart-context="preview" class="${state.preview.chartField===key?"active":""}">${label}</button>`).join("")}</div></div><div id="preview-chart" class="chart-container"></div><div id="preview-chart-legend" class="chart-legend"></div><p class="footnote">${escape(c.start)} to ${escape(c.end)} - ${number(result.validation.duration_years)} years. Final holdings are valued at the last close; they are not automatically sold.</p></section>`;
  html+=metrics;
  html+='<section class="card preview-benchmarks"><h2>How it compares</h2>'+table(["Portfolio","Total return","Yearly growth","Worst fall"],result.portfolios.map(portfolio=>[portfolioLabel(portfolio.name),pct(portfolio.metrics.total_return),pct(portfolio.metrics.cagr),pct(portfolio.metrics.maximum_drawdown)]))+'<p class="field-help">Buy-and-hold benchmarks invest at the start using the same initial cash, costs and distribution model.</p></section>';
  html+=warningBlock(result.validation);
  html+=`<p class="footnote preview-caveat">Diagnostic software preview using local snapshots. ${escape(result.preview.multiple_testing)} Server-session calculations: ${result.preview.session_calculations}. No study was saved.</p>`;
  $("#preview-result").innerHTML=html;$("#preview-result").classList.remove("preview-stale");
  $("#preview-result").dataset.threshold=String(c.parameters.thresholds[0]);
  $("#preview-result").dataset.end=c.end;
  $("#preview-freshness").textContent="Matches the current settings. Unsaved diagnostic preview.";$("#preview-freshness").classList.remove("hidden");
  $("#preview-status").textContent=`Updated in ${number(result.preview.calculation_ms/1000,2)}s${result.preview.cached?" (cached calculation)":""}. Nothing added to Saved studies.`;
  drawChart("preview");buttons();
}

async function savePreview() {
  if(!freshPreview())return;
  state.preview.savingKey=state.preview.result.preview.key;
  $("#preview-save-status").textContent="Saving the full backtest and ledger...";
  await startJob({action:"diagnostic",configuration:state.preview.result.configuration,stayOnWorkspace:true});
}

function drawChart(context="history") {
  const live=context==="preview", local=live?state.preview:state;
  const find=suffix=>document.querySelector(`#${live?'preview-':''}${suffix}`);
  const content=live?state.preview.result:state.result?.content;
  if(!content || !find('chart'))return;
  const research=!content.portfolios;
  const field=research ? "cagr" : local.chartField;
  const titles={nav_usd:"Equity · USD",drawdown:"Drawdown",exposure:"Invested exposure",cash_allocation:"Cash and receivables allocation"};
  if(find('chart-title')) find('chart-title').textContent=titles[field];
  $$("[data-chart]").filter(el=>(el.dataset.chartContext || "history")===context).forEach(el=>el.classList.toggle("active",el.dataset.chart===field));
  const series=research ? [{name:"Training / sensitivity CAGR",rows:content.rows.map((r,i)=>({date:`Trial ${r.trial}${r.fold!==undefined?` · fold ${r.fold}`:""}`,cagr:r.metrics?.cagr,index:i}))}] : content.portfolios.map(p=>({name:live?portfolioLabel(p.name):p.name,rows:p.equity}));
  const colors=["#007f70","#9b79b8","#d89943","#5277a8"];
  find('chart-legend').innerHTML=series.map((s,i)=>`<button class="legend-item ${local.chartHidden.has(s.name)?"inactive":""}" data-series="${escape(s.name)}" data-chart-context="${context}" aria-pressed="${!local.chartHidden.has(s.name)}"><span class="legend-line" style="background:${colors[i%colors.length]}"></span>${escape(s.name)}</button>`).join("");
  const active=series.filter(s=>!local.chartHidden.has(s.name));
  const values=active.flatMap(s=>s.rows.map(r=>r[field])).filter(Number.isFinite);
  if(!values.length){find('chart').innerHTML='<p class="history-empty">No defined observations to plot. Select a series or inspect the validation outcome.</p>';return;}
  const isPercent=field!=="nav_usd";
  let lo=values.reduce((a,b)=>Math.min(a,b),Infinity), hi=values.reduce((a,b)=>Math.max(a,b),-Infinity);
  if(field==="drawdown") hi=0;
  const pad=(hi-lo)*.08 || Math.max(Math.abs(hi)*.05,.01);lo-=pad;hi+=pad;
  const count=Math.max(...series.map(s=>s.rows.length));
  const width=Math.max(440,Math.min(1000,find('chart').clientWidth*1.2)), right=width-20, span=right-65;
  const x=i=>65+(i/Math.max(1,count-1))*span, y=v=>18+(hi-v)/(hi-lo)*255;
  const axis=v=>isPercent?pct(v,1):Math.abs(v)>=1e6?`$${number(v/1e6,1)}m`:`$${number(v/1000,0)}k`;
  let svg=`<svg viewBox="0 0 ${width} 320" role="img" aria-label="Research chart"><title>Research chart with benchmark comparison</title>`;
  for(let j=0;j<5;j++){const value=hi-(hi-lo)*j/4;const position=y(value);svg+=`<line x1="65" x2="${right}" y1="${position}" y2="${position}" stroke="#e7ede8"/><text x="53" y="${position+4}" text-anchor="end" fill="#7c8d91" font-size="11">${escape(axis(value))}</text>`;}
  series.forEach((s,i)=>{
    if(local.chartHidden.has(s.name))return;
    // A missing metric breaks the curve; it is never interpolated as a zero return.
    let segment=[];const segments=[];
    s.rows.forEach((r,j)=>{if(Number.isFinite(r[field]))segment.push(`${x(j).toFixed(2)},${y(r[field]).toFixed(2)}`);else{if(segment.length)segments.push(segment);segment=[];}});
    if(segment.length)segments.push(segment);
    segments.forEach(points=>{svg+=points.length===1?`<circle cx="${points[0].split(',')[0]}" cy="${points[0].split(',')[1]}" r="3" fill="${colors[i%colors.length]}"/>`:`<polyline points="${points.join(" ")}" fill="none" stroke="${colors[i%colors.length]}" stroke-width="${i===0?2.5:1.7}" stroke-linejoin="round" stroke-linecap="round"/>`;});
  });
  const base=series[0].rows;
  (width<600?[0,.5,1]:[0,.25,.5,.75,1]).forEach(f=>{const i=Math.round((base.length-1)*f);if(i>=0)svg+=`<text x="${x(i)}" y="306" text-anchor="${f===0?"start":f===1?"end":"middle"}" fill="#7c8d91" font-size="11">${escape(base[i].date)}</text>`;});
  svg+='<line class="hover-line" y1="18" y2="273" stroke="#9cafab" stroke-dasharray="3 4" visibility="hidden"/></svg><div class="chart-tooltip hidden"></div>';
  find('chart').innerHTML=svg;
  const element=find('chart').querySelector('svg'), tooltip=find('chart').querySelector('.chart-tooltip'), line=find('chart').querySelector('.hover-line');
  element.addEventListener("pointermove",e=>{
    const rect=element.getBoundingClientRect();const coordinate=(e.clientX-rect.left)/rect.width*width;
    if(coordinate<65 || coordinate>right){tooltip.classList.add("hidden");line.setAttribute("visibility","hidden");return;}
    const index=Math.max(0,Math.min(count-1,Math.round((coordinate-65)/span*(count-1))));
    line.setAttribute("x1",x(index));line.setAttribute("x2",x(index));line.setAttribute("visibility","visible");
    tooltip.innerHTML=`<strong>${escape(base[Math.min(index,base.length-1)]?.date)}</strong>`+active.map(s=>`<div><span>${escape(s.name)}</span><span>${isPercent?pct(s.rows[index]?.[field]):money(s.rows[index]?.[field])}</span></div>`).join("");
    tooltip.classList.remove("hidden");tooltip.style.left=`${Math.max(0,Math.min(e.clientX-rect.left+14,rect.width-tooltip.offsetWidth-4))}px`;tooltip.style.top="12px";
  });
  element.addEventListener("pointerleave",()=>{tooltip.classList.add("hidden");line.setAttribute("visibility","hidden");});
}

document.addEventListener("click",async e=>{
  const restore=e.target.closest("[data-restore-study]");if(restore)restoreStudy(restore.dataset.restoreStudy);
  const nav=e.target.closest("[data-view]");if(nav)view(nav.dataset.view);
  const result=e.target.closest("[data-result]");if(result)openResult(result.dataset.result);
  const chart=e.target.closest("[data-chart]");if(chart){const context=chart.dataset.chartContext || "history";const local=context==="preview"?state.preview:state;local.chartField=chart.dataset.chart;drawChart(context);}
  const legend=e.target.closest("[data-series]");if(legend){const context=legend.dataset.chartContext || "history",local=context==="preview"?state.preview:state,name=legend.dataset.series;local.chartHidden.has(name)?local.chartHidden.delete(name):local.chartHidden.add(name);drawChart(context);}
  const remove=e.target.closest("[data-remove-stage]");if(remove){const i=Number(remove.dataset.removeStage);state.configuration.parameters.thresholds.splice(i,1);state.configuration.parameters.targets.splice(i,1);stages();changed();}
});

document.addEventListener("input",e=>{
  const input=e.target;
  if(input.matches("[data-check-study]")){input.checked?state.checked.add(input.dataset.checkStudy):state.checked.delete(input.dataset.checkStudy);historyList();}
  if(input.matches("[data-path]")){
    let value=input.type==="checkbox"?input.checked:input.type==="number"?Number(input.value)/Number(input.dataset.scale || 1):input.value;
    set(state.configuration,input.dataset.path,value);
    if(input.dataset.path==="parameters.exit_days" && Number.isInteger(value) && value>state.configuration.warmup_sessions){state.configuration.warmup_sessions=value;$("#warmup").value=value;state.warmupAutoAdjusted=true;}
    changed();
  }
  if(input.matches("[data-stage]")){state.configuration.parameters[input.dataset.stageField][Number(input.dataset.stage)]=Number(input.value)/(input.dataset.stageField==="targets"?100:1);changed();}
});

$("#spy-weight").addEventListener("input",e=>{const weight=Number(e.target.value);state.configuration.assets={...(weight>0?{SPY:weight/100}:{}),...(weight<100?{QQQ:(100-weight)/100}:{})};allocationLabels(weight);changed();});
$("#add-stage").onclick=()=>{const p=state.configuration.parameters;p.thresholds.push(p.thresholds.at(-1)+15);p.targets.push(Math.min(1,p.targets.at(-1)+.1));stages();changed();};
$("#config-json").addEventListener("input",()=>{state.jsonDirty=true;invalidatePreview();buttons();});
$("#apply-json").onclick=async()=>{try{const result=await api("/api/describe",JSON.parse($("#config-json").value));fillConfiguration(result.configuration);state.dirty=true;buttons();message("");}catch(e){message(`JSON was not applied: ${e.message}`);}};
$("#discard-json").onclick=()=>{state.jsonDirty=false;syncJSON();buttons();queuePreview();};
$("#load-config").onclick=()=>{const selected=state.configurations.find(c=>c.id===$("#config-select").value);if(selected){clearTimeout(descriptionTimer);fillConfiguration(selected.configuration);$("#config-name").value=selected.title;message("");}};
$("#save-config").onclick=save;
$("#preview-live").onchange=()=>{state.preview.enabled=$("#preview-live").checked;invalidatePreview();if(state.preview.enabled)queuePreview(0);else $("#preview-status").textContent="Automatic updates paused. Preview manually or turn them on again.";};
$("#preview-once").onclick=()=>calculatePreview(true);
$("#preview-save").onclick=savePreview;
$("#run-study").onclick=startJob;
$("#action").onchange=()=>{state.recommendedAction=false;actionChanged();};
$("#history-filter").oninput=historyList;
$("#include-substudies").onchange=historyList;
$("#select-visible").onclick=()=>{const rows=visibleHistory().filter(r=>r.deletable);const all=rows.every(r=>state.checked.has(r.id));rows.forEach(r=>all?state.checked.delete(r.id):state.checked.add(r.id));historyList();};
$("#delete-selected").onclick=()=>deleteStudies([...state.checked]);
$("#clear-refused").onclick=()=>deleteStudies(state.history.filter(r=>!r.parent_id && r.status==="refused" && r.deletable).map(r=>r.id));
$("#trash-toggle").onclick=async()=>{try{state.showTrash=!state.showTrash;if(state.showTrash)state.trash=await api("/api/trash");historyList();}catch(e){message(e.message);}};
$("#dismiss-job").onclick=()=>$("#job-panel").classList.add("hidden");
$("#refresh-data").onclick=async()=>{try{state.data=await api("/api/data");dataCards();message("");}catch(e){message(e.message);}};
$("#refresh-history").onclick=async()=>{try{await refreshHistory();message("");}catch(e){message(e.message);}};
window.addEventListener("hashchange",()=>view(location.hash.slice(1)));
window.addEventListener("resize",()=>{if(state.result && !$("#view-results").classList.contains("hidden") && $("#chart"))drawChart();if(state.preview.result && !$("#view-workspace").classList.contains("hidden") && $("#preview-chart"))drawChart("preview");});

async function boot(){
  try{
    const data=await api("/api/bootstrap");state.configurations=data.configurations;state.data=data.data;state.history=data.history;state.specs=data.specifications;
    state.backendCompatible=data.api_version===3;
    if(!state.backendCompatible){buttons();message("This tab is connected to an outdated server. Close this tab and launch start-ui.cmd, then use the address printed in its terminal. The newest server prevents this version mismatch.");return;}
    $("#server-version").textContent=`v${data.version} · ${location.origin}`;
    configurationOptions();fillConfiguration(state.configurations[0].configuration);dataCards();historyList();actionChanged();view(location.hash.slice(1));$("#project-path").textContent=data.project;
    const required=requiredSymbols().map(s=>state.data.find(d=>d.symbol===s));
    if(required.every(d=>d?.status==="stored") && required.some(d=>d.authorization!=="documented")){
      state.recommendedAction=true;$("#action").value="diagnostic";actionChanged();
    }
    if(data.active_job){state.job={status:"running"};buttons();pollJob(data.active_job);}
  }catch(e){message(`Could not load the local workspace: ${e.message}. Check the terminal running the server.`);}
}
buttons();boot();
