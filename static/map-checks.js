/* Review is independent of the tested/done lamps. Never launch tests on page load. */
const PlanChecks=(()=>{
  let current, dialog, deepLink=new URLSearchParams(location.search).get('checks')==='1';
  const valid=s=>s===current && snap?.repo===s.repo && ui.plan===s.ticket && !$('#plan').hidden && document.body.classList.contains('view-plan');
  const labels={passed:'Passed',failed:'Failed',unverified:'Unverified',waiting:'Not run'};
  const counts=rows=>['passed','failed','unverified'].map(key=>{
    const n=rows.filter(v=>v===key).length;
    return n?n+' '+key:'';
  }).filter(Boolean).join(' · ');
  function mark(){
    const s=current,open=$('#check-open'),step=$('#check-step');
    if(!open)return;
    const data=s?.data;
    const show=s&&valid(s)&&data&&data.available!==false;
    open.hidden=!show;
    if(step)step.hidden=true;
    for(const el of document.querySelectorAll('[data-check-state]'))delete el.dataset.checkState;
    if(!show)return;
    const statuses=data.last?.statuses;
    open.textContent=data.error?'Check setup':s.busy==='run'?'Running checks…':statuses?counts(statuses):data.stale?'Rerun checks':data.approved?'Run checks':'Review checks';
    open.classList.toggle('has-failure',!!statuses?.includes('failed'));
    open.onclick=()=>showDialog(s);
    if(!data.rows)return;
    const byStep=new Map();
    data.rows.forEach((row,i)=>{
      if(!byStep.has(row.step))byStep.set(row.step,[]);
      byStep.get(row.step).push(statuses?.[i]||'waiting');
    });
    for(const el of document.querySelectorAll('#world3d .slab')){
      const results=byStep.get(el.dataset.step);
      if(results&&statuses)el.dataset.checkState=['failed','unverified','passed'].find(v=>results.includes(v));
    }
    if(step&&byStep.has(step.dataset.checkStep)){
      step.hidden=false;
      step.textContent=statuses?counts(byStep.get(step.dataset.checkStep)):'Checks';
      step.onclick=()=>showDialog(s,step.dataset.checkStep);
    }
  }
  function failure(d,i){
    const row=d.rows[i], proof=d.last.details?.[i];
    if(!proof)return '<div class="ck-trace">This run saved no trace. Run checks again.</div>';
    const code=proof.line?d.sources[row.file].split('\n')[proof.line-1]?.trim():'';
    const title=proof.left===undefined?esc(proof.reason):
      '<span>'+(proof.operands?'Left ':'Expected ')+esc(proof.operands?proof.left:proof.right)+'</span>'+
      '<span>'+(proof.operands?'Right ':'Received ')+esc(proof.operands?proof.right:proof.left)+'</span>';
    const calls=(proof.calls||[]).map((c,n)=>
      '<div class="ck-hop"><b>'+(n+1)+' &nbsp; '+esc(c.name)+'</b> <small>'+esc(c.file)+':'+Number(c.line)+' · '+Number(c.ms)+' ms</small>'+
      '<code>'+esc(JSON.stringify(c.input))+' → '+esc(c.exception?'Exception':JSON.stringify(c.actual)??'No return recorded')+'</code></div>').join('');
    return '<div class="ck-trace"><strong>'+title+'</strong>'+
      '<div class="ck-location">'+esc(row.file)+(code?':'+Number(proof.line):'')+'</div>'+
      (code?'<code>'+esc(code)+'</code>':'')+
      (calls||'<p>No calls were recorded for this test.</p>')+
      (proof.partial?'<p>Only part of this trace was recorded.</p>':'')+'</div>';
  }
  function render(s){
    if(!dialog?.open||!valid(s))return;
    const d=s.data;
    const close='<button id="ck-close" aria-label="Close checks">×</button>';
    const head='<header><div><small>'+esc(s.ticket)+' &nbsp; / &nbsp; Plan checks</small><h2>'+esc(d.title||"Check setup")+'</h2></div>'+close+'</header>';
    if(d.error||d.available===false){
      dialog.innerHTML=head+'<p role="alert">'+esc(d.error||'This check list is no longer available.')+'</p>';
      $('#ck-close').onclick=()=>dialog.close();
      return;
    }
    const statuses=d.last?.statuses;
    const caption=s.busy==='run'?'Running project tests…':statuses?counts(statuses):d.stale?'Files changed. Run these checks again.':d.changed?'The plan or tests changed. Review them again.':d.approved?'Approved · Ready to run':'Review the expected behaviour and test code.';
    const active=s.trace??statuses?.indexOf('failed');
    const rows=d.rows.map((row,i)=>{
      const status=statuses?.[i]||'waiting';
      const failed=status==='failed', expanded=failed&&active===i;
      const badge=failed?'<button class="ck-result" data-trace="'+i+'" aria-expanded="'+expanded+'">Failed '+(expanded?'▴':'▾')+'</button>':'<span class="ck-result">'+labels[status]+'</span>';
      return '<tr class="ck-'+status+(row.step===s.step?' ck-focus':'')+'"><td><button data-jump="'+esc(row.step)+'">'+esc(row.title)+' ↗</button><span>'+esc(row.component)+'</span></td><td>'+esc(row.input)+'</td><td>'+esc(row.expected)+'</td><td>'+badge+'</td><td><button class="ck-name" data-case="'+i+'">'+esc(row.test)+'</button></td></tr>'+(expanded?'<tr><td class="ck-detail" colspan="5">'+failure(d,i)+'</td></tr>':'');
    }).join('');
    const source=Object.entries(d.sources).map(([file,code],i)=>'<details id="ck-src-'+i+'"><summary>'+esc(file)+'<span>'+(file.endsWith('.py')?'pytest':file.endsWith('.go')?'Go':file.endsWith('.rs')?'Cargo':'Node.js')+'</span></summary><pre>'+esc(code)+'</pre></details>').join('');
    const controls=!d.enabled?'Test execution is off. Start Studio with --allow-tests for this trusted project.':
      (d.approved?'<button data-action="revoke">Withdraw approval</button>':'')+
      '<button class="ck-primary" data-action="'+(d.approved?'run':'approve')+'" '+(d.approved&&!d.complete?'disabled':'')+'>'+
      (s.busy==='run'?'Running…':d.approved?'Run checks':'Approve checks')+'</button>';
    const selected=dialog.querySelector('details[open]')?.id;
    dialog.innerHTML=head+'<section><div class="ck-progress" role="status"><b>'+esc(caption)+'</b><span>'+
      esc(d.last?new Date(d.last.at*1000).toLocaleString():d.rows.length+' checks')+'</span></div>'+
      '<div class="ck-scroll"><table><thead><tr><th>Plan step</th><th>Input</th><th>Expected</th><th>Result</th><th>Test code</th></tr></thead><tbody>'+rows+'</tbody></table></div>'+
      (d.last?.issues||[]).map(x=>'<p>'+esc(x)+'</p>').join('')+
      (d.fields?.length?'<p>Record values for '+esc(d.fields.join(', '))+'</p>':'')+
      '<h3>Test files</h3>'+source+
      (!d.complete?'<p>List existing individual files for the plan steps before running.</p>':'')+
      (s.message?'<p role="alert">'+esc(s.message)+'</p>':'')+'</section>'+
      '<footer><p>Approval covers this plan and these tests. Running them executes local project code with your permissions.</p>'+controls+'</footer>';
    if(selected&&$('#'+selected))$('#'+selected).open=true;
    $('#ck-close').onclick=()=>dialog.close();
    dialog.querySelectorAll('[data-trace]').forEach(b=>b.onclick=()=>{
      const i=Number(b.dataset.trace);
      s.trace=active===i?-1:i;
      render(s);
      dialog.querySelector('[data-trace="'+i+'"]').focus();
    });
    dialog.querySelectorAll('[data-case]').forEach(b=>b.onclick=()=>{
      const el=$('#ck-src-'+Object.keys(d.sources).indexOf(d.rows[b.dataset.case].file));
      el.open=true;el.scrollIntoView({block:'nearest'});el.querySelector('summary').focus({preventScroll:true});
    });
    dialog.querySelectorAll('[data-action]').forEach(b=>{
      b.disabled||=!!s.busy;
      b.onclick=()=>refresh(s,b.dataset.action);
    });
    dialog.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>{
      dialog.close();Plan.open(b.dataset.jump);
    });
  }
  function showDialog(s,step=''){
    if(!valid(s))return;
    if(!dialog){
      dialog=document.createElement('dialog');dialog.id='check-dialog';
      dialog.setAttribute('aria-label','Plan checks');document.body.append(dialog);
      dialog.onclose=()=>{dialog.innerHTML='';};
    }
    s.step=step;s.trace=undefined;
    if(!dialog.open)dialog.showModal();
    render(s);
    $('#ck-close')?.focus();
    refresh(s);
  }
  async function refresh(s,action){
    if(!valid(s)||s.busy||(!action&&s.loading))return;
    const token=++s.seq;
    s.loading=true;
    const opts={cache:'no-store'};
    if(action){
      s.busy=action;s.message='';
      const {version,revision}=s.data;
      Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json','X-CodeMap':'checks'},
        body:JSON.stringify({ticket:s.ticket,action,version,revision})});
      if(action==='run'){delete s.data.last;s.trace=undefined;}
      mark();render(s);
    }
    try{
      const reply=await fetch(s.url,opts);
      const data=await reply.json();
      if(token!==s.seq)return;
      if(!reply.ok&&action){s.message=data.error;s.retry=true;}
      else if(action||JSON.stringify(s.data)!==JSON.stringify(data)){
        s.data=data;s.redraw=true;
      }
    }catch(e){
      if(token===s.seq){s.data={error:'Could not read project checks. Reopen this panel to retry.'};s.redraw=true;}
    }finally{
      if(token===s.seq){
        s.busy='';s.loading=false;
        if(valid(s)){
          mark();
          if(action||s.redraw){render(s);s.redraw=false;}
          if(s.retry){s.retry=false;refresh(s);}
          if(deepLink&&s.data?.rows){deepLink=false;showDialog(s);}
        }
      }
    }
  }
  function sync(d,p){
    const url='/api/map/checks?'+new URLSearchParams({project:d.project,ticket:p.ticket,checkout:p._source?.repo || d.repo});
    if(current?.url!==url||current.repo!==d.repo){
      dialog?.close();
      current={url,repo:d.repo,ticket:p.ticket,seq:0};
    }
    current.matches=!!p._source?.repo;
    if(!current.matches){current.data=null;mark();return;}
    mark();refresh(current);
  }
  setInterval(()=>{
    if(current?.matches&&!document.hidden&&valid(current))refresh(current);
  },5000);
  return {sync,mark};
})();
