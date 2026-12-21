/* Run state belongs to one checkout. The map itself continues to show the original files. */
const Factory = (() => {
  const dialog = document.createElement('dialog');
  dialog.id = 'factory';
  dialog.setAttribute('aria-label', 'Software factory');
  document.body.append(dialog);
  const button = document.querySelector('#factory-open');
  const active = r => ['Planning','Building','Checking','Reviewing','Correcting'].includes(r?.state);
  const task = (id, text, primary=false) =>
    '<button type="button" data-job="'+id+'" class="'+(primary?'primary':'')+'">'+text+'</button>';
  const details = (name, html, open=false) =>
    '<details'+(open?' open':'')+'><summary>'+esc(name)+'</summary>'+html+'</details>';
  const code = s => '<pre>'+esc(s)+'</pre>';
  const time = t => new Date(t*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
  const cost = r => r.agents.some(a=>a.usd == null) ? 'Cost unavailable' :
    '$'+r.agents.reduce((n,a)=>n+a.usd,0).toFixed(3)+' estimated';
  let endpoint, project, data, selected, timer, seq=0;
  let deepLink = new URLSearchParams(location.search).get('factory');
  let startFresh = deepLink === 'new';

  function form(previous) {
    const linked = selected ? '<section><small>Selected plan</small><h3>'+esc(selected.ticket)+' · '+esc(selected.title)+
      '</h3>'+task('prepare','Inspect plan')+'</section>' : '';
    return '<form><small>New request</small>'+
      '<label class="fc-goal">What should change?<textarea name="goal" rows="4" required maxlength="4000" '+
      'placeholder="Only ship paid orders. Hold any order that has no payment status.">'+esc(previous?.goal || '')+'</textarea></label>'+
      '<p>CodeMap finds the files and suggests tests. You approve the plan before the build starts.</p>'+
      details('Advanced · Ticket ID and files',
        '<label>Ticket ID<input name="ticket" value="'+esc(previous?.entered_ticket || '')+'" placeholder="Create automatically" pattern="[A-Z][A-Z0-9]*-[0-9]+" maxlength="80"></label>'+
        '<label>Implementation files<input name="files" placeholder="Find automatically"></label>'+
        '<p>To limit the change, list existing files separated by commas.</p>',!!previous?.entered_ticket)+
      '<p class="fc-disclosure">Claude receives your request, file and function names, and selected code. Leave out private data.</p>'+
      '<button class="primary" type="submit">Generate plan</button></form>'+linked;
  }

  function timeline(r) {
    const phases=['Plan','Build','Check','Review','Draft'];
    const index = {Planning:0,'Awaiting approval':0,Building:1,Correcting:1,Checking:2,Reviewing:3,
                   'Ready for review':3,'Draft prepared':4}[r.state];
    return '<ol class="fc-track">'+phases.map((name,i)=>{
      const state = i<index || i===index && ['Ready for review','Draft prepared'].includes(r.state)
        ? 'complete' : i===index ? 'current':'';
      return '<li class="'+state+'">'+name+'</li>';
    }).join('')+'</ol>';
  }

  function proposal(r) {
    if(!r.plan) return '';
    const latest=r.checks.at(-1);
    const match=r.discovery;
    const why=match?.reason?'<p><b>Why these files</b> · '+esc(match.reason)+'</p>':'';
    const rows=r.cases.map((c,i)=>'<tr><td>'+esc(c.input)+'</td><td>'+esc(c.expected)+'</td><td>'+
      esc(latest?.statuses?.[i] || 'Proposed')+'</td></tr>').join('');
    return '<section><small>'+(r.approved_at?'Approved scope':'Proposed scope')+
      '</small>'+r.plan.steps.map(s=>'<h3>'+esc(s.title)+'</h3><p>'+esc(s.does || '')+
      '</p><code>'+esc(s.files.join(' · '))+'</code>').join('')+why+
      '<table><thead><tr><th>Input</th><th>Expected</th><th>Result</th></tr></thead><tbody>'+rows+'</tbody></table>'+
      details('Test code',Object.entries(r.tests).map(([file,text])=>'<b>'+esc(file)+'</b>'+code(text)).join(''))+
      details('Source before the change',Object.entries(r.source).map(([file,text])=>'<b>'+esc(file)+'</b>'+code(text)).join(''))+
      '</section>';
  }

  function result(r) {
    const state = r.stale ? 'Files changed' : r.state;
    const review = r.reviews.at(-1);
    const log=r.events.map(e=>'<p><code>'+time(e.at)+'</code> &nbsp; <b>'+esc(e.state)+'</b> · '+esc(e.message)+'</p>').join('');
    const check=r.checks.at(-1);
    const match=r.discovery;
    const stats = (r.attempt?'Attempt '+r.attempt+' of 2 · ':'')+Math.round((r.updated-r.created)*1e1)/10+' s elapsed · '+cost(r);
    let controls='';
    if(!r.stale && r.state==='Awaiting approval'){
      controls='<p>Claude receives the ticket, plan, named source and tests. Only the private copy changes. Docker runs checks offline. One correction allowed.</p>'+
        (r.files.length>1?'<label class="fc-choice"><input id="fc-parallel" type="checkbox"> Build separate files in parallel</label>':'')+
        task('approve','Approve and build',true);
    }else if(!r.stale && r.state==='Ready for review'){
      controls=task('draft','Prepare local draft',true);
    }else if(active(r)){
      controls=task('cancel','Cancel run');
    }
    if(!active(r)) controls += task('new','New run');
    if(r.discover && ['Blocked','Awaiting approval'].includes(r.state)) controls += task('revise','Edit request');
    return '<small>'+esc(r.ticket)+' / '+esc(r.branch || 'Local copy')+'</small><h2>'+esc(r.plan?.title || r.goal)+'</h2>'+
      (r.goal!==r.plan?.title?'<p>'+esc(r.goal)+'</p>':'')+timeline({state})+'<div class="fc-state" data-state="'+esc(state)+'"><b>'+esc(state)+'</b><p>'+
      esc(r.message)+'</p><span>'+stats+'</span></div>'+
      (match && match.considered<match.eligible?'<p>The planner considered '+match.considered+' of '+match.eligible+' eligible files.</p>':'')+
      (r.draft?details('Pull request draft',code(r.draft)+task('save-draft','Save draft'),true):'')+
      (r.patch?details('Proposed changes',code(r.patch)+task('save-patch','Save patch'),!r.draft):'')+
      (r.reviews.length>1?details('What the first review caught','<p>'+esc(r.reviews[0].summary)+'</p>'):'')+
      (review?'<section><small>'+(r.stale?'Previous review':'Independent review')+' · '+esc(review.verdict)+'</small><p>'+esc(review.summary)+'</p>'+
        review.findings.map(f=>'<p>'+esc(f)+'</p>').join('')+'</section>':'')+
      (check?'<p>'+esc(check.suites?check.suites+' additional project suite(s)':'Only the listed checks ran.')+'</p>':'')+
      (r.omitted?.length?details('Excluded from the private copy ('+r.omitted.length+')',
        '<p>Tests cannot use these files or folders. A trailing slash excludes the whole folder.</p>'+code(r.omitted.join('\n'))):'')+
      proposal(r)+details('Run history and evidence',log+task('evidence','Save evidence')+(r.record?task('record','Save change record'):''))+
      '<footer>'+controls+'</footer>';
  }

  function show(content) {
    dialog.innerHTML='<header><div><small>CodeMap / '+esc(project)+'</small><strong>Factory</strong></div>'+
      task('close','Close')+'</header><main>'+content+'</main><p class="fc-error" role="alert"></p>';
    dialog.scrollTop=0;
  }

  function render(){
    if(!data.enabled){
      show('<h2>Factory is off for this folder</h2><p>Enable it only for a project you trust. The project stays unchanged during a run.</p>'+
        code('.venv/bin/python scripts/studio.py --repo ./project --factory ./project')+
        '<p>See docs/factory.md for the test image and agent setup.</p>');
      return;
    }
    const history=data.history.map(r=>'<p><code>'+time(r.created)+'</code> · '+esc(r.ticket)+' · '+esc(r.state)+' · '+cost(r)+'</p>').join('');
    const fresh = startFresh && !active(data.run);
    startFresh = false;
    show('<div class="fc-root">'+esc(data.checkout)+'</div>'+(data.run && !fresh?result(data.run):form())+
         (history?details('Recent runs in this folder',history):''));
    button.textContent=active(data.run)?'Factory · Running':'Factory';
  }

  async function request(body) {
    const token=++seq;
    clearTimeout(timer);
    const opts={cache:'no-store',headers:{'X-CodeMap':'factory'}};
    if(body){
      opts.method='POST';
      opts.headers['Content-Type']='application/json';
      opts.body=JSON.stringify({...body,id:data.run?.id || null});
      dialog.querySelectorAll('button:not([data-job=close])').forEach(b=>b.disabled=true);
    }
    try{
      const response=await fetch(endpoint,opts);
      const reply=await response.json();
      if(token!==seq)return;
      if(!response.ok)throw Error(reply.error);
      if(body)return request();
      const changed = JSON.stringify(data)!==JSON.stringify(reply);
      data=reply;
      if(changed && dialog.open)render();
      if(!dialog.open) button.textContent = active(data.run) ? 'Factory · Running' : 'Factory · View run';
      if(active(data.run))timer=setTimeout(()=>request(),900);
    }catch(error){
      if(token!==seq)return;
      dialog.querySelectorAll('button').forEach(b=>b.disabled=false);
      dialog.querySelector('.fc-error').textContent=error.message+' Reopen Factory to refresh.';
    }
  }

  function download(name, text) {
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([text],{type:'text/plain'}));
    a.download=name;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  }

  button.onclick=()=>{
    if(!snap?.repo)return;
    selected=snap.plans.find(p=>p.ticket===ui.plan);
    const checkout=selected?._source?.repo || snap.repo;
    endpoint='/api/map/factory?'+new URLSearchParams({project:snap.project,checkout});
    data=null;
    show('<p>Reading run history…</p>');
    dialog.showModal();
    request();
  };
  dialog.onclose=()=>{
    clearTimeout(timer);
    if(active(data?.run))timer=setTimeout(()=>request(),1500);
    else seq++;
  };
  dialog.addEventListener('invalid',e=>{
    const advanced=e.target.closest('details');
    if(advanced)advanced.open=true;
  },true);
  dialog.onsubmit=e=>{
    e.preventDefault();
    const values=Object.fromEntries(new FormData(e.target));
    const body={action:'prepare',goal:values.goal.trim()};
    if(!body.goal){
      dialog.querySelector('.fc-error').textContent='Describe what should change.';
      return;
    }
    if(values.ticket)body.ticket=values.ticket;
    if(values.files.trim())body.files=values.files.split(',').map(v=>v.trim());
    request(body);
  };
  dialog.onclick=async e=>{
    const action=e.target.closest('button')?.dataset.job;
    if(!action)return;
    if(action==='close')return dialog.close();
    const r=data.run;
    if(action==='new' || action==='revise')return show(form(action==='revise'?r:null));
    if(action==='prepare')return request({action,ticket:selected.ticket});
    if(action==='approve')return request({action,version:r.version,parallel:!!dialog.querySelector('#fc-parallel')?.checked});
    if(action==='draft')return request({action,snapshot:r.snapshot});
    if(action==='cancel')return request({action});
    if(['save-patch','save-draft','record','evidence'].includes(action)){
      const token=seq;
      try{
        const response=await fetch(endpoint,{cache:'no-store',headers:{'X-CodeMap':'factory'}});
        const latest=await response.json();
        if(token!==seq || !dialog.open)return;
        if(!response.ok || !latest.enabled)throw Error('Cannot verify the current files.');
        if(latest.run?.id!==r.id || latest.run?.state!==r.state || latest.run?.stale!==r.stale){
          data=latest;render();return;
        }
      }catch(error){
        dialog.querySelector('.fc-error').textContent=error.message;return;
      }
    }
    if(action==='save-patch')return download(r.ticket+'.patch',r.patch);
    if(action==='save-draft')return download(r.ticket+'.md',r.draft);
    if(action==='record')return download(r.record_name,JSON.stringify(r.record,null,2));
    if(action==='evidence')return download(r.ticket+'-evidence.json',JSON.stringify(r,null,2));
  };
  return {project(name){
    if(project!==name){
      seq++;clearTimeout(timer);data=null;dialog.close();project=name;button.textContent='Factory';
    }
    if(['1','new'].includes(deepLink) && name){deepLink=null;queueMicrotask(()=>button.click());}
  }};
})();
