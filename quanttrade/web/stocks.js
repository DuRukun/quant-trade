"use strict";

function openStocks(){
  if(state.stocks){
    if(state.stocks.result)drawChart("stocks");
    return;
  }
  const stocks=state.data.filter(item=>item.company && item.status==="stored");
  const view=$("#view-stocks");
  if(!stocks.length){
    view.innerHTML='<div class="card empty-state"><h2>No local stocks yet</h2><p>Import equity snapshots, then refresh the data library.</p><button class="button secondary" data-view="data">Data library</button></div>';
    return;
  }
  const local=state.stocks={chartField:"nav_usd",chartHidden:new Set(),revision:0,result:null};
  const field=(key,label,value,min,max,step=1)=>`<div class="field"><label for="stock-${key}">${label}</label><input type="number" id="stock-${key}" name="${key}" value="${value}" min="${min}" max="${max}" step="${step}" required></div>`;
  view.innerHTML=`
    <div class="page-heading"><div><p class="eyebrow">INDIVIDUAL STOCKS</p><h1>Stock strategies</h1>
      <p>Test one rule against buying and holding the same stock.</p></div><span class="badge neutral">${stocks.length} local stocks</span></div>
    <div class="stock-grid">
      <form id="stock-form" class="card">
        <div class="card-heading"><div><span class="step">01</span><h2>Stock & period</h2></div></div>
        <div class="field"><label for="stock-symbol">Company</label><select id="stock-symbol" name="symbol">
          ${["NYSE","NASDAQ"].map(exchange=>`<optgroup label="${exchange}">${stocks.filter(s=>s.exchange===exchange).map(s=>`<option value="${escape(s.symbol)}" ${s.symbol==="JPM"?"selected":""}>${escape(s.symbol)} · ${escape(s.company)}</option>`).join("")}</optgroup>`).join("")}
        </select></div>
        <div class="form-grid">
          <div class="field"><label for="stock-start">From</label><input id="stock-start" type="date" name="start" required></div>
          <div class="field"><label for="stock-end">To</label><input id="stock-end" type="date" name="end" required></div>
        </div>
        <p id="stock-coverage" class="field-help" aria-live="polite"></p>
        <button id="stock-range" type="button" class="text-button" disabled>Use available dates</button>
        <div class="card-heading stock-divider"><div><span class="step">02</span><h2>Trading rule</h2></div></div>
        <div class="field"><label for="stock-mode">Strategy</label><select id="stock-mode" name="mode">
          <option value="trend">Trend following</option><option value="pullback">Mean reversion</option></select></div>
        <p class="stock-rule" id="stock-description"></p>
        <div class="form-grid">
          ${field("window","Moving average · days",50,5,250)}
          ${field("band","Entry distance · %",2,0,50,0.1)}
          ${field("size","Entry allocation · %",100,1,100)}
          ${field("hold","Minimum hold · days",5,1,252)}
          ${field("stop","Trailing stop · %",10,0,99,0.1)}
          ${field("cash","Starting cash · USD",100000,1,1e10,0.01)}
        </div>
        <p class="field-help">Days count trading sessions. The stop uses the highest closing signal since entry and overrides the minimum hold. Set it to 0 to disable.</p>
        <button class="button primary" id="stock-run">Run backtest</button>
      </form>
      <div class="stock-output">
        <p id="stock-status" role="status" aria-live="polite"></p>
        <div id="stock-results"></div>
        <details class="card"><summary>Execution & data assumptions</summary>
          <p>Start in cash. Signals use completed closes with distributions reinvested for the moving average and trailing stop. Orders fill at the next session’s open. Overnight gaps can increase losses.</p>
          <p>Whole shares, 5 bps slippage plus half a 2 bps spread per fill, no commissions, three-session settlement, no cash interest. Dividends remain receivables. No forced sale at the end.</p>
          <p>These surviving stocks introduce selection bias. Local snapshots may contain errors. Dates include the requested period only, with additional prior sessions required for the moving average. Split-adjusted data must start after the final split, including warm-up.</p>
        </details>
      </div>
    </div>`;
  const form=$("#stock-form"), inputs=form.elements, status=$("#stock-status");
  let suggested=null, request=0;
  function describeRule(){
    const trend=inputs.mode.value==="trend";
    $("#stock-description").textContent=`Buy when the closing signal is more than ${inputs.band.value}% ${trend?"above":"below"} its ${inputs.window.value}-session average. After the minimum hold, sell when it ${trend?"falls below":"returns to or above"} the average.`;
  }
  function invalidate(){
    local.revision++;
    local.result=null;
    $("#stock-results").replaceChildren();
    status.className="quiet";
    status.textContent="Settings changed. Run the backtest to see new results.";
  }
  async function suggest(initial=false){
    const id=++request, revision=local.revision;
    $("#stock-range").disabled=true;
    $("#stock-coverage").textContent="Checking continuous history…";
    try{
      const range=await api(`/api/stock-window?symbol=${encodeURIComponent(inputs.symbol.value)}&window=${inputs.window.value}`);
      if(id!==request)return;
      suggested=range;
      $("#stock-coverage").textContent=`Longest continuous period after warm-up: ${range.start} to ${range.end}.${range.last_split?" Last split: "+range.last_split+".":""}`;
      $("#stock-range").disabled=false;
      if(initial && revision===local.revision){
        inputs.start.value=range.start;
        inputs.end.value=range.end;
        form.requestSubmit();
      }
    }catch(error){
      if(id===request)$("#stock-coverage").textContent=error.message;
    }
  }
  $("#stock-range").onclick=()=>{
    inputs.start.value=suggested.start;
    inputs.end.value=suggested.end;
    invalidate();
  };
  form.oninput=e=>{
    invalidate();
    describeRule();
    if(["symbol","window"].includes(e.target.name))suggest();
  };
  form.onsubmit=async e=>{
    e.preventDefault();
    const revision=++local.revision;
    const params=Object.fromEntries(new FormData(form));
    for(const input of form.querySelectorAll('input[type="number"]'))params[input.name]=input.valueAsNumber;
    $("#stock-run").disabled=true;
    status.className="quiet";
    status.textContent="Checking data and calculating returns…";
    $("#stock-results").replaceChildren();
    local.result=null;
    try{
      const result=await api("/api/stock-test",params);
      if(local.revision!==revision)return;
      local.result=result;
      local.chartHidden.clear();
      local.chartRange=null;
      status.textContent=`${params.symbol} · ${result.validation.first_session} → ${result.validation.last_session} · ${number(result.validation.sessions,0)} sessions · Unsaved`;
      renderStockResult(result);
    }catch(error){
      if(local.revision!==revision)return;
      status.className="notice error";
      status.textContent=error.body?.validation?.errors?.slice(0,3).join(" ") || error.message;
    }finally{$("#stock-run").disabled=false;}
  };
  describeRule();
  suggest(true);
}

