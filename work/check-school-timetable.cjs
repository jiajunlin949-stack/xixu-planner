const assert=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium,launchOptions}=require('./browser-test-runtime.cjs');
const XLSX=require('../xixu-harmony/web/vendor/xlsx.full.min.js');

function file(rows){
  const book=XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book,XLSX.utils.aoa_to_sheet([['课程名称','星期','节次','周次','教室'],...rows]),'个人课表');
  return {name:'模拟个人课表.xlsx',mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:Buffer.from(XLSX.write(book,{type:'array',bookType:'xlsx'}))};
}
(async()=>{
  const browser=await chromium.launch(launchOptions);
  try{
    const page=await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'});page.setDefaultTimeout(4500);
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(pathToFileURL(path.resolve('xixu-harmony/entry/src/main/resources/rawfile/index.html')).href);
    const open=async()=>{await page.locator('.tide-settings-fab').click();await page.locator('[data-action=settings]').click();await page.getByRole('button',{name:/深圳技术大学课表更新/}).click()};
    const data=()=>page.evaluate(()=>JSON.parse(localStorage.getItem('xixu-v1')));
    const preview=async rows=>{await page.locator('#school-file').setInputFiles(file(rows));await page.locator('[data-action=school-apply]').waitFor()};
    const apply=()=>page.locator('[data-action=school-apply]').click();
    const original=[['软件工程','周三','1-2','1-2','A105']],revised=[['软件工程','周三','1-2','1','A105'],['软件工程','周五','3-4','2','A203']];
    await open();await page.locator('#school-term').fill('2026-08-31');await preview(original);
    assert.equal((await data()).lessons.length,0);await apply();
    await preview([['软件工程','周三','1-2','1-2','']]);
    assert.equal(await page.locator('[data-school-index]').count(),0);await apply();
    const first=await data();assert.deepEqual(first.lessons.map(l=>l.weeks),[[1,2]]);
    await preview(original);assert.equal(await page.locator('[data-school-index]').count(),0);await apply();
    assert.deepEqual((await data()).lessons,first.lessons);
    // Add an ordinary meeting overlapping the revised class.
    await page.evaluate(()=>{const x=JSON.parse(localStorage.getItem('xixu-v1'));x.tasks.push({id:'meeting',title:'小组会',type:'meeting',date:'2026-09-11',time:x.scheduleSettings.periods[2].start,done:false,reminders:[]});localStorage.setItem('xixu-v1',JSON.stringify(x))});
    await page.reload();await open();await preview(revised);
    assert.equal(await page.locator('[data-school-index]').count(),1);
    assert.match(await page.locator('#school-review').innerText(),/小组会/);await apply();
    const updated=await data();assert.equal(updated.courses.length,1);assert.equal(updated.tasks.length,1);assert.deepEqual(updated.lessons.map(l=>l.weeks),[[1],[2]]);
    await page.evaluate(()=>{const x=JSON.parse(localStorage.getItem('xixu-v1')),src=x.lessons[1];src.cancelledDates=['2026-09-11'];x.lessons.push({...src,id:'personal-change',day:3,room:'B105',cancelledDates:[],dateOverride:'2026-09-10',rescheduledFrom:{lessonId:src.id,date:'2026-09-11',periods:[3,4]}});localStorage.setItem('xixu-v1',JSON.stringify(x))});
    await page.reload();await open();await preview(revised);
    assert.equal(await page.locator('[data-school-index]:disabled').count(),1);await apply();
    const merged=[revised[0],['软件工程','周四','3-4','2','B105']];await preview(merged);
    assert.equal(await page.locator('[data-school-index]').count(),0);await apply();
    assert.equal((await data()).lessons.filter(l=>l.room==='B105').length,1);
    await preview([merged[1]]);const missing=page.locator('[data-school-index]');assert.equal(await missing.isChecked(),false);await apply();
    assert.ok((await data()).lessons.some(l=>l.weeks.includes(1)));
    await preview([merged[1]]);await missing.check();await apply();assert.ok(!(await data()).lessons.some(l=>l.weeks.includes(1)));
    await page.reload();await page.locator('.tide-settings-fab').click();await page.locator('[data-action=agent-open]').click();
    await page.locator('[name=question]').fill('这次课表有什么变化？');
    await page.locator('#xixu-agent-form [type=submit]').click();
    await page.locator('.xixu-agent-history').getByText(/这次应用 1 项周排课变化/).first().waitFor();
    assert.deepEqual(errors,[]);console.log('School update: settings, preview, idempotence, weekly edits, conflicts, temporary overrides, matching notices, explicit removals and reload passed.');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
