/* Two project views share the selected plan. The record supplies reviewed
   descriptions. Only connections present in the current map become arrows. */
const ProjectViews = (() => {
  const symbols = {
    screen:'M3 4h18v13H3z M8 21h8m-4-4v4',
    data:'M4 6a8 3.5 0 1 0 16 0a8 3.5 0 1 0-16 0v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0',
    server:'M3 3h18v7H3z M3 14h18v7H3z M6 6.5h2m-2 11h2',
    folder:'M2 5h8l2 2h10v13H2z M2 10h20',
    terminal:'M3 4h18v16H3z M7 9l3 3-3 3m5 0h5',
    bolt:'M13 2 4 14h7l-1 8 10-13h-8z',
    layers:'m2 8 10-5 10 5-10 5z M2 12l10 5 10-5 M2 16l10 5 10-5'
  };
  const icon = id => '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+(Object.hasOwn(symbols,id)?symbols[id]:symbols.layers)+'"/></svg>';
  const name = s => (s.n==null ? 'Side' : String(s.n).padStart(2,'0'))+' · '+s.title;
  const small = s => '<small>'+esc(s)+'</small>';
  const list = a => Array.isArray(a) ? a : [];
  const run = (plan,step) => list(plan?.legend?.runs).find(r=>r.id===step?.runs)?.label || step?.runs;
  let current='', active=-1, previous='';
  function reset(){
    current=previous=''; active=-1;
    if ($("#overview").childElementCount) $("#overview").replaceChildren();
  }

  function context(d) {
    return list(d.records).filter(r=>!r._draft && r.project===d.project && r.project_map)
      .sort((a,b)=>String(b.date).localeCompare(String(a.date)) || String(b.ticket).localeCompare(String(a.ticket)))[0];
  }
  function inventory(record,p) {
    const resources=list(record?.project_map.resources).filter(r=>r && r.title && Array.isArray(r.modules));
    if(resources.length) return resources;
    // Other projects can describe their runtimes without having a deployment review.
    return list(p?.legend?.runs).map(r=>({
      title:r.label, kind:'Plan', location:p.ticket, icon:'layers', modules:[], run:r.id,
      summary:'The plan names this as a place where work runs. Deployment details are unknown.',
      source:p.ticket+' · plan legend'
    }));
  }
  function architecture(d,record) {
    const remaining=new Set(d.modules.map(m=>m.label)), parts=[];
    for(const row of list(record?.project_map.parts)){
      if(!row?.title) continue;
      const modules=list(row.modules).filter(m=>remaining.delete(m));
      if(modules.length) parts.push({...row,modules});
    }
    for(const label of remaining) parts.push({title:label,icon:'layers',modules:[label],summary:'Module in the current project.'});
    const index=new Map();
    parts.forEach((a,i)=>a.modules.forEach(label=>index.set(label,i)));
    const edges=[];
    for(const edge of d.edges){
      const from=index.get(edge.from), to=index.get(edge.to);
      if(from!=null && to!=null && from!==to) edges.push({...edge,a:from,b:to});
    }
    return {parts,edges};
  }
  function related(part,step){
    if(!step) return false;
    return part.run ? part.run===step.runs : list(step.modules).some(m=>part.modules.includes(m));
  }
  function stepList(p,part){
    const links=list(p?.steps).filter(s=>related(part,s));
    return links.length ? '<div class="ov-related">'+small('Linked steps')+links.map(s=>
      '<button data-step-link="'+esc(s.id)+'">'+esc(name(s))+' ↗</button>').join('')+'</div>' : '';
  }
  function infra(parts,step,p,record) {
    const rows=parts.map((r,i)=>'<button data-part="'+i+'" aria-pressed="'+(active===i)+'" class="'+(related(r,step)?'linked':'')+'">'+
      icon(r.icon)+'<span><b>'+esc(r.title)+'</b>'+small(r.kind)+'</span><span>'+esc(r.location)+'</span><i>›</i></button>').join('');
    const part=parts[active];
    const info=part ? '<div class="ov-resource">'+small(part.kind)+'<h2>'+esc(part.title)+'</h2><p>'+esc(part.summary)+'</p></div>'+
      '<dl><dt>Runs or lives in</dt><dd>'+esc(part.location)+'</dd><dt>Source</dt><dd>'+esc(part.source)+'</dd></dl>'+stepList(p,part) :
      step ? '<h2>No resource linked</h2><p>'+esc(name(step))+'</p><p>The plan lists '+esc(run(p,step)||'no location')+'. Select a resource to inspect it.</p>' :
      '<p>This project has no recorded infrastructure or plan locations.</p>';
    const cost=typeof record?.project_map.cost==='string'?record.project_map.cost:'Unknown';
    return '<div class="ov-infra"><section class="ov-inventory"><h2>Infrastructure</h2>'+rows+
      '<div class="ov-foot">'+small('Monthly cost')+'<b>'+esc(cost)+'</b></div></section>'+
      '<section class="ov-facts" aria-live="polite">'+info+'</section></div>';
  }
  function system(parts,edges,step,p) {
    if(!parts.length) return '<p class="ov-blank">This project has no mapped code yet.</p>';
    const nodes=parts.map((a,i)=>{
      // Adjacent parts share a short arrow. The inspector includes every crossing.
      const link=(j,cls)=>{
        if(!parts[j]) return '';
        const e=edges.find(e=>e.a===i && e.b===j);
        if(!e) return '';
        return '<span aria-hidden="true" class="ov-'+cls+((active===i||active===j)?' hot':'')+'"><em>'+esc(e.label)+'</em></span>';
      };
      return '<div class="ov-cell"><button data-part="'+i+'" class="'+(related(a,step)?'linked':'')+'" aria-pressed="'+(active===i)+'">'+
        '<span class="ov-name">'+icon(a.icon)+'<b>'+esc(a.title)+'</b></span><span>'+esc(a.summary)+'</span>'+
        small(a.modules.join('  ·  '))+'</button>'+(i%3<2?link(i+1,'across'):'')+link(i+3,'down')+'</div>';
    }).join('');
    const part=parts[active];
    if(!part) return '<div class="ov-board">'+nodes+'</div><section class="ov-blank"><h2>No code linked to this step</h2><p>Select a part to see its connections.</p></section>';
    const connections=edges.filter(e=>e.a===active || e.b===active);
    const rows=connections.map(e=>'<button data-peer="'+(e.a===active?e.b:e.a)+'"><span>'+esc(e.from)+'</span>'+
      '<i>'+esc(e.label)+' →</i><span>'+esc(e.to)+'</span></button>').join('');
    return '<div class="ov-board">'+nodes+'</div><section class="ov-detail" aria-live="polite"><div><h2>'+esc(part.title)+'</h2>'+
      small(plural(connections.length,'connection','connections')+' to other parts')+stepList(p,part)+'</div>'+
      '<div class="ov-edges">'+(rows||'<p>No connections to another part in this map.</p>')+'</div></section>';
  }
  function render(d,view){
    if(view==="brief"){
      if(current!=="brief") reset();
      current="brief";
      ProjectBrief.render(d);
      return;
    }
    if(current==="brief") reset();
    const p=list(d.plans).find(p=>p.ticket===ui.plan);
    const step=ui.plan===ui.stepPlan && ui.step ? p?.steps.find(s=>s.id===ui.step) : null;
    if(!step){ ui.step=ui.stepPlan=''; }
    ui.locate=false;
    const record=context(d), host=view==='infra';
    const {parts,edges}=host ? {parts:inventory(record,p),edges:[]} : architecture(d,record);
    const key=JSON.stringify([d.project,view,ui.plan,ui.step]);
    const root=$("#overview");
    if(current!==key || !parts[active]){
      active=parts.findIndex(r=>related(r,step));
      if(active<0 && !step) active=0;
      if(current!==key) root.scrollTop=0;
    }
    current=key;
    const scan=Infra.render(d,!!parts.length,step,host);
    const picker=p?.steps.length?'<label>'+small(p.ticket)+'<select id="ov-step" aria-label="Plan step"><option value="">Whole project</option>'+
      p.steps.map(s=>'<option value="'+esc(s.id)+'"'+(step===s?' selected':'')+'>'+esc(name(s))+'</option>').join('')+'</select></label>':'';
    const page=Studio.render(d,view);
    const code='<button id="ov-map">Code map ↗</button>';
    const action=host?'<button id="ov-other">View system ↗</button>':parts.length&&view==='system'?code:'';
    const subtitle=page?.subtitle||(scan.body?'Select a resource, then a connection to see what the project files say.':host?
      'Select a resource to see where it runs and what it stores.':'Select a part to see all its connections.');
    const focus=step && !scan.body && !page ? '<span class="ov-hint">'+esc((host?run(p,step):null) || (parts.some(r=>related(r,step))?'Amber marks the selected step':'No code linked to this step'))+'</span>' : '';
    const summary=plural(parts.length,'part','parts')+' · '+plural(d.modules.length,'module','modules')+' · '+plural(d.edges.length,'connection','connections');
    const source=record?'Review · '+record.date:'Plan locations';
    const title=page?.title||(host?'Where it runs':'How it fits together');
    const planTools=host||view==='system'?picker+(step?'<button id="ov-open">Open step ↗</button>':''):'';
    const content=page?.body||(host?(scan.body||infra(parts,step,p,record)):system(parts,edges,step,p));
    const modules=page&&view==='system'&&parts.length?'<details class="st-code"><summary>Code structure · '+esc(summary)+'</summary>'+system(parts,edges,step,p)+'</details>':'';
    const html='<div class="ov-head"><div>'+small(d.project+'   /   '+(view==='ci'?'CI/CD':view))+'<h1>'+esc(title)+'</h1><p>'+esc(subtitle)+'</p></div>'+
      '<div class="ov-tools">'+planTools+(page?page.tools:scan.tools)+action+'</div></div>'+
      '<div class="ov-inner"><div class="ov-meta">'+small(page?.meta||(host?(scan.meta||source):summary))+
      focus+'</div>'+(['history','ci'].includes(view)?'':scan.note)+content+modules+'</div>';
    if(html===previous) return;
    previous=html;
    const before=document.activeElement;
    const id=root.contains(before)?before.id:'';
    const button=root.contains(before) && before.dataset.part;
    const keepCode=root.querySelector('.st-code')?.open;
    const scroll=root.querySelector('.st-scroll');
    root.innerHTML=html;
    if(keepCode && root.querySelector('.st-code'))root.querySelector('.st-code').open=true;
    Studio.fit();
    if(scroll)root.querySelector('.st-scroll')?.scrollTo(scroll.scrollLeft,scroll.scrollTop);
    const dest=button ? root.querySelector('[data-part="'+active+'"]') : id ? document.getElementById(id) : null;
    const target=dest || (before?.dataset.connection ? root.querySelector('.ic-wire[aria-pressed=true]') :
      before?.dataset.resource ? root.querySelector('.ic-list [aria-pressed=true]') : null);
    target?.focus({preventScroll:true});
  }
  function bind(){
    const root=$("#overview");
    function studioAction(el){
      const change=Studio.interact(el);
      if(change==='render'){
        render(snap,ui.view);writeUrl();
        const sel=el.dataset.hop!=null?'.st-steps [aria-pressed=true]':el.dataset.job?'.st-node.selected':el.dataset.family?'.st-node.selected':'';
        if(sel)root.querySelector(sel)?.focus({preventScroll:true});
        if(root.clientWidth<760 && (el.dataset.hop!=null||el.dataset.job||el.dataset.family)){
          root.querySelector('.st-detail,.st-job,.st-info:not(.st-steps)')?.scrollIntoView({block:'nearest'});
        }
      }
      return !!change;
    }
    root.onchange=e=>{
      if(ui.view==="brief")return;
      if(!snap) return;
      if(studioAction(e.target))return;
      if(Infra.select(e.target)){render(snap,ui.view);return;}
      if(e.target.id!=='ov-step')return;
      ui.step=e.target.value; ui.stepPlan=ui.step?ui.plan:'';
      render(snap,ui.view); writeUrl();
    };
    root.onclick=e=>{
      if(ui.view==="brief")return;
      const b=e.target.closest('button');
      if(!b || !snap) return;
      if(studioAction(b))return;
      if(Infra.select(b)){
        if(ui.view!=='infra') Plan.choose('infra');
        else render(snap,ui.view);
        if(b.dataset.resource && b.dataset.source==null) root.querySelector('.ic-layout')?.scrollIntoView({block:'nearest'});
        if(b.dataset.connection && b.dataset.source==null && root.clientWidth<=970) root.querySelector('.ic-info')?.scrollIntoView({block:'nearest'});
      }else if(b.id==='ov-map'){
        const locate=!!Plan.stepOf(ui.step)?.modules?.length;
        Plan.choose('modules');
        if(ui.step) {
          // An unlinked step has no box to highlight. Keep its context on the full map.
          ui.locate=locate ? true : 'all';
          applyTicket(); fitView(snap,false,true); writeUrl();
        }
      }else if(b.id==='ov-other') Plan.choose('system');
      else if(b.id==='ov-open'||b.dataset.stepLink) gotoStep(ui.plan,b.dataset.stepLink||ui.step);
      else if('part' in b.dataset || 'peer' in b.dataset){
        active=Number(b.dataset.part??b.dataset.peer);
        render(snap,ui.view);
        if('peer' in b.dataset) root.querySelector('[data-part="'+active+'"]')?.focus();
        else if(root.clientWidth<=880) root.querySelector('.ov-facts,.ov-detail')?.scrollIntoView({block:'nearest'});
      }
    };
  }
  return {render,reset,bind};
})();
