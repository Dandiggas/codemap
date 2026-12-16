/* A brief belongs to one mounted project. A late response can only update its own node. */
const ProjectBrief = (() => {
  const empty = text => '<p class="bf-empty">'+esc(text)+'</p>';
  const label = text => '<small>'+esc(text)+'</small>';

  function history(data) {
    const rows = data.commits.map(c =>
      '<li>'+label(c.date+'  /  '+c.id)+'<strong>'+esc(c.title)+'</strong></li>').join('');
    const files = data.commits[0]?.files || [];
    const total = data.commits[0]?.file_count || 0;
    const caption = (total>files.length?'First '+files.length+' of ':'')+total+(total===1?' file':' files')+' in the latest change';
    return '<section><h2>Recent changes</h2>'+(rows?'<ol>'+rows+'</ol>':empty('No commits available.'))+
      (files.length?'<details><summary>'+esc(caption)+'</summary><pre>'+esc(files.join('\n'))+'</pre></details>':'')+'</section>';
  }

  function decisions(data, d) {
    const notes = data.notes.map(n => '<details><summary>'+label(n.store+'  /  '+n.date)+
      '<strong>'+esc(n.title)+'</strong></summary><p>'+esc(n.excerpt || n.description)+'</p>'+
      '<code>'+esc(n.file)+'</code></details>');
    const records = (d.records || []).filter(r => !r._draft && r.story?.so_that)
      .sort((a,b)=>String(b.date).localeCompare(String(a.date))).slice(0,4)
      .map(r=>'<details><summary>'+label(r.ticket+'  /  '+r.date)+'<strong>'+esc(r.title)+
        '</strong></summary><p>'+esc(r.story.i_can_now)+' · '+esc(r.story.so_that)+'</p></details>');
    return '<section><h2>Decisions &amp; notes</h2>'+([...notes,...records].join('') ||
      empty('No notes or change records linked to this folder.'))+'</section>';
  }

  function sessions(data) {
    const count=data.session_count;
    const rows=data.sessions.map(s=>'<li>'+label([s.harness,s.date,s.status].filter(Boolean).join('  /  '))+
      '<strong>'+esc(s.title)+'</strong></li>').join('');
    return '<section><h2>Agent sessions</h2>'+(count===null ? empty('No session list available.') :
      label('Agent Estate'+(data.window?'  /  '+data.window+' days':'')+'  /  '+count+' matched')+
      (rows?'<ul>'+rows+'</ul>':empty('No listed session used this project folder.')))+ '</section>';
  }

  function impact(node, d, files) {
    const modules = [...new Set((d.modules || []).map(m=>m.label))].sort();
    if(!modules.length) {node.innerHTML+=empty('No mapped modules.');return;}
    const chosen = modules.find(m=>files.some(path=>path.startsWith(m+'/'))) || modules[0];
    node.insertAdjacentHTML('beforeend','<label>Explore a module<select aria-label="Explore a module">'+
      modules.map(m=>'<option>'+esc(m)+'</option>').join('')+'</select></label><div aria-live="polite"></div>');
    const select = node.querySelector('select');
    select.value=chosen;
    select.onchange=()=>{
      const name=select.value;
      const links = (d.edges || []).filter(e=>e.from===name || e.to===name);
      node.querySelector('div').innerHTML=links.map(e=>'<div class="bf-hop"><b>'+esc(e.from)+
        '</b><span>'+esc(e.label)+' →</span><b>'+esc(e.to)+'</b></div>').join('') ||
        empty('No direct links in the current map.');
    };
    select.onchange();
  }

  async function load(root, d) {
    root.innerHTML='<p class="bf-empty" role="status">Reading project sources…</p>';
    try {
      const res=await fetch('/api/map/brief?project='+encodeURIComponent(d.project),{headers:{'X-CodeMap':'brief'},cache:'no-store'});
      const data=await res.json();
      if(!root.isConnected)return;
      if(!res.ok)throw new Error(data.error);
      root.innerHTML=data.warnings.map(w=>'<p class="bf-alert" role="status">'+esc(w)+'</p>').join('')+
        '<div class="bf-grid"><div>'+history(data)+'<section class="bf-impact"><h2>What could be affected?</h2>'+
        '<p>Direct connections in the current map</p></section></div><div>'+decisions(data,d)+sessions(data)+'</div></div>'+
        '<details class="bf-agent"><summary>Agent brief</summary><pre>'+esc(data.brief)+'</pre></details>';
      const panel=root.querySelector('.bf-impact');
      try { impact(panel,d,data.commits[0]?.files || []); }
      catch { panel.innerHTML=empty('Could not read module links.'); }
      root.querySelector('details:not(.bf-agent) strong')?.closest('details').setAttribute('open','');
    } catch(error) {
      root.innerHTML=empty(error.message || 'Could not load this project. Refresh to try again.');
    }
  }

  function render(d) {
    const host=$('#overview');
    if(host.querySelector('.bf-page')?.dataset.project===d.project)return;
    host.scrollTop=0;
    host.innerHTML='<div class="bf-page"><div class="ov-head"><div>'+label(d.project+'  /  Brief')+
      '<h1>Project brief</h1><p>Recent work, saved decisions and the code they touch.</p></div>'+
      '<div class="ov-tools"><button data-go="system">System ↗</button><button data-go="history">History ↗</button>'+
      '<button id="bf-refresh">Refresh</button></div></div><div class="ov-inner"></div></div>';
    const page=host.firstElementChild;
    page.dataset.project=d.project;
    page.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>Plan.choose(b.dataset.go));
    page.querySelector('#bf-refresh').onclick=()=>{
      if(snap?.project!==d.project)return;
      page.remove();
      render(snap);
      $('#bf-refresh').focus();
    };
    load(page.querySelector('.ov-inner'),d);
  }
  return {render};
})();
