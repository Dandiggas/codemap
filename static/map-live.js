/* Read live data only for the active project. GitHub reads start on a click. */
const Live = (()=>{
  let state={};
  const button=(key,label,extra='')=>'<button data-live="'+key+'" '+extra+'>'+esc(label)+'</button>';
  const short=sha=>String(sha||'').slice(0,8);
  const time=iso=>new Date(iso).toLocaleString();
  const note=text=>'<p class="ov-blank">'+esc(text)+'</p>';
  const panel=(title,body)=>'<section class="st-info lv-panel"><small>'+esc(title)+'</small>'+body+'</section>';
  const json=value=>'<pre>'+esc(value===undefined?'No result':JSON.stringify(value,null,2))+'</pre>';
  const list=items=>items.map(x=>'<div class="lv-row">'+esc(x)+'</div>').join('');
  const badge=value=>'<span class="lv-status '+(['failure','error'].includes(value)?'bad':value==='success'?'good':'')+'">'+esc(String(value).replaceAll('_',' '))+'</span>';
  const active=s=>s===state && snap?.repo===s.repo && ui.view===s.view;
  function ensure(d,view){
    if(state.repo!==d.repo || state.view!==view){
      state={repo:d.repo,project:d.project,view,pending:{},errors:{},auto:true};
    }
    return state;
  }
  function request(key,params={},refresh=false){
    const s=state;
    const kind=key==='diff'?(params.id?'pr':'compare'):key;
    const token=JSON.stringify(params);
    if(s.pending[key]===token || (!refresh && (s[key]||s.errors[key])))return;
    s.pending[key]=token;
    delete s.errors[key];
    fetch('/api/map/live?'+new URLSearchParams({project:s.project,kind,...params}),{cache:'no-store'})
      .then(async resp=>{
        const result=await resp.json();
        if(!resp.ok)throw new Error(result.error||'No data returned.');
        if(s.pending[key]!==token)return;
        s[key]=result;
        if(key==='order'){
          s.requestId=result.id;s.auto=true;s.step=null;
          request('observe',{},true);
        }
      }).catch(e=>{if(s.pending[key]===token)s.errors[key]=e.message;})
      .finally(()=>{
        if(s.pending[key]!==token)return;
        delete s.pending[key];
        if(active(s))ProjectViews.render(snap,ui.view);
      });
  }
  function reset(...keys){
    for(const k of keys){delete state[k];delete state.pending[k];delete state.errors[k];}
  }
  setInterval(()=>{
    if(!active(state)||document.hidden)return;
    if(state.view==='journeys')request('observe',{},true);
  },1500);
  setInterval(()=>{
    if(!active(state)||document.hidden)return;
    if(state.view==='ci'&&state.mode){
      request(state.mode,{},true);
      if(state.mode==='runs'&&state.run)request('jobs',{id:state.run},true);
    }
    if(state.view==='history')request(state.mode||'refs',{},true);
  },30000);

  function error(key){
    return state.errors[key]?note(state.errors[key]):'';
  }
  function enhance(d,view,page,graph,select){
    const s=ensure(d,view);
    if(view==='ci'){
      if(s.mode)return delivery(s,select);
      page.tools+=button('runs','GitHub runs ↗');
    }
    if(view!=='journeys')return page;
    request('observe');
    const data=s.observe;
    if(!data){page.body=error('observe')+page.body;return page;}
    const paths=[...data.runs,...data.inferred];
    const saved=d.delivery?.journeys?.length||d.infra?.connections?.length;
    if(!paths.length){
      page.body=error('observe')+page.body+(data.warning?note(data.warning):'')+note('No handlers or recorded requests yet. Studio reads Python, Rust, Go, JavaScript and TypeScript.');
      return page;
    }
    if(s.example || (saved && !s.show && !data.runs.length)){
      page.tools+=button('show','Code & requests');
      return page;
    }
    const path=paths.find(x=>x.id===s.requestId)||paths[0];
    const inferred=path.state==='inferred';
    const steps=path.steps;
    const first=steps.filter(x=>x.diff).sort((a,b)=>a.finished-b.finished)[0];
    if(path.id!==s.last){s.step=null;s.last=path.id;}
    const selected=steps[s.step]||first||steps[0];
    const options=paths.map(r=>[r.id,(r.started?time(r.started*1000):'Code')+' · '+r.name]);
    const tools=select('lv-request','Journey',options,path.id)+(saved?button('example','Service routes'):'');
    const lab=data.demo?'<div class="lv-bar"><span>Local example</span>'+['42','43'].map(id=>button('order'+id,'Run order '+id,s.pending.order?'disabled':'')).join('')+'</div>':'';
    const language=file=>({py:'Python',rs:'Rust',go:'Go',ts:'TypeScript',tsx:'TypeScript',mts:'TypeScript',cts:'TypeScript'})[file.split('.').pop()]||'JavaScript';
    const mixed=new Set(steps.map(x=>language(x.file))).size>1;
    const nodes=steps.map((x,i)=>({id:x.id,cls:(x===selected?'selected ':'')+(x===first?'failure':''),
      attrs:'data-live="step" data-index="'+i+'" aria-pressed="'+(x===selected)+'"',
      body:'<i></i><span><small>'+String(i+1).padStart(2,'0')+' · '+(x.exception?'Exception':x===first?'First error':mixed?language(x.file):inferred?'Possible call':x.ms==null?'Running':x.ms+' ms')+'</small><b>'+esc(x.name)+'</b></span>'}));
    const links=steps.filter(x=>x.parent!=null).map(x=>({src:x.parent,dst:x.id,on:!inferred,hot:x===selected}));
    const checked=steps.filter(x=>x.kind && x.expected && (typeof x.expected==='string'||x.fields?.some(k=>Object.hasOwn(x.expected,k))));
    const status=first?button('first','First difference · '+first.name+' ↗','class="lv-error"'):
      inferred?'Possible calls from source':path.state==='failed'?'Failed · '+esc(path.error):path.incomplete?'Partial recording':
      path.state==='running'?'Recording…':checked.length?'Checked types match':'No comparable fields';
    const codeKey=JSON.stringify([path.id,selected?.id,d.seq]);
    if(s.codeKey!==codeKey){s.codeKey=codeKey;s.expanded=false;reset('code');}
    s.selected=selected?.id;
    const source=s.expanded?(error('code')||(s.code?'<pre class="lv-source">'+esc(s.code.text)+(s.code.partial?'\n…':'')+'</pre>':note('Reading source…'))):'';
    const detail=selected?'<section class="st-info lv-detail"><div class="lv-bar"><h2>'+esc(selected.name)+'</h2><code>'+esc(selected.file)+':'+selected.line+'</code>'+(mixed&&selected.ms!=null?'<span>'+Number(selected.ms)+' ms</span>':'')+
      (selected.unmatched?'':button('code',s.expanded?'Hide code':'View code'))+
      (selected.diff?'<strong>'+esc(selected.diff)+'</strong>':selected.exception?'Call raised an exception':selected.unmatched?'No matching source version':'')+'</div>'+source+
      '<div class="lv-grid">'+panel(inferred?'Parameters':'Input',json(selected.input))+panel('Expected return',selected.expected?json(selected.expected):'No supported type declaration')+
      panel('Observed return',inferred?'Run a request to see the data.':json(selected.actual))+'</div></section>':note('No calls captured in this project.');
    return {title:inferred?'Paths in the code':path.name,tools,meta:steps.length+' calls · '+(inferred?'From source':time(path.started*1000)+' · '+path.state+(path.incomplete?' · Partial recording':'')),
      subtitle:inferred?'These calls can occur. A recorded request shows which calls ran.':'Select a call to compare its return value with the types in the project files.',
      body:error('order')+error('observe')+(data.warning?note(data.warning):'')+'<div class="lv-bar lv-spread">'+lab+'<div>'+status+'</div></div>'+graph(nodes,links)+detail};
  }

  function history(d,select){
    const s=ensure(d,'history');
    request('refs',{},s.revision!==d.seq);
    s.revision=d.seq;
    const pr=s.mode==='pulls';
    const page={title:pr?'Pull requests':'Branch history',subtitle:'Compare committed files without changing your checkout.',meta:s.refs?.remote||'Local repository',
      tools:button(pr?'branches':'pulls',pr?'Branches':'Pull requests')+button('refresh','Refresh'),body:error('refs')||note('Reading branches…')};
    if(!s.refs)return page;
    const refs=s.refs.refs;
    const names=Object.keys(refs);
    if(!names.length){page.body=note('No commits in this folder. Select a Git project to compare branches.');return page;}
    let params,controls;
    if(pr){
      request('pulls');
      const rows=s.pulls?.pulls;
      if(!rows?.length){page.body=error('pulls')||note(rows?'No pull requests found.':'Reading GitHub pull requests…');return page;}
      const item=rows.find(p=>String(p.number)===s.pr)||rows[0];
      params={id:String(item.number),base:item.base,head:item.head};
      controls=select('lv-pr','Pull request',rows.map(p=>[String(p.number),'#'+p.number+' · '+p.name]),params.id);
      page.meta=item.state+' · '+item.branch+' · '+short(item.base)+' → '+short(item.head);
    }else{
      const head=names.includes(s.head)?s.head:s.refs.branch||'HEAD';
      const base=names.includes(s.base)?s.base:['main','master','origin/main','HEAD^',...names].find(k=>refs[k]&&refs[k]!==refs[head])||'HEAD';
      params={head:refs[head],base:refs[base],branch:head};
      const opts=names.map(k=>[k,k+' · '+short(refs[k])]);
      controls=select('lv-base','From',opts,base)+select('lv-head','To',opts,head);
    }
    const pair=JSON.stringify([params,pr]);
    if(s.pair!==pair){s.pair=pair;reset('diff');}
    request('diff',params);
    const diff=s.diff;
    page.body='<div class="ov-tools lv-controls">'+controls+'</div>';
    if(!diff){page.body+=error('diff')||note('Comparing revisions…');return page;}
    const plans=diff.plans.map(p=>{
      const label=p.ticket+' · '+p.title;
      const link=d.plans.some(row=>row.ticket===p.ticket);
      return '<div class="lv-row">'+(link?'<a href="?'+new URLSearchParams({project:d.project,plan:p.ticket})+'">'+esc(label)+' ↗</a>':esc(label))+'</div>';
    }).join('');
    page.body+=(diff.notice?note(diff.notice):'')+'<div class="lv-grid lv-history">'+
      panel('Added · '+diff.added.length,list(diff.added)||'No additions found')+
      panel('Removed · '+diff.removed.length,list(diff.removed)||'No removals found')+
      panel('Plans & changes · '+diff.plans.length,plans||'No linked plan or change found')+'</div>'+
      panel('Changed files · '+(diff.total??diff.files.length)+(diff.total>250?' · First 250':''),list(diff.files)||'No files changed');
    return page;
  }
  function delivery(s,select){
    const key=s.mode;
    request(key);
    const rows=s[key]?.[key];
    const page={title:key==='runs'?'GitHub runs':'Deployments',meta:'GitHub · Updates every 30 seconds',subtitle:'Results from the GitHub project linked to this checkout.',
      tools:button('local','Project files')+button(key==='runs'?'deployments':'runs',key==='runs'?'Deployments':'Runs'),
      body:error(key)||note(rows?'No results reported by GitHub.':'Reading GitHub…')};
    if(!rows?.length||s.errors[key])return page;
    if(key==='deployments'){
      page.body=panel('Latest environments',rows.map(r=>'<div class="lv-row">'+badge(r.state)+esc(r.name+' · '+short(r.sha)+' · '+time(r.date))+'</div>').join(''));
      return page;
    }
    const run=rows.find(r=>String(r.id)===s.run)||rows[0];
    if(s.run!==String(run.id)){reset('jobs');s.run=String(run.id);}
    request('jobs',{id:s.run});
    page.tools=select('lv-run','Run',rows.map(r=>[String(r.id),r.name+' · '+short(r.sha)+' · '+r.state]),s.run)+page.tools;
    page.body='<div class="lv-bar">'+badge(run.state)+'<b>'+esc(run.name)+'</b>'+esc(run.branch+' · '+short(run.sha)+' · '+time(run.date))+'</div>';
    const jobs=s.jobs?.jobs;
    page.body+=error('jobs')||(jobs?.length?'<div class="lv-grid">'+jobs.map(j=>panel(j.name,badge(j.state)+j.steps.map(step=>'<div class="lv-row">'+badge(step.state)+esc(step.name)+'</div>').join(''))).join('')+'</div>':note(jobs?'No jobs reported.':'Reading jobs…'));
    return page;
  }
  function act(el){
    const s=state,k=el.dataset.live;
    if(el.id==='lv-request'){s.requestId=el.value;s.step=null;}
    else if(el.id==='lv-run'){s.run=el.value;reset('jobs');}
    else if(['lv-base','lv-head','lv-pr'].includes(el.id))s[el.id.slice(3)]=el.value;
    else if(k==='code'){
      s.expanded=!s.expanded;
      if(s.expanded)request('code',{id:s.last,step:s.selected},true);
    }
    else if(k==='first')s.step=null;
    else if(k==='step')s.step=Number(el.dataset.index);
    else if(k==='example')s.example=true;
    else if(k==='show'){s.example=false;s.show=true;}
    else if(k==='order42'||k==='order43')request('order',{id:k.slice(-2)},true);
    else if(k==='refresh')reset('refs','diff','pulls');
    else if(['branches','local','runs','deployments','pulls'].includes(k))s.mode=['branches','local'].includes(k)?'':k;
    else return false;
    return true;
  }
  return {enhance,history,act};
})();
