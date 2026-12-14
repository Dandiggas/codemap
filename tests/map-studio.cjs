const {chromium,webkit}=require(process.env.PLAYWRIGHT_PATH||'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
async function run(engine){
 const browser=await engine.launch();
 try{
  const p=await browser.newPage({viewport:{width:1440,height:960}});
  p.setDefaultTimeout(10000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/api/**',r=>r.request().method()==='GET'?r.continue():r.abort());
  const shot=async name=>{
   if(engine!==chromium||!process.env.MAP_STUDIO_OUT)return;
   fs.mkdirSync(process.env.MAP_STUDIO_OUT,{recursive:true});
   await p.waitForTimeout(350);await p.screenshot({path:process.env.MAP_STUDIO_OUT+'/'+name+'.png'});
  };
  const tab=name=>p.click('[data-view="'+name+'"]');
  const url=process.env.CODEMAP_URL+'/map?project=orders-web&view=system';
  await p.goto(url,{waitUntil:'domcontentloaded'});
  await p.waitForSelector('.st-graph');
  assert.equal(await p.locator('.st-node').count(),6);
  assert.equal(await p.locator('[data-family="Lambda"]').count(),1);
  assert.equal(await p.locator('.st-link').count(),11);
  await shot('system');
  for(const group of ['Lambda','S3','SQS']){
   await p.click('[data-family="'+group+'"]');
   assert.equal(await p.locator('.st-item').count(),group==='Lambda'?3:2);
   if(group==='Lambda')await shot('expanded');
   await p.click('[data-close="'+group+'"]');
  }
  await p.click('[data-family="CloudFront"]');
  await p.click('[data-st="clear"]');
  await p.click('[data-st="journeys"]');
  assert.equal(await p.locator('.st-marker').count(),7);
  for(let i=0;i<7;i++){
   await p.click('.st-marker[data-hop="'+i+'"]');
   await p.click('.st-steps [data-hop="'+i+'"]');
   assert.equal(await p.locator('.st-node.hot').count(),2);
   assert.equal(await p.locator('.st-graph svg>path.st-active').count(),1);
   assert.ok(await p.locator('.st-ref').count());
  }
  await p.click('.st-buttons button:first-child');
  assert.match(await p.innerText('.st-detail h2'),/Deliver/);
  await p.click('.st-buttons button:last-child');
  await p.selectOption('#st-journey','Retrieve an order');
  await p.click('.st-error');
  assert.match(await p.innerText('.st-detail'),/paid[\s\S]*null/);
  assert.match(await p.innerText('.st-bad'),/status.*paid.*null/);
  assert.match(p.url(),/hop=3/);
  await p.reload({waitUntil:'domcontentloaded'});
  await p.waitForSelector('.st-bad');
  await shot('journey');
  await p.evaluate(()=>{
    const d=structuredClone(snap);
    const e=d.infra.connections.find(e=>e.src.endsWith('.read_order'));
    d.infra.connections.push({...e,evidence:'other.tf:700',effect:'Deny',actions:['dynamodb:DeleteItem']});
    ProjectViews.render(d,'journeys');
  });
  assert.doesNotMatch(await p.innerText('.st-detail'),/other.tf/);
  await p.evaluate(()=>ProjectViews.render(snap,'journeys'));
  await p.click('.st-ref');
  assert.match(await p.innerText('.ic-info'),/read_order.*orders/);
  await tab('ci');
  assert.equal(await p.locator('.st-node').count(),5);
  await p.click('.st-failures button');
  await shot('ci');
  await p.click('.st-job [data-job=build]');
  assert.match(await p.innerText('.st-job'),/Test orders/);
  for(const id of ['test','lint','build','staging','production'])await p.click('.st-node[data-job="'+id+'"]');
  assert.match(await p.innerText('.st-job'),/Skipped/i);
  await p.selectOption('#st-workflow','.github/workflows/checks.yml');
  assert.match(await p.innerText('.ov-meta'),/No saved run/i);
  await p.reload({waitUntil:'domcontentloaded'});
  await p.waitForSelector('[data-job=validate]');
  await p.selectOption('#st-workflow','.github/workflows/release.yml');
  for(const width of [1024,768,550,390,320]){
   await p.setViewportSize({width,height:844});
   for(const view of ['ci','journeys','system']){
    await tab(view);
    for(const z of ['in','out','fit'])await p.click('[data-st="'+z+'"]');
    assert.ok(await p.evaluate(()=>document.querySelector('#overview').scrollWidth<=document.querySelector('#overview').clientWidth+1));
    assert.ok(await p.evaluate(()=>[...document.querySelectorAll('#m-view button')].every(b=>b.getBoundingClientRect().right<=innerWidth+1)));
    assert.ok(await p.evaluate(()=>document.querySelector('.st-scroll').scrollWidth<=document.querySelector('.st-scroll').clientWidth+1));
    if(width===390 && view==='journeys')await shot('phone');
   }
  }
  await p.setViewportSize({width:1440,height:960});
  await p.selectOption('#m-project','orders-demo');await p.waitForSelector('#st-source');
  await p.selectOption('#st-source','envs/dev');
  await p.click('[data-st="journeys"]');
  assert.equal(await p.locator('#st-journey option').count(),1);
  await tab('infra');assert.equal(await p.inputValue('#ic-group'),'envs/dev');
  await tab('ci');await p.waitForSelector('.ov-blank');
  assert.doesNotMatch(await p.innerText('#overview'),/Release orders/);
  assert.deepEqual(errors,[]);
  console.log(engine.name()+': six service groups, eleven connections, seven creation steps, lookup mismatch, two workflows, five widths and project isolation passed');
 }finally{await browser.close();}
}
(async()=>{await run(chromium);await run(webkit);})().catch(e=>{console.error(e);process.exitCode=1;});