function renderStockResult(result){
  const m=result.portfolios[0].metrics;
  const cards=[["Total return",pct(m.total_return)],["CAGR",pct(m.cagr)],["Worst drawdown",pct(m.maximum_drawdown)],["Avg. invested",pct(m.average_exposure)]];
  $("#stock-results").innerHTML=`
    <div class="metric-grid">${cards.map(([label,value])=>`<div class="metric-card"><span>${label}</span><strong>${value}</strong></div>`).join("")}</div>
    <section class="card chart-card">
      <div class="chart-toolbar"><h2 id="stocks-chart-title">Equity</h2><div class="segments">
        ${[["nav_usd","Equity"],["drawdown","Drawdown"],["exposure","Invested %"]].map(([key,label])=>`<button data-chart="${key}" data-chart-context="stocks">${label}</button>`).join("")}
      </div></div>
      <div id="stocks-chart" class="chart-container"></div><div id="stocks-chart-legend" class="chart-legend"></div>
    </section>
    <section class="card"><h2>Full period comparison</h2>
      ${table(["Portfolio","Ending value","CAGR","Drawdown","Sharpe","Trades"],result.portfolios.map(({name,metrics:p})=>[name,money(p.final_nav_usd),pct(p.cagr),pct(p.maximum_drawdown),number(p.sharpe),p.trade_count]))}
      <p class="footnote">${escape(result.provider)} · ${result.validation.warmup_sessions} warm-up sessions excluded from returns.</p>
    </section>
    <details class="card"><summary>Strategy trades (${result.trades.length})</summary>
      ${result.trades.length?table(["Signal","Fill","Action","Shares","Price","Reason"],result.trades.slice().reverse().map(t=>[t.signal_date,t.date,t.quantity>0?"Buy":"Sell",Math.abs(t.quantity),money(t.fill_price),t.reason])):"<p>No orders filled during the test.</p>"}
    </details>`;
  drawChart("stocks");
}
window.addEventListener("resize",()=>{
  if(state.stocks?.result && !$("#view-stocks").classList.contains("hidden"))drawChart("stocks");
});
