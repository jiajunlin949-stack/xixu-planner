'use strict';
const $=id=>document.getElementById(id);let token=decodeURIComponent(location.hash.slice(1)),ticket=null,bundle=null;
if(token){$('connect').elements.token.value=token;history.replaceState(null,'',location.pathname)}
const message=text=>$('message').textContent=text;
async function request(path,body,method='POST'){
  if(!token)throw Error('请先连接本机管理服务');
  const form=body instanceof FormData,headers={Authorization:'Bearer '+token};if(body&&!form)headers['Content-Type']='application/json';
  const response=await fetch('/v1/'+path,{method,headers,...(body?{body:form?body:JSON.stringify(body)}:{})}),value=await response.json();
  if(!response.ok)throw Error(value.detail||'请求未完成');return value;
}
function showRecords(target,records){target.replaceChildren();for(const row of records){const title=document.createElement('h3'),text=document.createElement('pre');title.textContent=row.title;text.textContent=(row.sent_at||row.metadata?.sent_at||'原时间未知')+'\n'+row.text;target.append(title,text)}}
function busy(button,job){button.disabled=true;return job().catch(error=>message(error.message)).finally(()=>button.disabled=false)}
$('connect').addEventListener('submit',event=>{event.preventDefault();token=new FormData(event.target).get('token');busy(event.target.querySelector('button'),async()=>{const value=await request('health',null,'GET');$('health').textContent='已连接 · '+value.documents+' 份资料 · '+value.vector_backend+' · '+(value.semantic_enabled?'已启用语义索引':'当前为文字检索');await loadModelSettings();await loadWebSearchSettings();$('privacy-terms').elements.terms.value=(await request('settings/privacy',null,'GET')).terms.join('\n');message('连接成功')})});
$('preview').addEventListener('submit',event=>{event.preventDefault();ticket=null;$('confirm').hidden=true;busy(event.target.querySelector('button'),async()=>{const value=await request('imports/chat/preview',new FormData(event.target));ticket=value;showRecords($('review'),value.preview);const summary=document.createElement('p');summary.textContent=value.messages+' 条消息。'+value.notice+' '+value.warnings.join(' ')+(value.preview_truncated?'这里只展示前10条，确认将导入全部已核对消息。':'');$('review').prepend(summary);$('confirm').hidden=false;message('尚未入库，请核对条数、发言者和时间')})});
$('confirm').addEventListener('click',event=>busy(event.target,async()=>{if(!ticket)return;const value=await request('imports/chat/confirm',{ticket:ticket.ticket,original_hash:ticket.original_hash});ticket=null;$('confirm').hidden=true;message('已导入 '+value.messages+' 条，实际更新 '+value.changed+' 条；原导出文件完整保留')}));
$('pair').addEventListener('click',event=>busy(event.target,async()=>{const value=await request('devices/code',{});bundle=value.bundle;$('servers').replaceChildren();if(!bundle?.servers?.length){$('bundle').value='';throw Error('请先以 --lan 启动服务，检查电脑是否连接可供手机访问的网络')}for(const server of bundle.servers){const option=document.createElement('option');option.value=server;option.textContent=server;$('servers').append(option)}$('bundle').value=JSON.stringify({version:1,server:$('servers').value,ca:bundle.ca,code:value.code});message('配对信息五分钟有效，只分享给自己的手机')}));
$('servers').addEventListener('change',()=>{if(bundle)$('bundle').value=JSON.stringify({version:1,server:$('servers').value,ca:bundle.ca,code:bundle.code})});
$('index').addEventListener('click',event=>busy(event.target,async()=>{const value=await request('index',{});message(value.error||(!value.enabled?'当前未启用语义索引，仍可文字检索':'索引更新完成：'+value.indexed_documents+' 份资料'))}));
$('search').addEventListener('submit',event=>{event.preventDefault();busy(event.target.querySelector('button'),async()=>{const value=await request('search',{query:new FormData(event.target).get('query')});showRecords($('results'),value.results);message(value.warning||'找到 '+value.results.length+' 个当前版本片段')})});

