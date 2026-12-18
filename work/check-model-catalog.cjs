const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {stripTypeScriptTypes}=require('node:module');
const {pathToFileURL}=require('node:url');
const {chromium,launchOptions}=require('./browser-test-runtime.cjs');
const source=fs.readFileSync('xixu-harmony/entry/src/main/ets/common/ModelGateway.ets','utf8').replace(/^import .*;$/gm,'').replace('export class ModelGateway','class ModelGateway');
const gateway=stripTypeScriptTypes(source);
(async()=>{
  const browser=await chromium.launch(launchOptions);
  try{
    const page=await browser.newPage({viewport:{width:390,height:844}});page.setDefaultTimeout(4500);
    await page.addInitScript({content:`(()=>{
      const util={TextEncoder,TextDecoder,Base64Helper:class {}},asset={};
      class SecureRecords { read(){return this.data||''} write(alias,data){this.data=data} }
      window.fixtureCalls=[];
      const http={RequestMethod:{GET:'GET',POST:'POST'},HttpDataType:{STRING:'string'},createHttp:()=>({
        destroy(){},async request(url,options){
          window.fixtureCalls.push({url,options});
          if(window.delayCatalog)await new Promise(resolve=>window.resumeCatalog=resolve);
          if(window.catalogStatus)return {responseCode:window.catalogStatus,result:'private error details'};
          if(options.method==='POST'&&window.probeReply)return {responseCode:200,result:JSON.stringify(window.probeReply)};
          const body=url.endsWith('?after_id=next')?{data:[{id:'alpha'},{id:'org/beta'}]}:{data:[{id:'alpha'}],has_more:true,last_id:'next'};
          return {responseCode:200,result:JSON.stringify(body)};
        }})};
      `+gateway+`
      window.XixuModels=new ModelGateway({runJavaScript:async script=>{
        const args=script.slice(script.lastIndexOf('window.XixuReceiveModel(')+'window.XixuReceiveModel('.length,-1);
        window.XixuReceiveModel(...JSON.parse('['+args+']'));
      }});
    })();`});
    await page.goto(pathToFileURL(path.resolve('xixu-harmony/entry/src/main/resources/rawfile/index.html')).href);
    await page.locator('.tide-settings-fab').click();await page.locator('[data-action=settings]').click();await page.locator('[data-action=ai-settings]').click();
    const form=page.locator('#xixu-provider-form'),field=name=>form.locator('[name='+name+']'),fetch=form.getByRole('button',{name:'获取上游模型'});
    await field('provider').selectOption('new');await field('label').fill('测试连接');await field('base_url').fill('https://fixture.example');
    await field('api_key').fill('fixture-secret');await field('auth').selectOption('x-api-key');await fetch.click();
    await form.getByText('已获取 2 个模型').waitFor();
    await field('model_filter').fill('beta');assert.equal(await field('catalog_model').locator('option').count(),2);
    await field('catalog_model').selectOption('org/beta');assert.equal(await field('model').inputValue(),'org/beta');
    await form.getByRole('button',{name:'保存并使用'}).click();
    const profile=await page.evaluate(()=>JSON.parse(window.XixuModels.publicConfig()));
    assert.equal(profile.label,'测试连接');assert.ok(profile.key_configured);assert.equal(profile.base_url,'https://fixture.example/v1');
    assert.equal(profile.auth,'x-api-key');assert.equal(profile.model,'org/beta');assert.ok(!JSON.stringify(profile).includes('fixture-secret'));
    await page.evaluate(()=>{const p=JSON.parse(window.XixuModels.publicConfig());window.XixuModels.start('test-send',p.revision,JSON.stringify({model:p.model,messages:[],stream:false}))});
    const calls=await page.evaluate(()=>window.fixtureCalls);
    assert.deepEqual(calls.map(x=>x.url),['https://fixture.example/v1/models','https://fixture.example/v1/models?after_id=next','https://fixture.example/v1/chat/completions']);
    assert.ok(calls.every(x=>x.options.header['x-api-key']==='fixture-secret'&&x.options.maxRedirects===0));
    assert.equal(JSON.parse(calls[2].options.extraData).model,'org/beta');
    await field('base_url').fill('https://another.example/v1');await fetch.click();await form.getByText(/未能获取模型/).waitFor();
    assert.equal(await page.evaluate(()=>window.fixtureCalls.length),3);
    await field('base_url').fill(profile.base_url);await page.evaluate(()=>window.catalogStatus=403);await fetch.click();await form.getByText(/HTTP 403/).waitFor();assert.equal(await field('model').inputValue(),'org/beta');
    await page.evaluate(()=>{window.catalogStatus=0;window.delayCatalog=true});await fetch.click();await page.waitForFunction(()=>window.resumeCatalog);
    await field('provider').selectOption('claude');await page.evaluate(()=>window.resumeCatalog());
    assert.ok(await form.locator('[data-catalog-picker]').isHidden());assert.equal(await field('api_key').inputValue(),'');
    await page.evaluate(()=>window.delayCatalog=false);await field('api_key').fill('another-fixture-key');await fetch.click();await form.getByText('已获取 2 个模型').waitFor();
    const last=await page.evaluate(()=>window.fixtureCalls.at(-1));assert.equal(last.options.header['anthropic-version'],'2023-06-01');assert.equal(last.options.header['x-api-key'],'another-fixture-key');
    await field('api').selectOption('responses');await field('auth').selectOption('bearer');await fetch.click();await form.getByText('已获取 2 个模型').waitFor();
    assert.equal(await page.evaluate(()=>window.fixtureCalls.at(-1).options.header.Authorization),'Bearer another-fixture-key');
    const probe=form.getByRole('button',{name:'测试当前模型'}),status=form.locator('[data-probe-status]');
    await field('model').fill('test-id');
    for(const [api,reply,route] of [
      ['responses',{status:'completed',output:[{type:'message',content:[{type:'output_text',text:'OK'}]}]},'responses'],
      ['messages',{stop_reason:'end_turn',content:[{type:'text',text:'OK'}]},'messages'],
      ['chat',{choices:[{finish_reason:'stop',message:{content:'OK'}}]},'chat/completions']
    ]){
      await field('api').selectOption(api);await page.evaluate(value=>window.probeReply=value,reply);
      await probe.click();await status.getByText(/文本回复正常 · test-id/).waitFor();
      const call=await page.evaluate(()=>window.fixtureCalls.at(-1)),body=JSON.parse(call.options.extraData);
      assert.ok(call.url.endsWith('/'+route));assert.equal(body.model,'test-id');assert.equal(body.stream,false);
      assert.equal(api==='responses'?body.input:body.messages[0].content,'Reply with OK.');
      assert.equal(api==='responses'?body.max_output_tokens:body.max_tokens,128);
    }
    assert.equal(await page.evaluate(()=>JSON.parse(window.XixuModels.publicConfig()).model),'org/beta');
    await page.evaluate(()=>window.probeReply={choices:[{finish_reason:'stop',message:{content:'  '}}]});
    await probe.click();await status.getByText(/测试未通过/).waitFor();
    await page.evaluate(()=>window.catalogStatus=403);await probe.click();await status.getByText(/HTTP 403/).waitFor();
    await page.evaluate(()=>{window.catalogStatus=0;window.delayCatalog=true;window.resumeCatalog=null});await probe.click();
    await page.waitForFunction(()=>typeof window.resumeCatalog==='function');assert.ok(await probe.isDisabled());
    await field('model').fill('another-id');await page.evaluate(()=>window.resumeCatalog());assert.equal(await status.innerText(),'');
    console.log('Verified model probes for three protocols, fixed input, output budget, draft isolation, errors and stale results.');
    console.log('Verified discovery, pagination, deduplication, search, selection, actual request routing, auth modes, saved-key isolation, stale responses and manual fallback with simulated upstreams.');
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
