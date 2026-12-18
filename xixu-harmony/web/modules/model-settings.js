  const modelProtocols={chat:'Chat Completions',responses:'Responses',messages:'Claude Messages'};
  const modelAuthModes={auto:'自动（按协议）',bearer:'Bearer','x-api-key':'x-api-key'};
  const modelCapabilities={stream:'流式回复',structured:'JSON 结构输出',vision:'图片理解',tools:'工具参数',reasoning:'推理模型'};
  const modelFormState=new WeakMap();
  let pendingModelCatalog=null,pendingModelProbe=null;
  function modelOptions(items,current){
    return Object.entries(items).map(([id,label])=>'<option value="'+esc(id)+'" '+(id===current?'selected':'')+'>'+esc(label)+'</option>').join('');
  }
  function renderAiSettings(){
    const active=assistantModelConfig(),presets=XIXU_PROVIDER_CATALOG.providers;
    const choices=Object.fromEntries(presets.map(p=>[p.id,p.label]));
    for(const p of active.profiles||[])choices[p.provider]=p.label||choices[p.provider]||p.provider;
    choices.new='＋ 新建自定义连接';
    const cfg=active.provider?active:presets[0],caps=cfg.capabilities||XIXU_PROVIDER_CATALOG.defaultCapabilities;
    return top('模型连接')+'<form id="xixu-provider-form" class="tide-form">'+
      '<label class="tide-field">服务商或网关<select name="provider">'+modelOptions(choices,cfg.provider||cfg.id)+'</select></label>'+
      '<label class="tide-field">连接名称<input name="label" maxlength="60" placeholder="例如：我的网关" value="'+esc(cfg.label||'')+'"></label>'+
      '<label class="tide-field">基础 URL<input name="base_url" type="url" required maxlength="500" placeholder="https://gateway.example/v1" value="'+esc(cfg.base_url||'')+'"></label>'+
      '<label class="tide-field">请求协议<select name="api">'+modelOptions(modelProtocols,cfg.api)+'</select></label>'+
      '<label class="tide-field">认证方式<select name="auth">'+modelOptions(modelAuthModes,cfg.auth||'auto')+'</select></label>'+
      '<label class="tide-field">API 密钥<input name="api_key" type="password" autocomplete="off" maxlength="500" placeholder="已保存的同地址密钥可留空"></label>'+
      '<button type="button" class="tide-secondary" data-action="fetch-model-catalog">获取上游模型</button>'+
      '<span data-catalog-status aria-live="polite"></span><div data-catalog-picker hidden>'+
      '<label class="tide-field">筛选模型<input type="search" name="model_filter" placeholder="输入名称或模型 ID"></label>'+
      '<label class="tide-field">可用模型<select name="catalog_model"></select></label></div>'+
      '<label class="tide-field">使用的模型 ID<input name="model" required maxlength="150" placeholder="从上方选择或手动填写" value="'+esc(cfg.model||'')+'"></label>'+
      '<button type="button" class="tide-secondary" data-action="test-current-model">测试当前模型</button>'+
      '<small>向所选模型发送一句固定短消息，可能使用少量 API 额度。</small><span data-probe-status role="status"></span>'+
      '<details><summary>模型能力与高级设置</summary>'+Object.entries(modelCapabilities).map(([key,label])=>'<label class="xixu-check-line"><input type="checkbox" name="'+key+'" '+(caps[key]?'checked':'')+'>'+label+'</label>').join('')+
      '<label class="tide-field">Chat 输出长度字段<select name="output_token_field">'+modelOptions({max_tokens:'max_tokens',max_completion_tokens:'max_completion_tokens'},cfg.output_token_field||'max_tokens')+'</select></label>'+
      '<label class="xixu-check-line"><input name="clear_key" type="checkbox">移除当前连接的密钥</label></details>'+
      '<button class="tide-primary tide-full">保存并使用</button></form>';
  }
  function modelSettingsState(form){
    if(!modelFormState.has(form))modelFormState.set(form,{id:'custom-'+uid().toLowerCase().replace(/[^a-z0-9-]/g,'').slice(0,30),models:[]});
    return modelFormState.get(form);
  }
  function modelInputs(form){
    const fields=form.elements,p=fields.provider.value,isNew=p==='new',provider=isNew?modelSettingsState(form).id:p;
    let address=fields.base_url.value.trim();
    const saved=assistantModelConfig().profiles?.find(item=>item.provider===provider);
    if(!/^https:\/\/[a-z0-9.-]+(?::443)?(?:\/[a-z0-9_./-]*)?$/i.test(address)||address.split('/').includes('..'))throw Error('请填写 HTTPS 基础 URL，例如 https://gateway.example/v1。');
    // Preserve existing base paths. A new custom gateway with only a hostname uses /v1.
    const bare=/^https:\/\/[^/]+$/i.test(address);
    address=address.replace(/\/+$/,'').replace(/\/(?:chat\/completions|responses|messages|models)$/,'');
    if(bare&&(isNew||p==='custom'||p.startsWith('custom-'))&&saved?.base_url!==address)address+='/v1';
    return {provider,base_url:address,api:fields.api.value,auth:fields.auth.value,api_key:fields.api_key.value.trim()};
  }
  function clearModelProbe(form){
    if(pendingModelProbe?.form===form){
      const {id}=pendingModelProbe;pendingModelProbe=null;
      assistantResolveModel(id,Error('已取消'));
    }
    form.querySelector('[data-action=test-current-model]').disabled=false;
    form.querySelector('[data-probe-status]').textContent='';
  }
  function startModelProbe(form){
    if(pendingModelProbe)clearModelProbe(pendingModelProbe.form);
    const status=form.querySelector('[data-probe-status]'),button=form.querySelector('[data-action=test-current-model]');
    const id='probe-'+uid(),start=performance.now();
    try{
      const query=modelInputs(form);
      query.model=form.elements.model.value.trim();query.output_token_field=form.elements.output_token_field.value;
      if(!query.model)throw Error('请先选择模型或填写模型 ID。');
      if(form.elements.clear_key.checked)throw Error('请先取消移除密钥，再测试模型。');
      if(!window.XixuModels?.testModel)throw Error('请在更新后的鸿蒙应用中测试模型。');
      const finish=message=>{
        if(pendingModelProbe?.id!==id)return;
        pendingModelProbe=null;
        if(form.isConnected){button.disabled=false;status.textContent=message}
      };
      const reject=error=>{
        const code=String(error.message).match(/HTTP (\d{3})/)?.[1];
        const reason={'401':'请检查密钥和认证方式','403':'请检查密钥是否有权调用这个模型','404':'请核对基础 URL 和模型 ID','429':'请检查上游额度或稍后重试'}[code];
        finish('测试未通过 · '+(code?'HTTP '+code+(reason?' · '+reason:''):/超时/.test(error.message)?'请求超时':/中断/.test(error.message)?'连接中断':'未收到完整的文本回复，请核对协议或模型类型。'));
      };
      pendingModelProbe={id,form};button.disabled=true;status.textContent='正在测试 '+query.model+'…';
      assistantModelPending.set(id,{profile:{api:query.api},finished:false,text:'',
        resolve:text=>finish(typeof text==='string'&&text.trim()?'文本回复正常 · '+query.model+' · '+((performance.now()-start)/1000).toFixed(1)+' 秒':'测试未通过 · 回复中没有文本。'),reject,
        timer:setTimeout(()=>assistantResolveModel(id,Error('请求超时')),30000)});
      if(!window.XixuModels.testModel(id,JSON.stringify(query)))throw Error('请检查当前地址的密钥，或等待其他请求完成后再试。');
    }catch(error){clearModelProbe(form);status.textContent=error.message}
  }
  function resetModelPicker(form){
    if(pendingModelCatalog?.form===form){window.XixuModels?.cancel?.(pendingModelCatalog.id);pendingModelCatalog=null}
    modelSettingsState(form).models=[];
    form.querySelector('[data-catalog-picker]').hidden=true;
    form.querySelector('[data-catalog-status]').textContent='';
    form.querySelector('[data-action=fetch-model-catalog]').disabled=false;
    form.elements.model_filter.value='';
  }
  function showModelOptions(form){
    const needle=form.elements.model_filter.value.trim().toLowerCase(),choice=form.elements.catalog_model;
    const models=modelSettingsState(form).models.filter(id=>id.toLowerCase().includes(needle));
    choice.replaceChildren(new Option(models.length?'请选择模型':'没有匹配的模型',''));
    const fragment=document.createDocumentFragment();
    for(const id of models)fragment.append(new Option(id,id));
    choice.append(fragment);choice.value=models.includes(form.elements.model.value)?form.elements.model.value:'';
    const label=choice.nextElementSibling?.querySelector('span');if(label)label.textContent=selectedText(choice);
  }
  function receiveModelCatalog(id,type,body){
    if(pendingModelCatalog?.id!==id)return;
    const {form}=pendingModelCatalog;pendingModelCatalog=null;
    if(!form.isConnected)return;
    form.querySelector('[data-action=fetch-model-catalog]').disabled=false;
    const status=form.querySelector('[data-catalog-status]');
    if(type==='catalog-error'){status.textContent=body;return}
    try{
      const result=JSON.parse(body),models=result.models;
      if(!Array.isArray(models)||models.some(value=>typeof value!=='string'))throw Error();
      modelSettingsState(form).models=models;
      status.textContent=models.length?'已获取 '+models.length+' 个模型'+(result.partial?'（部分目录，可手填其他 ID）':''):'上游返回了空目录，可手动填写模型 ID。';
      form.querySelector('[data-catalog-picker]').hidden=!models.length;
      showModelOptions(form);
    }catch(_){status.textContent='无法读取模型目录，可手动填写模型 ID。'}
  }
  root.addEventListener('click',event=>{
    const probe=event.target.closest('[data-action=test-current-model]');if(probe){startModelProbe(probe.form);return}
    const button=event.target.closest('[data-action=fetch-model-catalog]');if(!button)return;
    const form=button.form,status=form.querySelector('[data-catalog-status]');
    resetModelPicker(form);
    try{
      const query=modelInputs(form);
      if(!window.XixuModels?.listModels)throw Error('请在更新后的鸿蒙应用中获取模型目录。');
      if(form.elements.clear_key.checked)throw Error('请先取消移除密钥，再获取模型。');
      if(pendingModelCatalog)resetModelPicker(pendingModelCatalog.form);
      const id='catalog-'+uid().toLowerCase().replace(/[^a-z0-9-]/g,'');
      pendingModelCatalog={id,form};button.disabled=true;status.textContent='正在读取 '+query.base_url+'/models';
      if(!window.XixuModels.listModels(id,JSON.stringify(query)))throw Error('未能获取模型，请检查基础 URL 和此地址的 API 密钥。');
    }catch(e){pendingModelCatalog=null;button.disabled=false;status.textContent=e.message}
  });
  root.addEventListener('input',event=>{
    const field=event.target,form=field.closest('#xixu-provider-form');if(!form)return;
    if(['base_url','api_key','model'].includes(field.name))clearModelProbe(form);
    if(field.name==='model_filter')showModelOptions(form);
    if(['base_url','api_key'].includes(field.name))resetModelPicker(form);
  });
  root.addEventListener('change',event=>{
    const field=event.target,form=field.closest('#xixu-provider-form');if(!form)return;
    if(['catalog_model','provider','auth','api','clear_key','output_token_field'].includes(field.name))clearModelProbe(form);
    if(field.name==='catalog_model'&&field.value){form.elements.model.value=field.value;return}
    if(['api','auth','clear_key'].includes(field.name)){resetModelPicker(form);return}
    if(field.name!=='provider')return;
    resetModelPicker(form);
    const preset=assistantModelConfig().profiles?.find(item=>item.provider===field.value)||XIXU_PROVIDER_CATALOG.providers.find(item=>item.id===field.value)||{};
    for(const key of ['base_url','model','label'])form.elements[key].value=key==='label'&&preset.id?'':preset[key]||'';
    form.elements.api.value=preset.api||'chat';form.elements.auth.value=preset.auth||'auto';
    form.elements.api_key.value='';form.elements.clear_key.checked=false;
    form.elements.output_token_field.value=preset.output_token_field||'max_tokens';
    for(const key of Object.keys(modelCapabilities))form.elements[key].checked=(preset.capabilities||XIXU_PROVIDER_CATALOG.defaultCapabilities)[key];
  });
  root.addEventListener('submit',event=>{
    const form=event.target;if(form.id!=='xixu-provider-form')return;
    event.preventDefault();event.stopImmediatePropagation();
    try{
      const cfg=modelInputs(form),fields=form.elements;
      cfg.label=fields.label.value.trim()||(fields.provider.value==='new'?new URL(cfg.base_url).host:'');
      cfg.model=fields.model.value.trim();if(!cfg.model)throw Error('请选择一个上游模型或填写模型 ID。');
      cfg.clear_key=fields.clear_key.checked;cfg.output_token_field=fields.output_token_field.value;
      const previous=assistantModelConfig().profiles?.find(p=>p.provider===cfg.provider);
      if(previous?.key_configured&&previous.base_url!==cfg.base_url&&!cfg.api_key&&!cfg.clear_key)throw Error('基础 URL 已更改，请填写新地址的密钥，或选择移除旧密钥。');
      cfg.capabilities=Object.fromEntries(Object.keys(modelCapabilities).map(key=>[key,fields[key].checked]));
      if(!window.XixuModels?.save?.(JSON.stringify(cfg)))throw Error('配置未保存，请检查 HTTPS 地址、模型 ID 和密钥。');
      clearModelProbe(form);resetModelPicker(form);fields.api_key.value='';render(false);notify('已使用 '+cfg.model);
    }catch(e){notify(e.message)}
  },true);
