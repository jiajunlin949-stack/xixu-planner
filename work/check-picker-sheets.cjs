const assert=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium,launchOptions}=require('./browser-test-runtime.cjs');

(async()=>{
  const browser=await chromium.launch(launchOptions);
  try{
    const page=await browser.newPage({viewport:{width:390,height:844},timezoneId:'Asia/Shanghai'});
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto(pathToFileURL(path.resolve('xixu-harmony/entry/src/main/resources/rawfile/index.html')).href);
    const trigger=page.locator('#tide-plan-date + button'),dialog=page.getByRole('dialog',{name:'计划日期'});
    await trigger.click();await dialog.waitFor();
    const idle=()=>page.waitForFunction(()=>document.querySelector('.xixu-control-panel')?.getAnimations().length===0);
    await idle();
    const selected=await page.locator('#tide-plan-date').inputValue();
    if(process.env.XIXU_PICKER_PREVIEW)await page.screenshot({path:process.env.XIXU_PICKER_PREVIEW});
    await dialog.getByRole('button',{name:'下个月'}).click();
    assert.equal(await page.locator('#tide-plan-date').inputValue(),selected);
    assert.ok(await dialog.getByRole('button',{name:'下个月'}).evaluate(el=>el===document.activeElement));
    const head=await dialog.locator('header').boundingBox();
    async function drag(distance){const x=head.x+head.width*.45,y=head.y+12;await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x,y+distance,{steps:6});await page.mouse.up()}
    await drag(18);await idle();assert.ok(await dialog.isVisible());
    await drag(160);await dialog.waitFor({state:'hidden'});
    await page.waitForFunction(()=>!document.querySelector('.xixu-control-layer'));
    assert.ok(await trigger.evaluate(el=>el===document.activeElement&&el.getAttribute('aria-expanded')==='false'));
    assert.equal(await page.locator('.tide-phone').evaluate(el=>el.inert),false);
    await page.setViewportSize({width:980,height:760});await trigger.click();await idle();
    const box=await dialog.boundingBox();assert.ok(Math.abs(box.y+box.height/2-380)<2);
    await dialog.locator('button').last().focus();await page.keyboard.press('Tab');assert.ok(await dialog.getByRole('button',{name:'关闭',exact:true}).evaluate(el=>el===document.activeElement));
    await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
    await page.emulateMedia({reducedMotion:'reduce'});await page.setViewportSize({width:320,height:720});await trigger.click();
    assert.equal(await dialog.evaluate(el=>el.getAnimations({subtree:true}).length),0);
    await page.keyboard.press('Escape');
    const openSettings=async()=>{await page.locator('.tide-settings-fab').click();await page.locator('[data-action=settings]').click()};
    await openSettings();await page.locator('[data-action=schedule-settings]').click();
    const start=page.locator('[name=periodStart]').first(),openTime=page.locator('[name=periodStart]+button').first();
    await start.evaluate(el=>{el.value='23:59'});await openTime.click();
    const clock=page.getByRole('dialog'),hour=clock.getByRole('textbox',{name:'小时'}),minute=clock.getByRole('textbox',{name:'分钟'}),done=clock.getByRole('button',{name:'完成',exact:true});
    assert.equal(await minute.inputValue(),'59');await done.click();assert.equal(await start.inputValue(),'23:59');
    await openTime.click();await hour.fill('24');assert.ok(await done.isDisabled());
    await hour.fill('０８');await hour.press('Enter');assert.ok(await minute.evaluate(el=>el===document.activeElement));
    await minute.fill('60');assert.ok(await done.isDisabled());await minute.fill('１７');await minute.press('Enter');
    assert.equal(await start.inputValue(),'08:17');
    await openTime.click();if(process.env.XIXU_TIME_PREVIEW)await page.screenshot({path:process.env.XIXU_TIME_PREVIEW});
    await clock.getByRole('button',{name:'45 分',exact:true}).click();await page.keyboard.press('Escape');
    assert.equal(await start.inputValue(),'08:17');
    await openTime.click();await clock.getByRole('button',{name:'45 分',exact:true}).click();await done.click();
    assert.equal(await start.inputValue(),'08:45');
    await page.reload();await openSettings();await page.locator('[data-action=ai-settings]').click();
    // Seed a large synthetic provider list on the real settings control.
    const provider=page.locator('[name=provider]');await provider.evaluate(el=>{for(let i=0;i<240;i++)el.add(new Option('模型供应商 '+i,'test-'+i))});
    await page.locator('[name=provider]+button').click();const list=page.getByRole('dialog');
    assert.equal(await list.locator('.xixu-choice').count(),60);
    await list.getByRole('button',{name:'显示更多'}).click();assert.equal(await list.locator('.xixu-choice').count(),120);
    await list.getByRole('searchbox').fill('test-239');assert.equal(await list.locator('.xixu-choice').count(),1);
    await list.getByRole('button',{name:'模型供应商 239'}).click();
    assert.equal(await provider.inputValue(),'test-239');
    await page.locator('[name=provider]+button').click();
    assert.equal(await list.locator('.xixu-choice').first().getAttribute('data-value'),'test-239');
    await list.getByRole('searchbox').fill('供应商 ＴＥＳＴ－２３８');
    assert.equal(await list.locator('.xixu-choice').count(),1);
    await list.getByRole('searchbox').press('Enter');assert.equal(await provider.inputValue(),'test-238');
    assert.deepEqual(errors,[]);
    console.log('Passed picker drag, rollback, dismissal, focus, month change, responsive geometry, reduced motion and long-list filtering.');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
