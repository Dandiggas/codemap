const {chromium,webkit}=require(process.env.PLAYWRIGHT_PATH||'playwright');
const assert=require('node:assert/strict');
async function run(engine){
 const browser=await engine.launch();
 try {
  const p=await browser.newPage({viewport:{width:1440,height:960}});
  p.setDefaultTimeout(12000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(process.env.CODEMAP_URL+'/map?project=history-demo&view=brief',{waitUntil:'domcontentloaded'});
  const ready=()=>p.waitForSelector('.bf-grid');
  await ready();
  const text=()=>p.innerText('.bf-grid');
  assert.match(await text(),/Example 2/);
  assert.match(await text(),/Keep the order number/);
  assert.equal(await p.locator('.bf-grid img').count(),0);
  for(const s of await p.locator('.bf-page summary').all()){await s.click();await s.click();}
  await p.click('.bf-agent summary');
  assert.match(await p.innerText('.bf-agent'),/Keep the order number/);
  await p.click('#bf-refresh');await ready();
  if(engine===chromium)await p.screenshot({path:process.env.CODEMAP_SHOTS+'/brief.png'});
  for(const name of ['history','system']){
   await p.click('[data-go="'+name+'"]');
   await p.waitForSelector('[data-view="'+name+'"][aria-pressed=true]');
   await p.click('[data-view="brief"]');await ready();
  }
  await p.selectOption('#m-project','orders-web');
  await p.waitForSelector('[data-project="orders-web"] .bf-grid');
  assert.doesNotMatch(await text(),/Keep the order number/);
  const select=p.locator('.bf-impact select');
  for(const value of await select.locator('option').allTextContents())await select.selectOption({label:value});
  await p.selectOption('#m-project','history-demo');await ready();
  await p.reload({waitUntil:'domcontentloaded'});await ready();
  for(const width of [1280,950,760,590,390,360]){
   await p.setViewportSize({width,height:800});
   assert.ok(await p.evaluate(()=>['#overview','.bf-grid'].every(s=>{const e=document.querySelector(s);return e.scrollWidth<=e.clientWidth+1}) &&
     [...document.querySelectorAll('#m-view button')].every(b=>b.getBoundingClientRect().right<=innerWidth+1)),String(width));
   if(width===390 && engine===chromium)await p.screenshot({path:process.env.CODEMAP_SHOTS+'/brief-phone.png'});
  }
  assert.deepEqual(errors,[]);
  console.log(engine.name()+' brief passed');
 }finally{await browser.close();}
}
(async()=>{for(const e of [chromium,webkit])await run(e)})().catch(e=>{console.error(e);process.exitCode=1});
