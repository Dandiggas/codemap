/* One topology drives both the service overview and the individual routes.
   Workflow jobs use the same layout but have their own dependency graph. */
const Studio = (() => {
  const q = new URLSearchParams(location.search);
  const state={journey:q.get('journey'),hop:Number(q.get('hop'))-1,workflow:q.get('workflow'),job:q.get('job')};
  const open=new Set();
  let repo, selected='', zoom=1;
  function reset(d){
    if(repo!==undefined && repo!==d.repo){
      for(const k of Object.keys(state))state[k]=null;
      open.clear();selected='';zoom=1;
    }
    if(repo===undefined && q.has('source') && d.infra?.resources.some(r=>r.group===q.get('source')))Infra.source=q.get('source');
    repo=d.repo;
  }
  function url(params,view){
    if(['system','infra','journeys'].includes(view)&&Infra.source)params.set('source',Infra.source);
    if(view==='journeys' && state.journey){
      params.set('journey',state.journey); params.set('hop',state.hop+1);
    }
    if(view==='ci' && state.workflow){
      params.set('workflow',state.workflow); if(state.job)params.set('job',state.job);
    }
  }
  const words=new Map([['edge','CloudFront'],['gateway','API Gateway'],['lambda','Lambda'],
    ['bucket','S3'],['table','DynamoDB'],['queue','SQS'],['role','IAM']]);
  const pair=(a,b)=>JSON.stringify([a,b]);
  function family(r){
    const [,label,icon]=Infra.describe(r);
    if(icon==='role' && r.rtype==='ServiceAccount')return r.rtype;
    if(icon==='queue' && !/sqs/i.test(r.rtype))return r.rtype;
    if(icon==='gateway' && !/api.?gateway|serverless::api/i.test(r.rtype))return r.rtype;
    return words.get(icon)||r.rtype||label;
  }
  function topology(d){
    const all=d.infra?.resources||[], raw=d.infra?.connections||[];
    const index=new Map(all.map(r=>[r.id,r]));
    // A Terraform mapping describes one event link, not another function.
    const hidden=new Set(),links=[];
    for(const r of all.filter(r=>r.rtype==='aws_lambda_event_source_mapping')){
      const refs=raw.filter(e=>e.src===r.id);
      const fn=refs.find(e=>index.get(e.dst)?.rtype==='aws_lambda_function');
      const queue=refs.find(e=>index.get(e.dst)?.rtype==='aws_sqs_queue');
      if(fn && queue && refs.length===2 && !raw.some(e=>e.dst===r.id)){
        hidden.add(r.id);
        links.push({src:queue.dst,dst:fn.dst,mechanism:'event source',evidence:r.source_file+':'+r.line,via:r,actions:[]});
      }
    }
    const nodes=all.filter(r=>!hidden.has(r.id));
    return {nodes,links:links.concat(raw.filter(e=>!hidden.has(e.src)&&index.has(e.src)&&index.has(e.dst))),index};
  }
  function target(r,e){
    const node=e?.via||r;
    return ' data-source="'+esc(node.group)+'" data-resource="'+esc(node.id)+'"'+
      (e&&!e.via?' data-connection="'+esc(Infra.key(e))+'"':'');
  }
  function select(id,title,options,value){
    return '<label><small>'+esc(title)+'</small><select id="'+id+'">'+options.map(([v,t])=>
      '<option value="'+esc(v)+'"'+(v===value?' selected':'')+'>'+esc(t)+'</option>').join('')+'</select></label>';
  }
  const note=text=>'<p class="ov-blank">'+esc(text)+'</p>';
  const warning=text=>'<p class="ic-warn">'+esc(text)+'</p>';
  const count=(n,unit)=>plural(n,unit,unit+'s');
  function graph(nodes,links){
    if(!nodes.length)return '';
    const byId=new Map(nodes.map(n=>[n.id,n]));
    const pairs=new Map();
    for(const link of links){
      const a=byId.get(link.src),b=byId.get(link.dst);
      if(!a||!b||a===b)continue;
      const id=pair(a.id,b.id);
      if(!pairs.has(id))pairs.set(id,{a,b});
      const p=pairs.get(id);
      p.on ||= link.on; p.hot ||= link.hot;
      if(link.marker)p.marker=link.marker;
    }
    for(const n of nodes){ n.out=[]; n.degree=0; n.col=-1; }
    for(const {a,b} of pairs.values()){a.out.push(b);b.degree++;}
    // Expand outwards from entry points. Closed cycles get their own starting point.
    const queue=nodes.filter(n=>!n.degree && n.out.length);
    queue.forEach(n=>n.col=0);
    function place(){
      for(let i=0;i<queue.length;i++){
        const n=queue[i];
        for(const b of n.out)if(b.col===-1){b.col=n.col+1;queue.push(b);}
      }
      queue.length=0;
    }
    place();
    for(const n of nodes)if(n.col===-1 && n.out.length){n.col=0;queue.push(n);place();}
    for(const {a,b} of pairs.values())if(!b.out.length)b.col=Math.max(b.col,a.col+1);
    const cols=[],solo=[];
    for(const n of nodes){
      if(n.col===-1)solo.push(n);
      else (cols[n.col]??=[]).push(n);
    }
    const w=204,h=80,gap=36,pitch=298;
    const tall=Math.max(1,...cols.map(c=>c.length));
    const width=(Math.max(cols.length,Math.min(solo.length,4),1)-1)*pitch+w+60;
    const top=54, bottom=top+tall*(h+gap)-gap;
    cols.forEach((c,i)=>c.forEach((n,j)=>{
      n.x=30+i*pitch; n.y=top+((tall-c.length)/2+j)*(h+gap);
    }));
    const per=Math.round((width-60-w)/pitch)+1;
    const start=cols.length?bottom+82:30;
    solo.forEach((n,i)=>{n.x=30+i%per*pitch;n.y=start+Math.floor(i/per)*(h+gap);});
    const height=solo.length?start+Math.ceil(solo.length/per)*(h+gap):bottom+54;
    const badges=[];
    const paths=[...pairs.values()].sort((a,b)=>Number(!!a.hot)-Number(!!b.hot)).map(({a,b,on,hot,marker},i)=>{
      const forward=b.col>a.col, straight=b.col===a.col+1;
      const x=a.x+(forward?w:0),y=a.y+h/2, u=b.x+(forward?0:w),v=b.y+h/2;
      const lane=forward?top-16-i%5*6:bottom+16+i%5*6;
      const delta=forward?24:-24;
      const path=straight?'M'+x+' '+y+' C'+(x+50)+' '+y+' '+(u-50)+' '+v+' '+u+' '+v:
        'M'+x+' '+y+' H'+(x+delta)+' V'+lane+' H'+(u-delta)+' V'+v+' H'+u;
      if(marker){
        const left=(x+u)/2+(straight?0:delta);
        const top=straight?(y+v)/2:lane;
        badges.push('<button title="'+esc(marker.hint)+'" aria-label="Step '+(marker.i+1)+' · '+esc(marker.title)+
          '" class="st-marker '+(hot?'current':'')+'" data-hop="'+marker.i+'" style="left:'+left+'px;top:'+top+'px">'+(marker.i+1)+'</button>');
      }
      const kind=hot?'active':on?'route':'base';
      return '<path class="st-'+kind+'" d="'+path+'" marker-end="url(#arrow-'+kind+')"/>';
    }).join('');
    const markers=['base','route','active'].map(k=>'<marker id="arrow-'+k+'" viewBox="0 0 10 10" refX="10" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto"><path d="M0 0 10 5 0 10Z" class="st-'+k+'"/></marker>').join('');
    const cards=nodes.map(n=>'<button class="st-node '+(n.cls||'')+'" style="left:'+n.x+'px;top:'+n.y+'px" '+n.attrs+'>'+n.body+'</button>').join('');
    return '<section class="st-panel"><div class="st-zoom"><button data-st="out" aria-label="Zoom out">−</button><button data-st="fit">Fit</button><button data-st="in" aria-label="Zoom in">+</button></div>'+
      '<div class="st-scroll" tabindex="0" aria-label="Scrollable diagram"><div class="st-size"><div class="st-graph" style="width:'+width+'px;height:'+height+'px">'+
      '<svg aria-hidden="true" viewBox="0 0 '+width+' '+height+'"><defs>'+markers+'</defs>'+paths+'</svg>'+cards+badges.join('')+'</div></div></div></section>';
  }
  function fit(){
    const graph=document.querySelector('.st-graph');
    if(!graph)return;
    const box=graph.parentElement;
    const base=Math.min(1,box.parentElement.clientWidth/graph.offsetWidth);
    const k=zoom===0?base:Math.max(.71,base)*zoom;
    box.style.width=graph.offsetWidth*k+'px';box.style.height=graph.offsetHeight*k+'px';
    graph.style.transform='scale('+k+')';
  }
  window.addEventListener('resize',fit);
  function grouped(model,journey){
    const groups=new Map(),ids=new Map(),nodes=[], links=[];
    const path=journey?.steps||[], chosen=path[state.hop];
    const used=new Set(path.flatMap(s=>[s.src,s.dst]));
    const endpoints=new Set(path.filter(s=>s.edge).map(s=>pair(s.src,s.dst)));
    for(const r of model.nodes){
      const group=family(r);
      if(!groups.has(group)) groups.set(group,[]);
      groups.get(group).push(r);
    }
    for(const [group,rows] of groups){
      const split=journey||open.has(group);
      const bundles=split?rows.map(r=>[r]):[rows];
      for(const members of bundles){
        const r=members[0],many=members.length>1;
        const id=JSON.stringify([group,many?'':r.id]);
        members.forEach(m=>ids.set(m.id,id));
        const hot=members.some(m=>chosen?.edge&&(chosen.src===m.id||chosen.dst===m.id));
        const dim=journey&&!members.some(m=>used.has(m.id));
        const active=!journey&&selected===group;
        const name=many?group:r.name;
        const subtitle=many?count(members.length,'resource')+'  +':group;
        const icon=Infra.symbol(r);
        const attrs='title="'+esc(name+' · '+(many?subtitle:r.group))+'" '+(journey&&!many||!journey&&split&&rows.length>1?target(r):
          'data-family="'+esc(group)+'" aria-pressed="'+active+'"'+(many?' aria-expanded="false"':''));
        nodes.push({id,attrs,cls:hot?'hot':dim?'dim':active?'selected':'',
          body:icon+'<span><small>'+esc(subtitle)+'</small><b>'+esc(name)+'</b></span>'});
      }
    }
    for(const e of model.links){
      const index=path.findIndex(s=>s.edge===e);
      const i=chosen?.edge===e?state.hop:index;
      const marker=i<0?null:{i,title:path[i].title,hint:path[i].input||path[i].title};
      links.push({marker,src:ids.get(e.src),dst:ids.get(e.dst),on:endpoints.has(pair(e.src,e.dst)),
        hot:chosen?.edge&&chosen.src===e.src&&chosen.dst===e.dst});
    }
    return {html:graph(nodes,links),groups};
  }
  function restrict(model){
    const sources=[...new Set(model.nodes.map(n=>n.group))].sort();
    const source=sources.includes(Infra.source)?Infra.source:'';
    if(source){
      model.nodes=model.nodes.filter(n=>n.group===source);
      const allowed=new Set(model.nodes.map(n=>n.id));
      model.links=model.links.filter(e=>allowed.has(e.src)&&allowed.has(e.dst));
    }
    return sources.length>1?select('st-source','Source',[['','All sources'],...sources.map(s=>[s,s])],source):'';
  }
  function system(model){
    const filter=restrict(model);
    const {html,groups}=grouped(model);
    if(!groups.has(selected))selected='';
    const rows=groups.get(selected)||[];
    const names=new Set(rows.map(n=>n.id));
    const edges=model.links.filter(e=>!selected||names.has(e.src)||names.has(e.dst));
    const members=rows.map(r=>'<button class="st-item" '+target(r)+'>'+Infra.tile(r)+'<code>'+esc(r.group)+' ↗</code></button>').join('');
    const list=edges.map(e=>{
      const a=model.index.get(e.src),b=model.index.get(e.dst);
      return '<button class="st-link" '+target(a,e)+'><b>'+esc(a.name)+' → '+esc(b.name)+'</b><span>'+esc(Infra.action(e)||e.mechanism)+'</span><code>'+esc(e.evidence)+' ↗</code></button>';
    }).join('');
    const tools=filter+
      '<button data-st="journeys">Journeys ↗</button><button id="ic-show">Infra ↗</button>';
    const collapse=[...open].filter(g=>groups.get(g)?.length>1).map(g=>'<button data-close="'+esc(g)+'">− Collapse '+esc(g)+'</button>').join('');
    return {title:'System architecture',subtitle:'Select a service to see its resources and connections.',tools,
      meta:count(groups.size,'service')+' · '+count(model.nodes.length,'resource')+' · '+count(model.links.length,'connection'),
      body:'<div class="st-collapse">'+collapse+'</div>'+html+
      '<section class="st-info"><div class="st-heading"><h2>'+esc(selected||'Connections')+'</h2>'+
      (selected?'<button data-st="clear">Show all connections</button>':'<small>Open a link in Infra</small>')+'</div>'+
      (members?'<div class="st-members">'+members+'</div>':'')+(list||'<p>No direct connection found in the project files.</p>')+'</section>'};
  }
  function routes(model,definitions){
    const byName=new Map(),links=new Map();
    for(const r of model.nodes)byName.set(r.name,byName.has(r.name)?null:r.id);
    const resolve=k=>model.index.has(k)?k:byName.get(k);
    for(const e of model.links){
      if(e.effect==='Deny')continue;
      const id=pair(e.src,e.dst);
      if(!links.has(id))links.set(id,[]);
      links.get(id).push(e);
    }
    if(!definitions.length){
      // A single observed reference is not an inferred sequence.
      return model.links.map((e,i)=>{
        const a=model.index.get(e.src),b=model.index.get(e.dst);
        return {name:a.name+' → '+b.name+' · '+(i+1),direct:true,
          steps:[{...e,edge:e,title:Infra.action(e)||e.mechanism,from:a.name,to:b.name}]};
      });
    }
    return definitions.map(j=>({...j,steps:j.steps.map(s=>{
      const src=resolve(s.from),dst=resolve(s.to);
      const matching=(links.get(pair(src,dst))||[]).filter(e=>!s.code||s.code===e.evidence);
      return {...s,src,dst,edge:matching.length===1?matching[0]:null};
    })}));
  }
  // Stop at the first structural difference. Retain the JSON type in the message.
  function difference(expected,actual,path=''){
    if(expected===actual)return '';
    if(expected && actual && typeof expected==='object' && typeof actual==='object'
       && Array.isArray(expected)===Array.isArray(actual)){
      for(const key of new Set([...Object.keys(expected),...Object.keys(actual)])){
        const at=Array.isArray(expected)?path+'['+key+']':(path?path+'.':'')+key;
        const diff=difference(Object.hasOwn(expected,key)?expected[key]:undefined,Object.hasOwn(actual,key)?actual[key]:undefined,at);
        if(diff)return diff;
      }
      return '';
    }
    const value=x=>x===undefined?'missing':JSON.stringify(x);
    return (path||'Output')+' · Expected '+value(expected)+' · Received '+value(actual);
  }
  function journeys(d,model){
    const filter=restrict(model);
    const all=routes(model,d.delivery?.journeys||[]);
    const route=all.find(r=>r.name===state.journey)||all[0];
    const back=filter+'<button data-st="system">System ↗</button>';
    if(!route){
      state.journey='';
      return {title:'Journeys',tools:back,meta:'No mapped routes',subtitle:'Follow a request through the project.',
        body:note('No service links or journey definitions found. Add the steps and example data in .codemap/journeys.json.')};
    }
    state.journey=route.name;
    if(!Number.isInteger(state.hop)||!route.steps[state.hop])state.hop=0;
    const step=route.steps[state.hop],n=route.steps.length;
    const comparable=s=>s.actual!==undefined&&s.expected!==undefined&&![s.actual,s.expected].some(v=>v.includes('[hidden]'));
    const mismatch=s=>comparable(s)&&s.expected!==s.actual;
    const first=route.steps.findIndex(mismatch);
    const tools=select('st-journey',route.direct?'Project link':'Journey',all.map(r=>[r.name,r.name]),route.name)+back;
    const rows=route.steps.map((s,i)=>'<button data-hop="'+i+'" aria-pressed="'+(i===state.hop)+'"><em>'+String(i+1).padStart(2,'0')+'</em><span><b>'+
      esc(s.title)+'</b><span>'+esc(s.from)+' → '+esc(s.to)+'</span></span>'+(!s.edge?'<strong>Missing</strong>':mismatch(s)?'<strong>Differs</strong>':'')+'</button>').join('');
    const payload=(title,s)=>'<div><small>'+title+'</small><pre>'+esc(s===undefined?'Not supplied':JSON.stringify(JSON.parse(s),null,2))+'</pre></div>';
    const detail='<section class="st-info st-detail" aria-live="polite"><small>Step '+(state.hop+1)+' of '+n+'</small><h2>'+esc(step.title)+'</h2>'+
      '<p>'+esc(step.from)+' → '+esc(step.to)+'</p>'+
      (step.edge?'<button class="st-ref" '+target(model.index.get(step.src),step.edge)+'>'+esc(step.edge.evidence)+' · Open in Infra ↗</button>':
        warning('This connection is missing or ambiguous in the current project.'))+
      (route.direct?'<p>Only the connection is known. This project has no recorded journey or payload.</p>':
        '<div class="st-payload">'+payload('Input',step.input)+payload('Expected output',step.expected)+
        (step.actual!==undefined?payload('Example result',step.actual):'')+'</div>')+
      (comparable(step)?'<b class="'+(mismatch(step)?'st-bad':'st-good')+'">'+
        (mismatch(step)?esc(difference(JSON.parse(step.expected),JSON.parse(step.actual))):'The result matches the expected output.')+'</b>':'')+
      '<div class="st-buttons"><button data-hop="'+(state.hop-1)+'" '+(!state.hop?'disabled':'')+'>← Previous</button><button data-hop="'+(state.hop+1)+'" '+(state.hop===n-1?'disabled':'')+'>Next →</button></div></section>';
    return {title:route.direct?'Project connections':route.name,tools,
      subtitle:route.direct?'The files show direct links. No journey sequence is recorded.':'Amber marks this step. The other highlighted arrows belong to the same journey.',
      meta:route.direct?'From project files':count(n,'step')+' · Example data · .codemap/journeys.json',
      body:grouped(model,route).html+'<div class="st-split"><div class="st-info st-steps">'+
        (first>=0?'<button class="st-error" data-hop="'+first+'">First difference · Step '+(first+1)+' ↗</button>':'')+rows+'</div>'+detail+'</div>'};
  }
  const statusNames=new Map(Object.entries({failure:'Failed',success:'Passed',cancelled:'Cancelled',skipped:'Skipped',in_progress:'Running',waiting:'Waiting'}));
  function ci(d){
    const flows=d.delivery?.workflows||[];
    const flow=flows.find(w=>w.path===state.workflow)||flows.find(w=>w.jobs.some(j=>j.status==='failure'))||flows[0];
    if(!flow){
      state.workflow='';
      return {title:'Build and deployment',subtitle:'Follow checks, builds and deployments from project files.',tools:'',meta:'CI/CD',
        body:note('No supported jobs found. CodeMap reads .github/workflows/*.yml, .yaml and .gitlab-ci.yml in this project.')};
    }
    const jobs=flow.jobs, byId=new Map(jobs.map(j=>[j.id,j]));
    const job=byId.get(state.job)||jobs.find(j=>j.status==='failure')||jobs[0];
    state.workflow=flow.path; state.job=job.id;
    const status=j=>statusNames.get(j.status)||(j.manual?'Manual':'No result');
    const nodes=jobs.map(j=>({id:j.id,attrs:'data-job="'+esc(j.id)+'" aria-pressed="'+(job===j)+'" title="'+esc(j.name)+'"',
      cls:(job===j?'selected ':'')+(j.status||''),body:'<i></i><span><small>'+status(j)+'</small><b>'+esc(j.name)+'</b></span>'}));
    const edges=jobs.flatMap(j=>j.needs.map(id=>({src:id,dst:j.id,hot:job===j||job.id===id})));
    const jump=id=>byId.has(id)?'<button data-job="'+esc(id)+'">'+esc(byId.get(id).name)+' ↗</button>':'<span>Unknown job · '+esc(id)+'</span>';
    const next=jobs.filter(j=>j.needs.includes(job.id));
    const detail='<section class="st-info st-job"><div><small>Selected job · '+status(job)+'</small><h2>'+esc(job.name)+'</h2><code>'+
      esc(flow.path)+(job.line?':'+job.line:'')+'</code>'+(job.environment?'<p>Environment · '+esc(job.environment)+'</p>':'')+'</div>'+
      '<div><small>Needs</small>'+(job.needs.map(jump).join('')||'No preceding job')+'<small>Followed by</small>'+
      (next.map(j=>jump(j.id)).join('')||'No dependent job')+'</div><div><small>Steps</small>'+
      (job.steps.length?'<ol>'+job.steps.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ol>':'No named steps in this file.')+'</div></section>';
    const failed=jobs.filter(j=>j.status==='failure');
    return {title:flow.name,subtitle:flow.provider+' · '+(flow.events.length?'Starts on '+flow.events.join(', '):'Workflow from project files'),
      tools:select('st-workflow','Workflow',flows.map(w=>[w.path,w.name]),flow.path),
      meta:count(jobs.length,'job')+' · '+(flow.run||(flow.stale?'Saved result belongs to another commit':'Configuration only · No saved run')),
      body:(failed.length?'<div class="st-failures">'+failed.map(j=>'<button data-job="'+esc(j.id)+'">Failed · '+esc(j.name)+' ↗</button>').join('')+'</div>':'')+
        graph(nodes,edges)+detail};
  }
  function render(d,view){
    if(view==='infra'||(view==='system'&&!d.infra?.resources.length))return null;
    if(view==='history')return Live.history(d,select);
    const page=view==='ci'?ci(d):view==='journeys'?journeys(d,topology(d)):system(topology(d));
    const errors=(d.delivery?.invalid||[]).filter(path=>view==='ci'?!path.endsWith('/journeys.json'):view==='journeys'&&path.endsWith('/journeys.json'));
    if(errors.length)page.body=warning('Could not read '+errors.join(', '))+page.body;
    return Live.enhance(d,view,page,graph,select);
  }
  function interact(el){
    if(Live.act(el))return "render";
    const a=el.dataset;
    if(el.id==='st-journey'){state.journey=el.value;state.hop=0;}
    else if(el.id==='st-workflow'){state.workflow=el.value;state.job=null;}
    else if(el.id==='st-source'){Infra.source=el.value;selected='';state.journey='';state.hop=0;open.clear();}
    else if('family' in a){selected=a.family;open.add(selected);}
    else if('close' in a){open.delete(a.close);selected='';}
    else if('job' in a)state.job=a.job;
    else if('hop' in a)state.hop=Number(a.hop);
    else if(a.st==='clear')selected='';
    else if(a.st==='system'||a.st==='journeys'){Plan.choose(a.st);return 'handled';}
    else if(a.st){
      const canvas=document.querySelector('.st-graph');
      const base=Math.min(1,canvas.parentElement.parentElement.clientWidth/canvas.offsetWidth);
      const ratio=zoom || base/Math.max(.71,base);
      zoom=a.st==='fit'?0:Math.min(2,Math.max(.2,ratio+(a.st==='in'?.2:-.2)));
      fit();return 'handled';
    }else return false;
    return 'render';
  }
  return {render,interact,fit,url,reset};
})();
