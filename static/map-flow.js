/* The active plan describes step-to-step links. A dated code review can
   additionally describe an ordered file route. Never guess a file order. */
const StepFlow = (() => {
  let key = "", route = null, selected = 0, signature = "";
  const num = n => String(n).padStart(2,"0");
  const title = s => (s.n == null ? "Side" : num(s.n)) + " · " + s.title;
  const action = (attr,value,text) => '<button type="button" data-' + attr + '="' + esc(value) + '">' + esc(text) + '</button>';

  // Historical change titles often repeat across folders. Count distinct
  // neighbours instead. The original feature is still in the title and drawer.
  function captions(d) {
    const counts = new Map(), links = new Map();
    for (const m of d.modules) {
      counts.set(m.feature,(counts.get(m.feature) || 0)+1);
      links.set(m.label,new Set());
    }
    for (const e of d.edges) {
      links.get(e.from)?.add(e.to);
      links.get(e.to)?.add(e.from);
    }
    const result = new Map();
    for (const m of d.modules) {
      if (counts.get(m.feature)>1 || !m.feature || m.feature==="Repo")
        result.set(m.label,plural(links.get(m.label).size,"connection","connections"));
    }
    return result;
  }

  function reviewed(plan,step) {
    const records = (snap.records || []).filter(r=>r.project===snap.project && !r._draft && Array.isArray(r.step_routes));
    records.sort((a,b)=>String(b.date).localeCompare(String(a.date)) || String(b.ticket).localeCompare(String(a.ticket)));
    for (const r of records) {
      const item = r.step_routes.find(x=>x && x.plan===plan.ticket && x.step===step.id);
      if (!item) continue;
      const stops = item.stops;
      if (!Array.isArray(stops) || stops.length<2 || stops.length>12 ||
          !stops.every(s=>s && (s.sends == null || typeof s.sends==="string") && [s.file,s.action,s.detail]
            .every(t=>typeof t==="string" && t.trim()))) return null;
      // A changed step with unrelated files cannot inherit an old review.
      if (!stops.some(s=>owned(step,s.file))) return null;
      return {stops,date:r.date,ticket:r.ticket};
    }
    return null;
  }
  function owned(step,file) {
    return (step.files||[]).some(f=>file===f || file.startsWith(f.replace(/\/$/,"")+"/"));
  }

  function picker(f) {
    const select=$("#flow-picker");
    const p=(snap.plans||[]).find(p=>p.ticket===ui.plan);
    $("#flow-wrap").hidden=!p?.steps.length;
    fillSelect(select, [["","Follow a step"],...(p?.steps||[]).map(s=>[s.id,title(s)])], f?.step.id||"");
  }
  function resetPanel() {
    if (ui.open) closePanel();
    hover = null;
    applyTrace();
  }
  function follow(id) {
    if (!snap) return;
    resetPanel();
    ui.step = id; ui.stepPlan = id ? ui.plan : ""; ui.locate = false;
    ui.ticket = ""; $("#m-ticket").value="";
    applyTicket(); writeUrl();
    (id ? $("#step-flow") : $("#flow-picker")).focus({preventScroll:true});
  }

  function paths(f) {
    const p = f.plan, step = f.step;
    const sides = [[],[]];
    for (const link of p.hops||[]) {
      const inbound = link.to===step.id;
      if (!inbound && link.from!==step.id) continue;
      const next = p.steps.find(s=>s.id===(inbound ? link.from : link.to));
      if (next) sides[inbound?0:1].push('<button type="button" data-follow="'+esc(next.id)+'"><small>'+
        (inbound ? '← ' : '→ ')+esc(link.label || "Plan link")+'</small>'+esc(title(next))+'</button>');
    }
    return sides.map((items,i)=>'<div class="flow-side"><h3>'+(i?'Goes to':'Comes from')+'</h3>'+
      (items.join("") || '<p>No '+(i?'outgoing':'incoming')+' link in the plan.</p>')+'</div>');
  }

  function stepFiles(step) {
    const files=(step.files||[]).map(file=>'<code>'+esc(file)+'</code>').join("");
    const mods=(step.modules||[]).map(label=>action("inspect",label,"Inspect "+label+" ↗")).join("");
    return '<div class="flow-files"><h3>Files in this step</h3>'+(files || '<p>No file listed in the plan.</p>')+
      '<div class="flow-buttons">'+mods+'</div></div>';
  }

  function stopCard(stop,i,f) {
    const file = stop.file.split('/').pop();
    const linked = owned(f.step,stop.file);
    return '<li class="flow-stop'+(linked?' owns':'')+'"><button type="button" data-description="'+esc(stop.detail)+'" data-stop="'+i+'" aria-pressed="'+(i===selected)+'">'+
      '<small><b>'+num(i+1)+'</b>'+(linked?'Step file':'Connected file')+'</small><strong>'+esc(stop.action)+'</strong>'+
      '<code title="'+esc(stop.file)+'">'+esc(file)+'</code></button>'+
      (i+1<route.stops.length?'<div class="flow-arrow"><span>'+esc(stop.sends?.trim() || "Next")+'</span></div>':'')+'</li>';
  }

  function inspect(i) {
    if (!route?.stops[i]) return;
    selected=i;
    const s=route.stops[i], detail=$("#flow-detail");
    const owner=snap.modules.filter(m=>s.file===m.label || s.file===m.label+".py" || s.file.startsWith(m.label+"/"))
      .sort((a,b)=>b.label.length-a.label.length)[0];
    for (const b of document.querySelectorAll("#step-flow [data-stop]"))
      b.setAttribute("aria-pressed",String(+b.dataset.stop===i));
    detail.innerHTML='<div><h3>Stop '+num(i+1)+' of '+route.stops.length+'</h3><code>'+esc(s.file)+'</code></div>'+
      '<p>'+esc(s.detail)+'</p>'+(owner ? action("inspect",owner.label,"Inspect "+owner.label+" ↗") : "");
  }

  function render(f) {
    if (!f?.step.modules?.length && ui.locate!=="all") ui.locate=false;
    picker(f);
    if (document.body.classList.contains("view-modules")) {
      const tab = f && !ui.locate ? "plan" : "system";
      document.querySelectorAll("#m-view button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.view===tab)));
    }
    const area=$("#step-flow"), active=!!f && !ui.locate;
    $("#stage").classList.toggle("flowing",active);
    $("#canvas").inert=active;
    area.hidden=!active;
    $("#flow-locate").hidden=!f?.step.modules?.length && ui.locate!=="all";
    $("#flow-locate").textContent=active?"Locate on map":"Step flow";
    if (!active) {
      area.replaceChildren(); signature=""; route=null;
      if (!f) { key=""; ui.locate=false; }
      return;
    }
    const step=f.step, nextKey=JSON.stringify([snap.project,f.plan.ticket,step.id]);
    const changed=nextKey!==key;
    key=nextKey;
    route=reviewed(f.plan,step);
    if (changed || !route?.stops[selected]) selected=0;
    const [before,after]=paths(f);
    const files=stepFiles(step);
    const sig=JSON.stringify([key,route,before,after,files,step.title,step.n,step.payload,step.does,snap.modules.map(m=>m.label)]);
    if (signature===sig) return;
    signature=sig;
    const source=route ? 'Code review · '+esc(route.date)+' · '+esc(route.ticket) : 'From the plan';
    const heading='<div class="flow-intro"><h2>'+(route?'How the files connect':'How this step connects')+
      '</h2><span>'+source+'</span></div>';
    const chain=route?'<ol class="flow-chain">'+route.stops.map((s,i)=>stopCard(s,i,f)).join("")+
      '</ol><div id="flow-detail" aria-live="polite"></div>':'';
    const centre='<div class="flow-current"><h3>Selected step</h3><strong>'+esc(title(step))+'</strong><p>'+esc(step.does)+'</p></div>';
    const sample='<div class="flow-sample"><h3>Data in the plan</h3><pre>'+esc(step.payload || "No sample recorded.")+'</pre></div>';
    area.innerHTML='<div class="flow-inner">'+heading+chain+
      '<div class="flow-links">'+before+centre+after+'</div><div class="flow-info">'+files+sample+'</div></div>';
    if (route) inspect(selected);
    if (changed) area.scrollTop=0;
  }

  function bind() {
    $("#flow-picker").onchange=e=>follow(e.target.value);
    $("#focus-clear").onclick=()=>follow("");
    $("#flow-locate").onclick=()=>{
      resetPanel(); ui.locate=!ui.locate; applyTicket(); writeUrl();
      if (ui.locate) fitView(snap,false,true);
    };
    $("#flow-plan").onclick=()=>gotoStep(ui.stepPlan,ui.step);
    $("#step-flow").onclick=e=>{
      const b=e.target.closest("button");
      if (!b || !snap) return;
      if ("follow" in b.dataset) follow(b.dataset.follow);
      if ("stop" in b.dataset) inspect(+b.dataset.stop);
      if (b.dataset.inspect && modByLabel(b.dataset.inspect)) {
        openPanel(b.dataset.inspect, b);
        $("#p-close").focus({preventScroll:true});
      }
    };
  }
  return {render,bind,captions};
})();
