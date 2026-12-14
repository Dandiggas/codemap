/* Studio uses the primary checkout. Keep selection by ID across live snapshots. */
const Infra = (() => {
  const types = [
    [/cloudfront/i,'CloudFront','edge','#724aa1','M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0M2 12h20M12 2c-6 4-6 16 0 20 6-4 6-16 0-20M4 6q8 4 16 0M4 18q8-4 16 0'],
    [/api.?gateway|serverless::api/i,'API Gateway','gateway','#8a4086','M7 3H2v18h5M17 3h5v18h-5M8 9l-3 3 3 3m8-6 3 3-3 3m-3-8-2 10'],
    [/s3.*bucket|^cdk s3$/i,'S3 bucket','bucket','#27764c','M4 6c0-4 16-4 16 0s-16 4-16 0Zm0 0 2.5 13c1 2.5 10 2.5 11 0L20 6M8 12c1 4 7 4 8 0'],
    [/lambda|serverless.*function/i,'Lambda function','lambda','#ba5605','M4 20 10 8m-4-5h5l7 17h3M11 7l-6 13H3'],
    [/dynamodb/i,'DynamoDB table','table','#265bb0','M3 6c0-5 18-5 18 0s-18 5-18 0Zm0 0v12c0 5 18 5 18 0V6M3 12c0 5 18 5 18 0M9 10v10m6-10v10'],
    [/iam.*role|serviceaccount/i,'Access role','role','#8d4887','M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6'],
    [/sqs|queue/i,'Queue','queue','#a73c64','M2 4h20M2 20h20M2 9h4v6H2zM10 9h4v6h-4zM18 9h4v6h-4z'],
    [/database|postgres|rds|db_instance/i,'Database','data','#3b63ac','M4 6c0-5 16-5 16 0s-16 5-16 0ZM4 6v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0'],
    [/compose|ecs|deployment|container/i,'Container','container','#246779','m3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M8 5l9 5'],
    [/gateway|network|vpc|subnet/i,'Network','network','#644aa7','M9 2h6v6H9zM2 16h6v6H2zm14 0h6v6h-6zM12 8v4m-7 4v-4h14v4'],
    [/.*/,'','service','#55535a','M3 4h18v6H3zM3 14h18v6H3zM6 7h2m-2 10h2']
  ];
  const verbs = new Map(Object.entries({
    's3:GetObject':'Read objects','s3:PutObject':'Write objects','s3:ListBucket':'List objects',
    's3:DeleteObject':'Delete objects','dynamodb:GetItem':'Read items','dynamodb:PutItem':'Write items',
    'dynamodb:DeleteItem':'Delete items','sqs:SendMessage':'Send messages','sqs:ReceiveMessage':'Read messages',
    'managed':'Managed policy'
  }));
  const reasons = new Map(Object.entries({
    'via role':'The service uses a role that names this resource in a policy.',
    'references':'The source refers to the target in its configuration.',
    'depends on':'The source lists the target as a startup dependency.',
    'links':'The source links to the target service.',
    'shared volume':'These services share a storage volume.',
    'network dns':'The configuration uses the other service’s network name.',
    'event source':'Events from the source can trigger the target.',
    'runs as':'The workload uses this service account.',
    'selects':'The service selects this workload by its labels.'
  }));
  let project, group='', selected='', edgeKey='', review;
  const rule = e => [e.src,e.dst,e.mechanism,e.role,e.actions,e.effect];
  const key = e => JSON.stringify([...rule(e),e.evidence]);
  const describe = r => types.find(([test])=>test.test(r.rtype));
  function symbol(r){
    const [,label,id,color,path]=describe(r);
    return '<span class="ic-icon" style="--ic:'+color+'"><svg aria-hidden="true" data-service="'+id+'" viewBox="0 0 24 24"><path d="'+path+'"/></svg></span>';
  }
  function tile(r){
    return symbol(r)+'<span><small>'+esc(describe(r)[1]||r.rtype)+'</small><b>'+esc(r.name)+'</b></span>';
  }
  function action(g){
    const text=g.actions.map(a=>verbs.get(a)||a).join(' · ');
    return (g.effect==='Deny'?'Deny · ':g.effect==='Allow'?'Allow · ':'')+text;
  }
  function render(d, hasReview, step, host){
    if(project!==d.repo){
      project=d.repo; group=selected=edgeKey=''; review=undefined;
    }
    Studio.reset(d);
    const model=d.infra, items=model?.resources||[];
    const warning=model?.partial?'<p class="ic-warn">Some files could not be scanned. This list may be incomplete.</p>':'';
    const none={tools:'',body:'',note:warning};
    if(!items.length) return none;
    if(!host) return {...none,tools:'<button id="ic-show">'+plural(items.length,'resource','resources')+' in Infra ↗</button>'};
    if(hasReview && (review??!!step)) return {...none,tools:'<button id="ic-show">Project files</button>'};
    const groups=[...new Set(items.map(r=>r.group))].sort();
    if(!groups.includes(group)) group='';
    const rows=items.filter(r=>!group||r.group===group);
    const nodes=new Map(rows.map(r=>[r.id,r]));
    const edges=model.connections.filter(e=>nodes.has(e.src)&&nodes.has(e.dst));
    const degree=new Map();
    for(const e of edges) for(const id of [e.src,e.dst]) degree.set(id,(degree.get(id)||0)+1);
    const focus=nodes.get(selected)||rows.reduce((a,b)=>(degree.get(a.id)||0)>=(degree.get(b.id)||0)?a:b);
    selected=focus.id;
    const links=edges.filter(e=>e.src===selected||e.dst===selected);
    const last=edgeKey?JSON.parse(edgeKey):[];
    const lastRule=JSON.stringify(last.slice(0,-1));
    const chosen=links.find(e=>key(e)===edgeKey)||
      links.find(e=>JSON.stringify(rule(e))===lastRule)||
      links.find(e=>e.src===last[0]&&e.dst===last[1]&&e.mechanism===last[2]&&e.role===last[3])||links[0];
    edgeKey=chosen?key(chosen):'';
    const tools='<label><small>Environment / source</small><select id="ic-group" aria-label="Environment or source"><option value="">All sources</option>'+
      groups.map(g=>'<option '+(g===group?'selected':'')+' value="'+esc(g)+'">'+esc(g)+'</option>').join('')+'</select></label>'+
      (hasReview?'<button id="ic-review">Plan &amp; review</button>':'');
    const button=(r,cls)=>'<button class="ic-tile '+cls+'" data-resource="'+esc(r.id)+'" aria-pressed="'+(r===focus)+'">'+tile(r)+
      (!group&&groups.length>1?'<code>'+esc(r.group)+'</code>':'')+'</button>';
    const routes=links.map(e=>{
      const outgoing=e.src===selected, peer=nodes.get(outgoing?e.dst:e.src);
      const label=e.actions.length?action(e).replace(/^Allow · /,''):e.mechanism;
      return '<div class="ic-route"><button class="ic-wire" data-connection="'+esc(key(e))+'" aria-pressed="'+(e===chosen)+'">'+
        '<span>'+esc(label)+'</span><i class="'+(outgoing?'right':'left')+'"></i></button>'+button(peer,'ic-peer')+'</div>';
    }).join('');
    const inventory=rows.map(r=>button(r,'')).join('');
    const path=r=>esc(r.source_file)+':'+esc(String(r.line));
    const permissions=(focus.roles||[]).map(role=>'<div class="ic-role"><b>'+esc(role.name)+'</b>'+
      (role.grants.map(g=>'<p>'+esc(action(g)||'Policy')+' → '+esc(nodes.get(g.target)?.name||g.kind||'Target unresolved')+'</p>').join('')||
       '<p>No local rules found.</p>')+'</div>').join('');
    const detail=chosen?'<small>Selected connection</small><h2>'+esc(nodes.get(chosen.src).name)+' → '+esc(nodes.get(chosen.dst).name)+'</h2>'+
      '<p>'+esc(reasons.get(chosen.mechanism)||chosen.mechanism)+'</p>'+
      (chosen.role?'<div>Role <code>'+esc(chosen.role)+'</code></div>':'')+
      (chosen.actions.length?'<div class="ic-policy"><b>'+esc(action(chosen))+'</b><code>'+esc(chosen.actions.join(', '))+'</code></div>':'')+
      '<code>'+esc(chosen.evidence||'Source line unavailable')+'</code>':
      '<small>Selected resource</small><h2>'+esc(focus.name)+'</h2><p>No connections found in these files.</p>';
    const body='<div class="ic-layout"><div class="ic-canvas"><div class="ic-diagram"><div class="ic-focus">'+
      tile(focus)+'<code>'+path(focus)+'</code></div><div class="ic-routes">'+(routes||'<p>Select another resource below to see its connections.</p>')+
      '</div></div></div><section class="ic-info" aria-live="polite">'+detail+
      (permissions?'<small>Roles on '+esc(focus.name)+'</small>'+permissions:'')+'</section></div>'+
      '<div class="ic-caption"><small>Resources · '+rows.length+'</small><p>Local files only. Conditions and deployed access are unchecked.</p></div>'+
      '<div class="ic-list">'+inventory+'</div>';
    return {tools,body,note:warning,meta:'Project files · '+plural(rows.length,'resource','resources')+' · '+plural(edges.length,'connection','connections')};
  }
  function select(el){
    if(el.dataset.source!=null){
      group=el.dataset.source; selected=el.dataset.resource; edgeKey=el.dataset.connection||''; review=false;
    }else if(el.id==='ic-group') group=el.value;
    else if(el.id==='ic-review'||el.id==='ic-show') review=el.id==='ic-review';
    else if(el.dataset.resource) selected=el.dataset.resource;
    else if(el.dataset.connection) edgeKey=el.dataset.connection;
    else return false;
    return true;
  }
  return {render,select,describe,tile,symbol,key,action,
    get source(){return group;},set source(value){group=value;}};

})();
