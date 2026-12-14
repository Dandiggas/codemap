const {chromium,webkit}=require(process.env.PLAYWRIGHT_PATH || 'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function run(engine){
  const browser=await engine.launch();
  try{
    const p=await browser.newPage({viewport:{width:1440,height:960}});
    p.setDefaultTimeout(12000);
    const errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    await p.route('**/api/**',r=>r.request().method()==='GET'?r.continue():r.abort());
    const out=process.env.MAP_INFRA_OUT;
    async function shot(name){
      if(!out || engine!==chromium) return;
      fs.mkdirSync(out,{recursive:true});
      await p.waitForTimeout(320);
      await p.screenshot({path:out+'/'+name+'.png'});
    }
    await p.goto(process.env.CODEMAP_URL+'/map?project=orders-demo&view=infra',{waitUntil:'domcontentloaded'});
    await p.waitForSelector('.ic-list');
    assert.equal(await p.locator('.ic-list button').count(),9);
    for(const service of ['lambda','bucket','table','queue','role']){
      assert.ok(await p.locator('.ic-list [data-service="'+service+'"]').count());
    }
    await p.selectOption('#ic-group','envs/prod');
    const wire=p.locator('.ic-wire');
    await wire.filter({hasText:'Read objects'}).click();
    assert.match(await p.innerText('.ic-info'),/s3:GetObject[\s\S]*envs\/prod\/main.tf:50/);
    await shot('infra');
    // A pull can move a policy to another line without changing the connection.
    await p.evaluate(()=>{
      const changed=structuredClone(snap);
      changed.infra.connections.find(c=>c.dst.endsWith('.uploads')).evidence='envs/prod/main.tf:51';
      ProjectViews.render(changed,'infra');
    });
    assert.match(await p.innerText('.ic-info'),/s3:GetObject[\s\S]*main.tf:51/);
    // Two policies on the same bucket can describe opposite effects.
    await p.evaluate(()=>{
      const updated=structuredClone(snap);
      const rule=updated.infra.connections.find(c=>c.dst.endsWith('.uploads'));
      updated.infra.connections.push({...rule,effect:'Deny',actions:['s3:PutObject'],evidence:'main.tf:64'});
      updated.records.push({project:updated.project,ticket:'EX-1',date:'2026-12-13',
        project_map:{resources:[{title:'Reviewed storage',modules:[],kind:'Disk',source:'local'}]}});
      window.liveSnapshot=snap;
      snap=updated;
      ProjectViews.render(snap,'infra');
    });
    await wire.filter({hasText:'Deny'}).click();
    await p.evaluate(()=>{
      snap.infra.connections.at(-1).evidence='main.tf:65';
      ProjectViews.render(snap,'infra');
    });
    assert.match(await p.innerText('.ic-policy'),/Deny.*Write objects/);
    await p.click('#ic-review');
    assert.match(await p.innerText('.ov-inventory'),/Reviewed storage/);
    await p.click('#ic-show');
    assert.match(await p.innerText('.ic-policy'),/Deny.*Write objects/);
    await p.evaluate(()=>{
      snap=window.liveSnapshot;
      delete window.liveSnapshot;
      ProjectViews.render(snap,'infra');
    });
    await wire.filter({hasText:'Read items'}).click();
    assert.match(await p.innerText('.ic-policy'),/dynamodb:PutItem/);
    await p.locator('.ic-peer').filter({hasText:'uploads'}).click();
    assert.equal(await p.innerText('.ic-focus b'),'uploads');
    assert.equal(await p.locator('.ic-wire .left').count(),1);
    await p.click('.ic-peer');
    for(const name of await p.locator('.ic-list b').allTextContents()){
      await p.locator('.ic-list button').filter({hasText:name}).first().click();
      assert.equal(await p.innerText('.ic-focus b'),name);
    }
    assert.match(await p.innerText('.ic-info'),/Managed policy/);
    await p.selectOption('#ic-group','envs/dev');
    assert.equal(await p.locator('.ic-list button').count(),3);
    assert.doesNotMatch(await p.innerText('#overview .ic-layout'),/uploads|envs\/prod/);
    await p.click('#ov-other');
    assert.equal(await p.locator('.st-link').count(),1);
    assert.equal(await p.inputValue('#st-source'),'envs/dev');
    await shot('system');
    await p.click('#ic-show');
    assert.equal(await p.inputValue('#ic-group'),'envs/dev');
    await p.click('#ov-other');
    await p.selectOption('#st-source','');
    assert.equal(await p.locator('.st-link').count(),3);
    await p.locator('.st-link').filter({hasText:'Read objects'}).click();
    assert.match(await p.innerText('.ic-info'),/s3:GetObject/);
    assert.equal(await p.inputValue('#ic-group'),'envs/prod');
    await p.click('#ov-other');
    await p.click('[data-family="SQS"]');
    await p.locator('.st-item').filter({hasText:'dead_letters'}).click();
    assert.equal(await p.innerText('.ic-focus b'),'dead_letters');
    await p.selectOption('#ic-group','');
    await p.locator('.ic-list button').filter({hasText:'process_order'}).click();
    for(const w of [1024,768,390,320]){
      await p.setViewportSize({width:w,height:844});
      await wire.filter({hasText:'Read objects'}).click();
      assert.ok(await p.locator('#overview').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      if(w===390) await shot('phone');
    }
    await p.setViewportSize({width:1440,height:960});
    await p.selectOption('#m-project','history-demo');
    await p.waitForFunction(()=>snap?.project==='history-demo');
    assert.equal(await p.locator('.ic-layout').count(),0);
    assert.deepEqual(errors,[]);
    console.log(engine.name()+': two sources, nine resources, both directions, policy lines, five widths and project switching passed');
  }finally{await browser.close();}
}
(async()=>{await run(chromium);await run(webkit);})().catch(e=>{console.error(e);process.exitCode=1});
