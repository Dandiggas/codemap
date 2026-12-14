// Only the isolated example project may run a reviewed test file here.
const {chromium,webkit}=require(process.env.PLAYWRIGHT_PATH||'playwright');
const assert=require('node:assert/strict');
async function run(engine){
 const browser=await engine.launch();
 try{
  const p=await browser.newPage({viewport:{width:1440,height:970}});
  p.setDefaultTimeout(12000);
  const errors=[], actions=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/api/**',r=>{
   const req=r.request(), u=new URL(req.url());
   if(req.method()==='GET')return r.continue();
   if(u.pathname==='/api/map/checks' && u.searchParams.get('project')==='orders_lab' && u.searchParams.get('ticket')==='ORD-1'){
    actions.push(req.postDataJSON().action);
    return r.continue();
   }
   return r.abort();
  });
  const url=process.env.CODEMAP_URL+'/map?project=orders_lab';
  const dialog=p.locator('#check-dialog[open]');
  const action=name=>p.click('[data-action="'+name+'"]');
  await p.goto(url+'&checks=1',{waitUntil:'domcontentloaded'});
  await p.waitForSelector('#check-dialog table');
  assert.equal(actions.length,0);
  const box=await dialog.boundingBox();
  assert.ok(Math.abs(box.x+box.width/2-720)<2 && Math.abs(box.y+box.height/2-485)<2,'centered review panel');
  if(await p.locator('[data-action=revoke]').count()){await action('revoke');await p.waitForSelector('[data-action=approve]');}
  assert.equal(await p.locator('[data-action=run]').count(),0);
  assert.equal(await p.locator('.ck-waiting').count(),4);
  await p.click('[data-case="1"]');assert.match(await p.innerText('#ck-src-0 pre'),/test_pending/);
  await p.click('#ck-src-0 summary');await action('approve');
  await p.waitForSelector('[data-action=run]');
  assert.equal(actions.at(-1),'approve');
  await action('run');await p.waitForSelector('.ck-failed');
  assert.match(await p.innerText('.ck-failed'),/Pending/);
  assert.equal(await p.locator('.ck-passed').count(),3);
  const details=p.locator('.ck-trace');
  assert.match(await dialog.innerText(),/Expected false/);
  assert.match(await details.innerText(),/Received true/);
  assert.match(await details.innerText(),/test_release.py:10/);
  assert.match(await details.innerText(),/release/);
  await p.click('.ck-failed [data-trace]');await details.waitFor({state:'hidden'});
  await p.click('.ck-failed [data-trace]');await details.waitFor({state:'visible'});
  if(engine===chromium && process.env.CODEMAP_SHOTS)
    await p.screenshot({path:process.env.CODEMAP_SHOTS+'/checks.png'});
  await p.click('.ck-failed [data-jump]');await p.waitForSelector('#check-step');
  assert.equal(await p.innerText('#dtitle'),'Check payment');
  await p.click('#check-step');await p.waitForSelector('.ck-focus');
  await p.click('#ck-close');await p.click('#sx');
  await p.waitForSelector('.slab[data-step=release][data-check-state=failed]');
  await p.reload({waitUntil:'domcontentloaded'});await p.waitForSelector('[data-check-state=failed]');await p.click('#check-open');await p.waitForSelector('.ck-failed');
  assert.match(await details.innerText(),/Received true/);
  assert.equal(actions.filter(a=>a==='run').length,1);
  await action('run');await p.waitForFunction(()=>document.querySelectorAll('.ck-passed').length===3&&!document.querySelector('[data-action=run]').disabled);
  await p.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
  await p.setViewportSize({width:390,height:820});await p.click('#check-open');await p.waitForSelector('.ck-failed');
  const mobile=await dialog.boundingBox();assert.ok(mobile.x>=0&&mobile.x+mobile.width<=390);
  await action('revoke');await p.waitForSelector('[data-action=approve]');
  await p.click('#ck-close');assert.equal(await p.locator('[data-check-state]').count(),0);
  await p.goto(process.env.CODEMAP_URL+'/map?project=orders-web&view=system',{waitUntil:'domcontentloaded'});
  await p.waitForSelector('.st-graph');assert.equal(await p.locator('#check-open:visible').count(),0);
  assert.deepEqual(errors,[]);
  console.log(engine.name()+': review, test code, approval, 3 pass and 1 deliberate failure, step link, reload, rerun, phone, withdrawal and project isolation passed');
 }finally{await browser.close();}
}
(async()=>{for(const engine of [chromium,webkit])await run(engine)})().catch(e=>{console.error(e);process.exitCode=1;});
