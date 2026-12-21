/* Run state belongs to one checkout. The map itself continues to show the original files. */
const Factory = (() => {
  const dialog = document.createElement('dialog');
  dialog.id = 'factory';
  dialog.setAttribute('aria-label', 'Software factory');
  document.body.append(dialog);
  const button = document.querySelector('#factory-open');
  // Keep the artwork mounted across status updates so playback stays continuous.
  dialog.innerHTML = '<div class="fc-tools"><button type="button" aria-label="Close" data-job="close">×</button></div>'+
    '<header><div class="fc-art" aria-hidden="true">'+
    '<video muted playsinline loop preload="none"></video></div>'+
    '<div class="fc-brand"><small>CodeMap</small><strong tabindex="-1" autofocus>Factory</strong><span></span></div>'+
    '<button type="button" data-job="motion" hidden></button></header>'+
    '<div class="fc-sr" role="status"></div><main></main><p class="fc-error" role="alert"></p>';
  const panel=dialog.querySelector('main');
  const announcement=dialog.querySelector('[role=status]');
  const video=dialog.querySelector('video');
  const motion=dialog.querySelector('[data-job=motion]');
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let paused=false;
  function motionLabel(){
    motion.textContent=video.paused?'▶':'Ⅱ';
    motion.setAttribute('aria-label', video.paused?'Play animation':'Pause animation');
  }
  function syncMotion(){
    motion.hidden=reduced.matches || !!video.error;
    video.hidden=motion.hidden;
    if(!dialog.open || motion.hidden || paused){
      video.pause();
      return;
    }
    if(!video.hasAttribute('src'))video.src='/static/factory.mp4';
    video.muted=true;
    video.play().catch(motionLabel);
  }
  video.onplaying=video.onpause=motionLabel;
  video.onerror=()=>{ motion.hidden=true;video.hidden=true; };
  reduced.addEventListener('change',syncMotion);
  motionLabel();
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
    const linked = selected ? '<section class="fc-linked"><div><small>Selected plan</small><h3>'+esc(selected.ticket)+' · '+esc(selected.title)+
      '</h3></div>'+task('prepare','Inspect plan')+'</section>' : '';
    return '<form><label class="fc-goal" for="fc-goal">What should change?</label>'+
      '<p>Start with an empty folder or change an existing project. Review the plan before building.</p>'+
      '<textarea id="fc-goal" name="goal" rows="4" required maxlength="4000" '+
      'placeholder="Only ship paid orders. Hold any order that has no payment status.">'+esc(previous?.goal || '')+'</textarea>'+
      details('Advanced · Ticket ID and files',
        '<label>Ticket ID<input name="ticket" value="'+esc(previous?.entered_ticket || '')+'" placeholder="Create automatically" pattern="[A-Z][A-Z0-9]*-[0-9]+" maxlength="80"></label>'+
        '<label>Existing files<input name="files" placeholder="Find automatically"></label>'+
        '<label>New files<input name="create" placeholder="For example, src/app.js"></label>'+
        '<p>To limit the change, list new or existing files separated by commas.</p>',!!previous?.entered_ticket)+
      '<div class="fc-submit"><p class="fc-disclosure">Claude receives your request, file and function names, and selected code. Leave out private data.</p>'+
      '<button class="primary" type="submit">Generate plan</button></div></form>'+linked;
  }

  function timeline(r) {
    const phases=['Plan','Build','Check','Review','Draft'];
    const index = {Planning:0,'Awaiting approval':0,Building:1,Correcting:1,Checking:2,Reviewing:3,
                   'Ready for review':3,'Draft prepared':4}[r.state];
    return '<ol class="fc-track" aria-label="Run progress">'+phases.map((name,i)=>{
      const state = i<index || i===index && ['Ready for review','Draft prepared'].includes(r.state)
        ? 'complete' : i===index ? 'current':'';
      const current=state==='current'?' aria-current="step"':'';
      const label=state==='complete'?'Complete':'Step '+(i+1);
      return '<li class="'+state+'"'+current+'><i class="fc-sr">'+label+' </i><span aria-hidden="true">'+
        (state==='complete'?'✓':'0'+(i+1))+'</span>'+name+'</li>';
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
      '</p><code>'+esc(s.files.map(f=>(r.create?.includes(f)?'Create ':'Edit ')+f).join(' · '))+'</code>').join('')+why+
      (r.dependencies?.length?'<p>Required packages · '+esc(r.dependencies.join(', '))+'. Factory runs offline and installs nothing.</p>':'')+
      '<table><thead><tr><th>Input</th><th>Expected</th><th>Result</th></tr></thead><tbody>'+rows+'</tbody></table>'+
      details('Test code',Object.entries(r.tests).map(([file,text])=>'<b>'+esc(file)+'</b>'+code(text)).join(''))+
      (Object.keys(r.source).length?details('Source before the change',Object.entries(r.source).map(([file,text])=>'<b>'+esc(file)+'</b>'+code(text)).join('')):'')+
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
    }else if(r.draft && r.create?.length){
      controls=task('bundle','Download files (.zip)',true);
    }else if(active(r)){
      controls=task('cancel','Cancel run');
    }
    if(!active(r)) controls += task('new','New run');
    if(r.discover && ['Blocked','Awaiting approval'].includes(r.state)) controls += task('revise','Edit request');
    const headline=r.plan?.title || 'Your request';
    return timeline({state})+'<div class="fc-state" data-state="'+esc(state)+'"><b>'+esc(state)+'</b><p>'+
      esc(r.message)+'</p><span>'+stats+'</span></div>'+
      '<small>'+esc(r.ticket)+' / '+esc(r.branch || 'Local copy')+'</small><h2>'+esc(headline)+'</h2>'+
      (r.goal!==headline?'<p>'+esc(r.goal)+'</p>':'')+
      (match && match.considered<match.eligible?'<p>The planner considered '+match.considered+' of '+match.eligible+' eligible files.</p>':'')+
      (r.draft && r.create?.length?'<p>The ZIP contains the approved implementation files.'+(r.create.includes('index.html')?' Unzip it and open index.html.':'')+'</p>':'')+
      (r.draft?details('Pull request draft',code(r.draft)+task('save-draft','Save draft'),true):'')+
      (r.patch?details('Proposed changes',code(r.patch)+task('save-patch','Save patch'),!r.draft):'')+
      (r.reviews.length>1?details('What the first review caught','<p>'+esc(r.reviews[0].summary)+'</p>'):'')+
      (review?'<section><small>'+(r.stale?'Previous review':'Independent review')+' · '+esc(review.verdict)+'</small><p>'+esc(review.summary)+'</p>'+
        review.findings.map(f=>'<p>'+esc(f)+'</p>').join('')+'</section>':'')+
      (check?'<p>'+esc(check.suites?check.suites+' additional project suite(s)':'Only the listed checks ran.')+'</p>':'')+
      (r.omitted?.length?details('Excluded from the private copy ('+r.omitted.length+')',
        '<p>Tests cannot use these files or folders. A trailing slash excludes the whole folder.</p>'+code(r.omitted.join('\n'))):'')+
      proposal(r)+details('Run history and evidence',log+task('evidence','Save evidence')+(r.record?task('record','Save change record'):''))+
      folderDetails()+'<footer>'+controls+'</footer>';
  }

  function folderDetails(){
    const history=data.history.map(r=>'<p><code>'+time(r.created)+'</code> · '+esc(r.ticket)+' · '+esc(r.state)+' · '+cost(r)+'</p>').join('');
    return details('Project folder'+(history?' and recent runs':''),code(data.checkout)+history);
  }

  function show(content) {
    dialog.querySelector('.fc-brand span').textContent=project;
    dialog.querySelector('.fc-error').textContent='';
    panel.innerHTML=content;
    const state=panel.querySelector('.fc-state')?.dataset.state || '';
    if(announcement.textContent!==state)announcement.textContent=state;
    dialog.scrollTop=0;
  }

  function render(){
    if(!data.enabled){
      show('<h2>Factory is off for this folder</h2><p>Enable it only for a project you trust. The project stays unchanged during a run.</p>'+
        code('.venv/bin/python scripts/studio.py --repo ./project --factory ./project')+
        '<p>See docs/factory.md for the test image and agent setup.</p>');
      return;
    }
    const fresh = startFresh && !active(data.run);
    startFresh = false;
    show(data.run && !fresh?result(data.run):form()+folderDetails());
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
      panel.querySelectorAll('button').forEach(b=>b.disabled=true);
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

  function download(name, text, type='text/plain') {
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([text],{type}));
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
    syncMotion();
    request();
  };
  dialog.onclose=()=>{
    video.pause();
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
    if(values.create.trim())body.create=values.create.split(',').map(v=>v.trim());
    if(values.files.trim())body.files=values.files.split(',').map(v=>v.trim());
    request(body);
  };
  dialog.onclick=async e=>{
    const action=e.target.closest('button')?.dataset.job;
    if(!action)return;
    if(action==='close')return dialog.close();
    if(action==='motion'){
      paused=!video.paused;
      syncMotion();
      return;
    }
    const r=data.run;
    if(action==='new' || action==='revise')return show(form(action==='revise'?r:null)+folderDetails());
    if(action==='prepare')return request({action,ticket:selected.ticket});
    if(action==='approve')return request({action,version:r.version,parallel:!!dialog.querySelector('#fc-parallel')?.checked});
    if(action==='draft')return request({action,snapshot:r.snapshot});
    if(action==='cancel')return request({action});
    if(['bundle','save-patch','save-draft','record','evidence'].includes(action)){
      const token=seq;
      try{
        const options={cache:'no-store',headers:{'X-CodeMap':'factory'}};
        if(action==='bundle'){
          options.method='POST';
          options.headers['Content-Type']='application/json';
          options.body=JSON.stringify({action,id:r.id,snapshot:r.snapshot});
        }
        const response=await fetch(endpoint,options);
        const latest=await response.json();
        if(token!==seq || !dialog.open)return;
        if(action==='bundle'){
          if(!response.ok || !latest.bundle)throw Error(latest.error || 'Cannot verify the current files.');
          const bytes=Uint8Array.from(atob(latest.bundle),c=>c.charCodeAt(0));
          return download(r.ticket+'.zip',bytes,'application/zip');
        }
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