$('page-index').onclick = event => busy(event.target, async () => {
  const state = await request('pages/index', {});
  message(state.busy ? '页面索引正在更新' : `更新 ${state.pages} 页，跳过 ${state.skipped} 个不适用原件，失败 ${state.failed} 个。 ${state.errors.join('、')}`);
});
$('page-search').onsubmit = event => {
  event.preventDefault();
  const form = event.target, target = $('page-results');
  busy(form.querySelector('button'), async () => {
    const value = await request('pages/search', {query:form.elements.query.value});
    target.replaceChildren();
    for (const hit of value.results) {
      const button = document.createElement('button'), excerpt = document.createElement('p');
      button.textContent = hit.title + ' · 第 ' + hit.page + ' 页';
      excerpt.textContent = hit.text;
      target.append(button, excerpt);
      button.onclick = () => busy(button, async () => {
        const address = [hit.document_id,hit.version,hit.asset,hit.page].map(encodeURIComponent).join('/');
        const response = await fetch('/v1/pages/'+address,{headers:{Authorization:'Bearer '+token}});
        if (!response.ok) throw Error('原页无法打开，请检查页面依赖或重新检索');
        const image = new Image(), url = URL.createObjectURL(await response.blob());
        image.onload = image.onerror = () => URL.revokeObjectURL(url);
        image.alt = button.textContent; image.width = Math.min(540, target.clientWidth);
        image.src = url; excerpt.replaceChildren(image);
      });
    }
    message(value.warning || (value.results.length ? '选择结果即可核对原页' : '没有找到匹配页，请先更新索引或换个说法'));
  });
};
let modelSettings=null;
function fillModelSettings(value){const form=$('model-settings');for(const key of ['provider','base_url','api','model','output_token_field'])if(form.elements[key])form.elements[key].value=value[key]||'';for(const key of ['stream','structured','vision','tools','reasoning'])form.elements[key].checked=Boolean(value.capabilities?.[key]);form.elements.api_key.value='';form.elements.clear_key.checked=false}
async function loadModelSettings(){modelSettings=await request('settings/model',null,'GET');const select=$('model-settings').elements.provider;select.replaceChildren();for(const [id,provider] of Object.entries(modelSettings.providers)){const option=document.createElement('option');option.value=id;option.textContent=provider.label;select.append(option)}fillModelSettings(modelSettings);const labels={stream:'流式回复',structured:'结构化输出',vision:'图片理解',tools:'工具调用',reasoning:'推理'};const enabled=Object.keys(labels).filter(key=>modelSettings.capabilities?.[key]).map(key=>labels[key]);$('model-state').textContent=(modelSettings.key_configured?'已保存密钥。':'尚未保存密钥。')+' 当前配置：'+(enabled.join('、')||'基础文字回复')}
$('model-settings').elements.provider.addEventListener('change',event=>{if(!modelSettings)return;const id=event.target.value,preset=modelSettings.profiles?.[id]||modelSettings.providers[id];fillModelSettings({...preset,provider:id,capabilities:preset.capabilities||{stream:true}})});
$('model-settings').addEventListener('submit',event=>{event.preventDefault();busy(event.target.querySelector('button'),async()=>{const data=new FormData(event.target),body={max_output_tokens:1800,clear_key:data.has('clear_key'),capabilities:{}};for(const key of ['provider','base_url','api','model','output_token_field'])body[key]=String(data.get(key)||'').trim();for(const key of ['stream','structured','vision','tools','reasoning'])body.capabilities[key]=data.has(key);const key=String(data.get('api_key')||'').trim();if(key)body.api_key=key;await request('settings/model',body,'PUT');event.target.elements.api_key.value='';await loadModelSettings();message('设置已保存，未发送测试请求。')})});
$('show-traces').addEventListener('click',event=>busy(event.target,async()=>{const value=await request('telemetry',null,'GET'),target=$('trace-results');target.replaceChildren();for(const trace of value.traces.slice(0,50)){const line=document.createElement('p');line.textContent=trace.at+' · '+trace.route+' · '+trace.elapsed_ms+' ms · '+trace.sources+'个片段 · '+trace.outcome;
  for(const [key,label] of [['retrieve_ms','召回'],['rerank_ms','精排'],['first_text_ms','首段文字']]){
    if(Number.isFinite(trace.timings?.[key]))line.textContent+=' · '+label+' '+trace.timings[key]+' ms';
  }target.append(line)}}));

let searchDestination=null;
async function loadWebSearchSettings(){const value=await request('settings/web-search',null,'GET'),form=$('web-search-settings');form.elements.enabled.checked=value.enabled;form.elements.provider.value=value.provider_id||'brave';form.elements.port.value=value.port||8080;searchDestination=value.destination;$('search-destination').textContent=value.provider+' · '+value.destination;$('public-web-search').elements.approved.checked=false;form.elements.api_key.value='';form.elements.clear_key.checked=false;$('web-search-state').textContent=(value.enabled?'已启用':'未启用')+' · '+(value.provider_id==='searxng'?'由本机服务转发公开搜索词':value.key_configured?'已保存搜索密钥':'尚无搜索密钥')}
$('web-search-settings').addEventListener('submit',event=>{event.preventDefault();busy(event.target.querySelector('button'),async()=>{const data=new FormData(event.target),body={enabled:data.has('enabled'),provider:String(data.get('provider')),port:Number(data.get('port')),clear_key:data.has('clear_key')},key=String(data.get('api_key')||'').trim();if(key)body.api_key=key;await request('settings/web-search',body,'PUT');await loadWebSearchSettings();message('搜索设置已保存，尚未发起联网请求')})});
$('public-web-search').elements.query.addEventListener('input',()=>{$('public-web-search').elements.approved.checked=false});
$('public-web-search').addEventListener('submit',event=>{event.preventDefault();busy(event.target.querySelector('button'),async()=>{const data=new FormData(event.target);if(!data.has('approved'))return;if(!searchDestination)throw Error('请先载入搜索目的地，再核对搜索词');const value=await request('tools/search-web',{query:String(data.get('query')||''),limit:5,approved:true,review_query:true,destination:searchDestination}),target=$('web-search-results');target.replaceChildren();if(value.requires_review){event.target.elements.query.value=value.query;event.target.elements.approved.checked=false;message('已按本机隐私设置遮盖搜索词，请核对后再次发送');return}for(const result of value.results){const link=document.createElement('a'),text=document.createElement('p');link.href=result.url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=result.title;text.textContent=result.text;target.append(link,text)}event.target.elements.approved.checked=false;message('已返回网页搜索摘要；未读取网页全文，也未发送私人笔记')})});

$('privacy-terms').addEventListener('submit',event=>{event.preventDefault();busy(event.target.querySelector('button'),async()=>{const terms=String(new FormData(event.target).get('terms')||'').split(/\r?\n/).map(value=>value.trim()).filter(Boolean);await request('settings/privacy',{terms},'PUT');message('本机隐藏词表已保存，后续发送预览自动应用')})});
