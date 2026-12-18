const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium,launchOptions} = require('./browser-test-runtime.cjs');

(async () => {
  const browser = await chromium.launch(launchOptions);
  try {
    const page = await browser.newPage({viewport:{width:394,height:848},deviceScaleFactor:2});
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await page.goto(pathToFileURL(path.resolve('xixu-harmony/entry/src/main/resources/rawfile/index.html')).href);
    await page.locator('#tide-nav [data-page="notes"]').click();
    await page.locator('[data-action="new-memory"]').click();
    const body = page.locator('[name="noteText"]');
    await body.fill('等我回来接着写。');
    const poster = await page.evaluate(() => {
      const canvas = document.createElement('canvas');
      canvas.width = 680; canvas.height = 960;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle='#f6f1e4'; ctx.fillRect(0,0,680,960);
      ctx.fillStyle='#163f40'; ctx.fillRect(46,64,80,6);
      ctx.font='24px sans-serif'; ctx.fillText('FIELD NOTES     /     VOL. 01',46,118);
      ctx.font='bold 76px sans-serif'; ctx.fillText('海边散步',42,254);
      ctx.font='30px sans-serif'; ctx.fillText('周末观察手记',46,313);
      ctx.fillStyle='#c78059';ctx.beginPath();ctx.arc(464,474,96,0,Math.PI*2);ctx.fill();
      for(let n=0;n<3;n++){ctx.fillStyle=['#8eb5a7','#507d76','#235755'][n];ctx.beginPath();ctx.moveTo(0,550+n*66);ctx.bezierCurveTo(210,430+n*75,376,730+n*39,680,505+n*62);ctx.lineTo(680,810);ctx.lineTo(0,810);ctx.fill();}
      ctx.fillStyle='#163f40';ctx.font='26px sans-serif';ctx.fillText('潮汐、风向和岸边的颜色',46,898);
      return canvas.toDataURL('image/png').split(',')[1];
    });
    const files = ['海边散步.png','观察清单.png'].map(name=>({name,mimeType:'image/png',buffer:Buffer.from(poster,'base64')}));
    await page.locator('#xixu-note-images').setInputFiles(files);
    const first = page.getByRole('button',{name:'查看 海边散步.png'});
    await first.click();
    const dialog = page.getByRole('dialog',{name:'查看图片'});
    await dialog.waitFor();
    assert.equal(await dialog.locator('.xixu-photo-count').innerText(),'1 / 2');
    await page.waitForFunction(()=>document.querySelector('.xixu-photo-plane img')?.naturalWidth>0);
    if(process.env.XIXU_PHOTO_PREVIEW) {
      await dialog.evaluate(el=>Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished)));
      await page.screenshot({path:process.env.XIXU_PHOTO_PREVIEW});
    }
    await dialog.getByRole('button',{name:'放大图片'}).click();
    assert.ok(await dialog.locator('.xixu-photo-stage').evaluate(el=>el.scrollWidth>el.clientWidth));
    await dialog.getByRole('button',{name:'适应屏幕'}).click();
    const box=await dialog.locator('.xixu-photo-stage').boundingBox();
    const y=box.y+box.height/2;
    await page.mouse.move(270,y);await page.mouse.down();await page.mouse.move(100,y,{steps:6});await page.mouse.up();
    assert.equal(await dialog.locator('.xixu-photo-count').innerText(),'2 / 2');
    await page.keyboard.press('ArrowLeft');
    assert.equal(await dialog.locator('.xixu-photo-count').innerText(),'1 / 2');
    assert.ok(await page.evaluate(()=>window.XixuHandleSystemBack()));
    await dialog.waitFor({state:'detached'});
    assert.equal(await body.inputValue(),'等我回来接着写。');
    assert.ok(await first.evaluate(el=>document.activeElement===el));
    const removeFirst=page.getByRole('button',{name:'删除 海边散步.png'});
    await removeFirst.click();
    assert.ok(await page.locator('.xixu-editor-undo').evaluate(el=>{const r=el.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight}));
    await page.getByRole('button',{name:'撤销',exact:true}).click();
    assert.deepEqual(await page.locator('#xixu-note-image-list figcaption').allTextContents(),files.map(file=>file.name));
    assert.equal(await body.inputValue(),'等我回来接着写。');
    assert.ok(await first.evaluate(el=>document.activeElement===el));
    await page.getByRole('button',{name:'删除 观察清单.png'}).click();
    await page.emulateMedia({reducedMotion:'reduce'});
    await first.click();await dialog.waitFor();
    assert.equal(await dialog.locator('[data-photo=next]').isVisible(),false);
    assert.equal(await dialog.evaluate(el=>el.getAnimations({subtree:true}).length),0);
    await page.keyboard.press('Escape');
    await dialog.waitFor({state:'detached'});
    await page.getByRole('button',{name:'返回',exact:true}).click();
    assert.equal(await page.getByRole('button',{name:'撤销',exact:true}).isVisible(),false);
    await page.locator('#tide-nav [data-page="add"]').click();
    await page.getByRole('button',{name:'添加每日任务'}).click();
    await page.locator('#xixu-task-images').setInputFiles(files);
    await removeFirst.click();
    assert.ok(await page.locator('.xixu-editor-undo').evaluate(el=>{const r=el.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight}));
    await page.getByRole('button',{name:'撤销',exact:true}).click();
    assert.deepEqual(await page.locator('#xixu-task-image-list figcaption').allTextContents(),files.map(file=>file.name));
    assert.deepEqual(errors,[]);
    console.log('Attachment viewer: note draft, navigation, zoom, back, focus, deletion and reduced motion passed.');
  } finally {
    await browser.close();
  }
})().catch(err=>{console.error(err);process.exitCode=1});
