const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium, launchOptions} = require('./browser-test-runtime.cjs');

(async () => {
  const browser = await chromium.launch(launchOptions);
  try {
    const page = await browser.newPage({viewport:{width:390,height:844}, timezoneId:'Asia/Shanghai', reducedMotion:'reduce'});
    page.setDefaultTimeout(7000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.clock.setFixedTime(new Date('2026-12-02T08:00:00+08:00'));
    await page.addInitScript(() => {
      if (localStorage.getItem('xixu-v1')) return;
      const task=(id,date,time,done=false)=>({id,title:id,type:'homework',date,time,done,plan:'',course:'',repeat:'none',reminders:[],note:'',sessions:[],images:[],estimateMinutes:0});
      const seed={format:'xixu-backup',schemaVersion:10,termStart:'2026-08-31',courses:[],lessons:[],
        tasks:[task('今天交报告','2026-12-02','10:00'),task('逾期报告','2026-12-01',''),task('已完成报告','2026-12-02','',true),task('远期报告','2026-12-20','')],
        notes:[{id:'notice',title:'甲班更正通知',text:'甲班网络考试原定12月10日，改为12月17日。',category:'课程',createdAt:'2026-10-28T08:00:00+08:00',updatedAt:'2026-10-28T08:00:00+08:00',images:[]}],ocrCorrectionRules:{}};
      localStorage.setItem('xixu-v1',JSON.stringify(seed));
    });
    await page.goto(pathToFileURL(path.resolve('xixu-harmony/entry/src/main/resources/rawfile/index.html')).href);
    await page.locator('.tide-settings-fab').click();
    await page.locator('[data-action=agent-open]').click();
    const input=page.locator('[name=question]'), history=page.locator('.xixu-agent-history');
    await input.fill('稍后再写的草稿');
    await page.getByRole('button',{name:'看看今天',exact:true}).click();
    await history.getByRole('button',{name:'查看安排：今天交报告',exact:true}).waitFor();
    assert.match(await history.innerText(),/接下来 · 10:00/);
    assert.equal(await input.inputValue(),'稍后再写的草稿');
    await page.getByRole('button',{name:'新对话',exact:true}).click();
    await page.getByRole('button',{name:'查看近期 DDL',exact:true}).click();
    await history.getByRole('button',{name:'查看安排：逾期报告',exact:true}).waitFor();
    assert.doesNotMatch(await history.innerText(),/已完成报告|远期报告/);
    await history.getByRole('button',{name:'查看安排：今天交报告',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#tide-planner').dataset.panel!=='agent');
    await page.getByRole('button',{name:'返回',exact:true}).first().click();
    await input.fill('甲班网络考试后来改了吗？');
    await page.locator('#xixu-agent-form [type=submit]').click();
    const citation=history.getByRole('button',{name:'查看引用：甲班更正通知',exact:true}).first();
    await citation.waitFor();
    assert.match(await history.innerText(),/改为12月17日/);
    await citation.click();
    assert.match(await page.locator('.xixu-agent-ref:focus').innerText(),/原定12月10日/);
    assert.match(await page.locator('.xixu-agent-ref:focus button').getAttribute('data-id'),/^notice$/);
    await input.fill('折叠前的草稿');
    await page.locator('[data-action=agent-open-drawer]').click();
    const sizes=[[840,800],[280,660],[350,776],[432,936],[600,780],[720,800],[839,900],[936,432],[1120,900],[390,420]];
    for(const [width,height] of sizes){
      await page.setViewportSize({width,height});
      const sidebar=page.locator('.xixu-agent-sidebar');
      await page.waitForFunction(w=>document.querySelector('.xixu-agent-sidebar').inert===(w<840),width);
      assert.equal(await sidebar.isVisible(),width>=840);
      assert.equal(await input.inputValue(),'折叠前的草稿');
      const composer=await page.locator('#xixu-agent-form').boundingBox();
      assert.ok(composer.x>=0 && composer.x+composer.width<=width+1 && composer.y>=0 && composer.y+composer.height<=height+1,JSON.stringify({width,height,composer}));
      assert.equal(await page.locator('.xixu-agent-topbar [data-action=assistant-work]').count(),0);
    }
    await page.locator('[data-action=agent-open-drawer]').click();
    await page.getByRole('button',{name:'助手工作台',exact:true}).click();
    await page.getByRole('dialog',{name:'助手工作台'}).waitFor();
    assert.ok(!await page.locator('.xixu-agent-workspace').evaluate(el=>el.classList.contains('is-drawer-open')));
    await page.reload();
    const nav=page.getByRole('navigation',{name:'主导航'});
    for(const [width,height] of sizes){
      await page.setViewportSize({width,height});
      for(const name of ['今天','日程','课表','备忘录']){
        const tab=nav.getByRole('button',{name,exact:true});
        await tab.click();
        const bounds=await nav.boundingBox();
        assert.ok(bounds.x>=-1&&bounds.x+bounds.width<=width+1&&bounds.y+bounds.height<=height+1,name+' '+width);
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name+' overflow '+width);
      }
    }
    assert.deepEqual(errors,[]);
    console.log('Quick reads, draft preservation, cited revision, workbench and 10 window sizes passed.');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
