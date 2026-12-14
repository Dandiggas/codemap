const {chromium,webkit}=require(process.env.PLAYWRIGHT_PATH||'playwright');
const assert=require('node:assert/strict');
const url=process.env.CODEMAP_URL+'/map?project=';
const build={name:'Check',branch:'example',sha:'4dd2b070',date:'2026-12-13T10:00:00Z',state:'failure'};
const mock={
  pulls:{pulls:[1,2].map(number=>({number,name:'Example '+number,branch:'demo',state:'open',head:'head',base:'base'}))},
  pr:{files:['app.py'],added:['Orders'],removed:[],plans:[]},
  runs:{runs:[{...build,id:1},{...build,id:2,name:'Publish'}]},
  jobs:{jobs:[{name:'Verify',state:'failure',steps:[{name:'Check order',state:'failure'}]}]},
  deployments:{deployments:[{...build,name:'Staging',state:'success'}]}
};
async function test(engine){
 const browser=await engine.launch();
 try{
  const p=await browser.newPage({viewport:{width:1440,height:960}});
  p.setDefaultTimeout(20000);
  const errors=[];
  await p.addInitScript(()=>{
    const original=window.setInterval;
    window.setInterval=(fn,t,...args)=>original(fn,t===30000?700:t,...args);
  });
  let revision=0;
  p.on('pageerror',e=>errors.push(e.message));
  await p.route('**/api/**',route=>{
    if(route.request().method()!=='GET')return route.abort();
    const u=new URL(route.request().url());
    const key=u.searchParams.get('kind');
    if(key==='pulls')return route.fulfill({json:{pulls:mock.pulls.pulls.map(x=>({...x,head:'revision'+revision}))}});
    if(key==='pr')return route.fulfill({json:{...mock.pr,files:[revision?'updated.py':'app.py']}});
    if(u.pathname==='/api/map/live'&&Object.hasOwn(mock,key))return route.fulfill({json:mock[key]});
    return route.continue();
  });
  const shot=async name=>{
    if(engine===chromium && process.env.CODEMAP_SHOTS)
      await p.screenshot({path:process.env.CODEMAP_SHOTS+'/'+name+'.png'});
  };
  const click=k=>p.click('[data-live="'+k+'"]');
  const go=key=>p.goto(url+key,{waitUntil:'domcontentloaded'});
  await go('orders_lab&view=journeys');
  await p.selectOption('#lv-request','app.handler');
  assert.equal(await p.locator('[data-live=step]').count(),4);
  await shot('calls');
  await click('order42');
  await p.waitForSelector('.lv-detail:has-text("paid")');
  const good=await p.inputValue('#lv-request');
  await click('order43');
  await p.waitForSelector('[data-live=first]');
  for(let i=0;i<4;i++)await p.click('[data-index="'+i+'"]');
  await p.click('[data-index="0"]');await click('first');
  assert.equal(await p.innerText('.lv-detail h2'),'read_row');
  assert.match(await p.innerText('.lv-detail'),/status.*received null/);
  await click('code');await p.waitForSelector('.lv-source:has-text("def read_row")');
  await shot('comparison');
  await click('code');assert.equal(await p.locator('.lv-source').count(),0);
  for(const w of [1440,1024,768,390,320]){
    await p.setViewportSize({width:w,height:840});
    assert.ok(await p.evaluate(()=>document.querySelector('#overview').scrollWidth<=document.querySelector('#overview').clientWidth+1),'width '+w);
  }
  await p.selectOption('#lv-request',good);
  assert.match(await p.innerText('.lv-detail'),/paid/);
  await p.setViewportSize({width:1440,height:960});
  await go('history-demo&view=history');
  await p.waitForSelector('.lv-panel');
  await p.selectOption('#lv-head','HEAD');await p.selectOption('#lv-base','HEAD^');
  await p.waitForSelector('.lv-panel');
  await click('refresh');await p.waitForSelector('.lv-panel');
  await click('pulls');await p.selectOption('#lv-pr','2');
  await p.waitForSelector('.lv-row:has-text("app.py")');
  revision++;
  await p.waitForSelector('.lv-row:has-text("updated.py")',{timeout:5000});
  await click('branches');await p.waitForSelector('#lv-base');
  await p.click('[data-view=ci]');await click('runs');await p.selectOption('#lv-run','2');
  await p.waitForSelector('.lv-row:has-text("Check order")');
  await click('deployments');await p.waitForSelector('.lv-row:has-text("Staging")');
  await click('runs');await click('local');await p.waitForSelector('[data-live=runs]');
  await go('orders-web&view=journeys');await p.waitForSelector('#st-journey');
  assert.equal(await p.locator('#lv-request').count(),0);
  assert.deepEqual(errors,[]);
  console.log(engine.name()+': discovered path, 2 recorded orders, all calls, first difference, 5 widths, Git, simulated pull requests, runs, deployments and isolation passed');
 }finally{await browser.close();}
}
(async()=>{for(const e of [chromium,webkit])await test(e)})().catch(e=>{console.error(e);process.exitCode=1;});
