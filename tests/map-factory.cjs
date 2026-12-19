const {chromium, webkit}=require(process.env.PLAYWRIGHT_PATH || 'playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const out=process.env.CODEMAP_SHOTS;
const sample=process.env.FACTORY_SAMPLE;
const live=process.env.LIVE_FACTORY==='1';

async function verify(engine,execute){
  const browser=await engine.launch();
  const viewport={width:1440,height:990};
  const context=await browser.newContext({viewport,recordVideo:execute?{dir:out,size:viewport}:undefined});
  const p=await context.newPage();
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(15000);
  const job=name=>p.click('#factory [data-job="'+name+'"]');
  const state=async name=>{
    await p.waitForFunction(name=>[name,'Blocked','Interrupted'].includes(document.querySelector('.fc-state')?.dataset.state),name,{timeout:420000});
    assert.equal(await p.getAttribute('.fc-state','data-state'),name,await p.innerText('#factory'));
  };
  const shot=name=>p.screenshot({path:path.join(out,name+'.png')});
  try{
    await p.goto(process.env.CODEMAP_URL+'/map?project=factory-demo&plan=ORD-1',{waitUntil:'domcontentloaded'});
    await p.click('#play');
    await p.waitForSelector('#play[data-mode=back]');
    assert.equal(await p.locator('.pf:visible').count(),0);
    assert.match(await p.innerText('#notice'),/Simulation/);
    await shot('simulation');
    await p.click('#play');
    await p.click('#factory-open');
    await p.waitForSelector('#factory [data-job=prepare], #factory [data-job=new]');
    if(await p.locator('#factory [data-job=new]').count())await job('new');
    await job('prepare');
    await state('Awaiting approval');
    await p.getByText('Test code',{exact:true}).click();
    assert.match(await p.innerText('#factory'),/test_pending/);
    await p.getByText('Test code',{exact:true}).click();
    await p.getByText('Source before the change',{exact:true}).click();
    await p.getByText('Source before the change',{exact:true}).click();
    await p.locator('#factory').evaluate(el=>el.scrollTop=0);
    const rect=await p.locator('#factory').boundingBox();
    assert.ok(Math.abs(rect.x+rect.width/2-720)<2);
    await shot('proposal');
    await p.setViewportSize({width:390,height:844});
    await shot('factory-phone');
    assert.ok(await p.locator('#factory').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await p.setViewportSize(viewport);
    await job('close');
    await p.click('#factory-open');
    await state('Awaiting approval');
    if(execute){
      assert.equal(path.basename(sample),'factory-demo');
      const source=path.join(sample,'fulfilment.py');
      const before=fs.readFileSync(source,'utf8');
      await job('approve');
      await state('Ready for review');
      await shot('review');
      assert.equal(await p.locator('#factory tbody tr td:last-child',{hasText:'passed'}).count(),4);
      await job('draft');
      await state('Draft prepared');
      await shot('draft');
      for(const [action,summary] of [['save-draft',''],['save-patch','Proposed changes'],['evidence','Run history and evidence'],['record','']]){
        if(summary)await p.getByText(summary,{exact:true}).click();
        const [f]=await Promise.all([p.waitForEvent('download'),job(action)]);
        await f.saveAs(path.join(out,f.suggestedFilename()));
      }
      assert.equal(fs.readFileSync(source,'utf8'),before);
      fs.appendFileSync(source,'\n# source changed\n');
      await job('close');
      await p.click('#factory-open');
      await p.getByText('Files changed',{exact:true}).waitFor();
      assert.equal(await p.locator('[data-job=save-draft]').count(),0);
      fs.writeFileSync(source,before);
    }
    await job('new');
    await p.waitForSelector('#factory form');
    if(execute){
      await p.fill('#factory input[name=ticket]','ORD-2');
      await p.fill('#factory textarea','Only paid orders ship. Block pending and missing payments.');
      await p.fill('#factory input[name=files]','fulfilment.py');
      await p.click('#factory button[type=submit]');
      await job('cancel');
      await state('Cancelled');
      await shot('cancelled');
    }
    await job('close');
    assert.deepEqual(errors,[]);
    console.log(engine.name()+': simulation, checkout, approval preview, phone, reopen, new run'+(execute?', real build, checks, independent review, downloads and stale result':'')+' passed');
  }catch(e){await shot('factory-error');throw e}
  finally{await context.close();await browser.close()}
}
(async()=>{await verify(webkit,false);await verify(chromium,live)})().catch(e=>{console.error(e);process.exitCode=1});
