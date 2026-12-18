  const motionPreference = matchMedia('(prefers-reduced-motion: reduce)');
  const transparencyPreference = matchMedia('(prefers-reduced-transparency: reduce)');
  const swipeTabs = ['today','agenda','timetable','notes'];
  let renderedScene = '', renderedPage = '', renderedHtml = '', renderedPanel = null, renderedParent = null;
  let viewAnimation = null;
  let connectedSwipeCommit = false;
  const tabScroll = new Map();
  const switchPositions = new Map();
  const smoothEase = 'cubic-bezier(.32,.72,0,1)';
  // Keep page motion short and single-layered. ArkWeb can flash when two full
  // translucent pages and a backdrop-filtered fixed bar are composited at once.
  const slideDuration = 300;
  let controlPanel = null;
  const hyaliteNodes = new Set();

  function tactile(pattern=7){
    if(!motionAllowed()||typeof navigator.vibrate!=='function')return;
    try{navigator.vibrate(pattern)}catch(_){}
  }

  function hyaliteCapable(){
    const engine=window.Hyalite;if(!engine||transparencyPreference.matches)return false;
    // Mobile uses the translucent CSS material. SVG displacement on nested
    // backdrops is costly in ArkWeb even when CSS.supports accepts its syntax.
    if(window.XixuStore||matchMedia('(pointer:coarse)').matches)return false;
    return engine.supported();
  }
  function attachHyalite(node,options){
    if(!node||node.dataset.hyaliteAttached==='true'||!hyaliteCapable())return;
    window.Hyalite.attach(node,options);node.dataset.hyaliteAttached='true';hyaliteNodes.add(node);
  }
  function detachHyalite(){
    hyaliteNodes.forEach(node=>{window.Hyalite?.detach(node);delete node.dataset.hyaliteAttached});
    hyaliteNodes.clear();
  }
  function syncHyaliteGlass(){
    const mobile=Boolean(window.XixuStore)||matchMedia('(pointer:coarse)').matches;
    root.classList.toggle('xixu-mobile-material',mobile);
    if(!hyaliteCapable()){detachHyalite();return}
    hyaliteNodes.forEach(node=>{if(!node.isConnected){window.Hyalite?.detach(node);hyaliteNodes.delete(node)}});
    // Keep the edge field unfolded so Hyalite can smooth text beneath the rim.
    attachHyalite(nav,{bevel:16,thickness:38,slope:.95,shape:'squircle',blur:2.2,dispersion:.2,shade:.24,rim:1.35,edgeW:4,sat:.94,edge:.38,light:-132,smooth:1.2,materialize:260});
    // The selected tab is an opaque highlight; only its surrounding bar refracts.
    attachHyalite(nav.querySelector('.tide-add'),{bevel:22,thickness:62,slope:.95,shape:'circle',blur:1,dispersion:.35,shade:.36,rim:1.75,edgeW:5,sat:.94,edge:.5,light:-136,smooth:1.2,materialize:340});
    attachHyalite(main.querySelector('.xixu-note-create'),{bevel:16,thickness:40,slope:.95,shape:'squircle',blur:1,dispersion:.25,shade:.28,rim:1.45,edgeW:4,sat:.94,edge:.4,light:-136,smooth:1.1,materialize:260});
    attachHyalite(main.querySelector('.xixu-agent-composer'),{bevel:16,thickness:36,slope:.95,shape:'squircle',blur:1.3,dispersion:.2,shade:.24,rim:1.25,edgeW:4,sat:.96,edge:.34,light:-132,smooth:1.1,materialize:220});
  }
  transparencyPreference.addEventListener?.('change',()=>requestAnimationFrame(syncHyaliteGlass));

  function syncBackState(){window.XixuBack?.setCanGoBack(Boolean(controlPanel)||canNavigateBack());}

  function revealSheet(sheet,picker=false){
    if(!motionAllowed())return;
    const desktop=picker&&matchMedia('(min-width:840px)').matches;
    const transform=desktop?'translateY(8px) scale(.975)':picker?'translateY(calc(100% + 24px))':'translateY(24px)';
    sheet.animate([{transform,opacity:picker&&!desktop?1:.78},{transform:'none',opacity:1}],{duration:desktop?200:picker?310:260,easing:smoothEase});
  }
  function closeControlPanel(immediate=false){
    if(!controlPanel)return false;
    const {layer,sheet,scrim,trigger,background,wasInert}=controlPanel;
    controlPanel=null;
    background.inert=wasInert;
    layer.inert=true;
    layer.style.pointerEvents='none';
    trigger?.setAttribute('aria-expanded','false');
    if(trigger?.isConnected)trigger.focus({preventScroll:true});
    syncBackState();
    if(!motionAllowed()||immediate===true){layer.remove();return true}
    const start=getComputedStyle(sheet).transform,opacity=getComputedStyle(scrim).opacity;
    sheet.getAnimations().forEach(a=>a.cancel());
    scrim.getAnimations().forEach(a=>a.cancel());
    const desktop=matchMedia('(min-width:840px)').matches;
    const exit=sheet.animate([{transform:start,opacity:1},{transform:desktop?'translateY(6px) scale(.98)':'translateY(calc(100% + 24px))',opacity:desktop?0:1}],{duration:190,easing:'cubic-bezier(.4,0,.8,.4)',fill:'forwards'});
    scrim.animate([{opacity},{opacity:0}],{duration:180,fill:'forwards'});
    exit.finished.then(()=>layer.remove(),()=>layer.remove());
    return true;
  }
  function bindSheetDrag(head,sheet,scrim){
    let drag=null;
    head.addEventListener('pointerdown',e=>{
      if(!e.isPrimary||e.button!==0||e.target.closest('button')||matchMedia('(min-width:840px)').matches)return;
      const transform=getComputedStyle(sheet).transform,opacity=getComputedStyle(scrim).opacity;
      const offset=transform==='none'?0:new DOMMatrixReadOnly(transform).m42;
      sheet.style.transform=transform;scrim.style.opacity=opacity;
      sheet.getAnimations().forEach(a=>a.cancel());scrim.getAnimations().forEach(a=>a.cancel());
      drag={id:e.pointerId,y:e.clientY,offset:Math.max(0,offset),at:e.timeStamp,height:sheet.offsetHeight};
      head.setPointerCapture(e.pointerId);
    });
    head.addEventListener('pointermove',e=>{
      if(!drag||e.pointerId!==drag.id)return;
      const dy=Math.max(0,drag.offset+e.clientY-drag.y);
      sheet.style.transform='translateY('+dy+'px)';
      scrim.style.opacity=String(Math.max(.1,1-dy/drag.height));
    });
    function release(e){
      if(!drag||e.pointerId!==drag.id)return;
      const {height,y,at}=drag;drag=null;
      const distance=e.clientY-y;
      if(e.type==='pointerup'&&(distance>height*.30||distance>32&&distance/Math.max(1,e.timeStamp-at)>.65)){closeControlPanel();return}
      const transform=getComputedStyle(sheet).transform,opacity=getComputedStyle(scrim).opacity;
      sheet.style.transform='';scrim.style.opacity='';
      if(motionAllowed()){
        sheet.animate([{transform},{transform:'none'}],{duration:230,easing:smoothEase});
        scrim.animate([{opacity},{opacity:1}],{duration:180});
      }
    }
    for(const type of ['pointerup','pointercancel','lostpointercapture'])head.addEventListener(type,release);
  }
  window.XixuHasTransientPanel=()=>Boolean(controlPanel||activePhotoDialog);
  window.XixuCloseTransientPanel=()=>closeAttachmentViewer()||closeControlPanel();
  function selectedText(control){
    if(control.tagName==='SELECT')return control.selectedOptions[0]?.textContent||'请选择';
    if(control.type==='date')return control.value?(control.closest('.xixu-home-month')?new Intl.DateTimeFormat('zh-CN',{month:'long',year:'numeric',timeZone:'UTC'}).format(new Date(control.value+'T12:00:00Z')):dateLabel(control.value)+' · '+weekday(control.value)):'请选择日期';
    if(control.type==='time')return control.value||(control.required?'请选择时间':'不设置时间');
    return control.value||'请选择';
  }
  function controlTitle(control){
    return control.getAttribute('aria-label')||control.closest('label')?.childNodes[0]?.textContent?.trim()||'请选择';
  }
  function setControlValue(control,value,close=true){
    control.value=value;
    const trigger=control.nextElementSibling?.matches('.xixu-control-trigger')?control.nextElementSibling:null;
    if(trigger)trigger.querySelector('span').textContent=selectedText(control);
    if(close)closeControlPanel();
    control.dispatchEvent(new Event('input',{bubbles:true}));
    control.dispatchEvent(new Event('change',{bubbles:true}));
  }
  function panelShell(control,body){
    closeControlPanel(true);
    const layer=document.createElement('div');layer.className='xixu-control-layer';
    layer.innerHTML='<button class="xixu-control-scrim" tabindex="-1" aria-label="关闭选择器"></button><section class="xixu-control-panel" role="dialog" aria-modal="true" tabindex="-1"><header class="xixu-control-head"><h2></h2><button type="button" class="xixu-control-close" aria-label="关闭">'+icon('x')+'</button></header><div class="xixu-control-body"></div></section>';
    const sheet=layer.querySelector('section'),head=sheet.querySelector('header'),scrim=layer.firstElementChild;
    const title=controlTitle(control);
    sheet.setAttribute('aria-label',title);head.querySelector('h2').textContent=title;
    sheet.lastElementChild.append(body);
    const trigger=control.nextElementSibling,background=root.querySelector('.tide-phone');
    controlPanel={layer,sheet,scrim,trigger,background,wasInert:background.inert};
    root.append(layer);background.inert=true;trigger?.setAttribute('aria-expanded','true');
    icons();syncBackState();sheet.focus({preventScroll:true});
    head.querySelector('button').addEventListener('click',()=>closeControlPanel());
    scrim.addEventListener('click',()=>closeControlPanel());
    layer.addEventListener('keydown',e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeControlPanel();return}
      if(e.key!=='Tab')return;
      const items=[...sheet.querySelectorAll('button:not(:disabled),input:not(:disabled)')].filter(el=>el.getClientRects().length);
      if(!items.length)return;
      const first=items[0],last=items.at(-1);
      if(e.shiftKey&&(document.activeElement===first||document.activeElement===sheet)){e.preventDefault();last.focus()}
      else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}
    });
    bindSheetDrag(head,sheet,scrim);
    if(motionAllowed()){
      revealSheet(sheet,true);
      scrim.animate([{opacity:0},{opacity:1}],{duration:200});
    }
    return layer;
  }
  function openSelectPanel(control){
    const body=document.createElement('div'),list=document.createElement('div');
    const isWeek=control.id==='tide-week-select',options=[...control.options];
    const searchable=!isWeek&&options.length>16;
    const normalize=value=>value.normalize('NFKC').toLowerCase().trim();
    const selected=control.selectedOptions[0];
    const ordered=searchable&&selected?.value?[selected,...options.filter(o=>o!==selected)]:options;
    const keys=searchable?new Map(options.map(o=>[o,normalize(o.textContent+' '+o.value)])):null;
    let search,limit=60;
    list.className=isWeek?'xixu-week-choices':'xixu-choice-list';
    if(searchable){
      search=document.createElement('input');search.type='search';search.className='xixu-picker-search';
      search.placeholder='搜索选项';search.setAttribute('aria-label','搜索选项');
      search.addEventListener('input',()=>{limit=60;draw()});
      search.addEventListener('keydown',event=>{
        if(event.isComposing||event.keyCode===229)return;
        const first=list.querySelector('.xixu-choice:not(:disabled)');if(!first)return;
        if(event.key==='ArrowDown'){event.preventDefault();first.focus()}
        else if(event.key==='Enter'&&list.querySelectorAll('.xixu-choice:not(:disabled)').length===1){event.preventDefault();first.click()}
      });
      body.append(search);
    }
    body.append(list);
    function draw(){
      const query=normalize(search?.value||'');
      const terms=query.split(/\s+/);
      const matches=query?ordered.filter(o=>terms.every(term=>keys.get(o).includes(term))):ordered;
      const visible=matches.slice(0,limit);
      list.replaceChildren();
      for(const option of visible){
        const button=document.createElement('button');button.type='button';button.className='xixu-choice';button.dataset.value=option.value;
        button.disabled=option.disabled;button.setAttribute('aria-pressed',String(option.selected));
        if(isWeek){
          const strong=document.createElement('strong'),parity=document.createElement('small');
          strong.textContent=option.textContent.match(/\d+/)?.[0]||option.textContent;
          parity.textContent=Number(option.value)%2?'单周':'双周';button.append(strong,parity);button.setAttribute('aria-label',option.textContent);
        }else button.textContent=option.textContent;
        list.append(button);
      }
      if(matches.length>limit){const more=document.createElement('button');more.type='button';more.className='tide-link';more.dataset.more='';more.textContent='显示更多';list.append(more)}
      if(!matches.length){const empty=document.createElement('p');empty.setAttribute('role','status');empty.textContent='没有匹配的选项';list.append(empty)}
    }
    list.addEventListener('click',e=>{
      const btn=e.target.closest('button');if(!btn)return;
      if(btn.hasAttribute('data-more')){const firstNew=limit;limit+=60;draw();list.children[firstNew]?.focus({preventScroll:true});return}
      setControlValue(control,btn.dataset.value);
    });
    draw();panelShell(control,body);
  }
  function monthDays(value){
    const base=value?new Date(value+'T12:00:00'):new Date();
    return {year:base.getFullYear(),month:base.getMonth()};
  }
  function openDatePanel(control){
    const body=document.createElement('div');body.className='xixu-calendar';
    let shown=monthDays(control.value);
    const draw=(direction=0)=>{
      const first=new Date(shown.year,shown.month,1,12),start=(first.getDay()+6)%7;
      const last=new Date(shown.year,shown.month+1,0,12).getDate();
      const previous=new Date(shown.year,shown.month,0,12).getDate();
      const cells=[];
      for(let i=0;i<42;i++){
        const n=i-start+1;let date,muted=false;
        if(n<1){date=new Date(shown.year,shown.month-1,previous+n,12);muted=true}
        else if(n>last){date=new Date(shown.year,shown.month+1,n-last,12);muted=true}
        else date=new Date(shown.year,shown.month,n,12);
        const value=[date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
        cells.push('<button type="button" data-date="'+value+'" class="'+(muted?'is-muted ':'')+(value===localDay()?'is-today ':'')+'" '+(value===control.value?'aria-pressed="true"':'')+'>'+date.getDate()+'</button>');
      }
      const monthLabel=new Intl.DateTimeFormat('zh-CN',{month:'long',year:'numeric'}).format(first);
      body.innerHTML='<div class="xixu-calendar-nav"><button type="button" data-month="-1" aria-label="上个月">'+icon('chevron-left')+'</button><strong>'+monthLabel+'</strong><button type="button" data-month="1" aria-label="下个月">'+icon('chevron-right')+'</button></div><div class="xixu-calendar-week">'+['一','二','三','四','五','六','日'].map(d=>'<span>'+d+'</span>').join('')+'</div><div class="xixu-calendar-grid">'+cells.join('')+'</div><button type="button" class="xixu-calendar-today" data-today>今天</button>';
      icons();
      if(direction){
        body.querySelector('[data-month="'+direction+'"]')?.focus({preventScroll:true});
        if(motionAllowed())body.querySelector('.xixu-calendar-grid').animate([
          {opacity:.65,transform:'translateX('+(direction*14)+'px)'},{opacity:1,transform:'none'}
        ],{duration:190,easing:smoothEase});
      }
      body.querySelectorAll('[data-month]').forEach(button=>button.addEventListener('click',()=>{shown.month+=Number(button.dataset.month);if(shown.month<0){shown.month=11;shown.year--}if(shown.month>11){shown.month=0;shown.year++}draw(Number(button.dataset.month))}));
      body.querySelectorAll('[data-date]').forEach(button=>button.addEventListener('click',()=>setControlValue(control,button.dataset.date)));
      body.querySelector('[data-today]').addEventListener('click',()=>setControlValue(control,localDay()));
    };
    panelShell(control,body);draw();
  }
  function openTimePanel(control){
    const body=document.createElement('div');body.className='xixu-time-picker';
    const pad=n=>String(n).padStart(2,'0');
    const segment=(label,max,placeholder)=>'<label class="xixu-clock-field"><span>'+label+'</span><input type="text" inputmode="numeric" autocomplete="off" maxlength="2" placeholder="'+placeholder+'" aria-label="'+label+'" data-max="'+max+'"></label>';
    body.innerHTML='<div class="xixu-clock-face">'+segment('小时',23,'时')+'<span aria-hidden="true">:</span>'+segment('分钟',59,'分')+'</div>'+
      '<div class="xixu-time-grid" aria-label="快捷分钟">'+Array.from({length:12},(_,i)=>'<button type="button" data-minute="'+i*5+'" aria-label="'+i*5+' 分">'+pad(i*5)+'</button>').join('')+'</div>'+
      '<div class="xixu-clock-actions">'+(control.required?'':'<button type="button" class="xixu-time-empty">不设置时间</button>')+'<button type="button" class="xixu-control-done">完成</button></div>';
    const [hour,minute]=body.querySelectorAll('input'),done=body.querySelector('.xixu-control-done');
    const [h='',m='']=(control.value||'').split(':');hour.value=h;minute.value=m;
    const validate=field=>/^\d{1,2}$/.test(field.value)&&Number(field.value)<=Number(field.dataset.max);
    const value=()=>pad(hour.value)+':'+pad(minute.value);
    function refresh(){
      for(const field of [hour,minute])field.setAttribute('aria-invalid',String(Boolean(field.value)&&!validate(field)));
      done.disabled=!validate(hour)||!validate(minute);
      for(const btn of body.querySelectorAll('[data-minute]'))btn.setAttribute('aria-pressed',String(validate(minute)&&Number(minute.value)===Number(btn.dataset.minute)));
    }
    for(const field of [hour,minute]){
      field.addEventListener('focus',()=>field.select());
      field.addEventListener('input',()=>{field.value=field.value.normalize('NFKC');refresh()});
      field.addEventListener('blur',()=>{if(validate(field))field.value=pad(field.value)});
      field.addEventListener('keydown',event=>{
        if(event.key!=='Enter'||event.isComposing||event.keyCode===229)return;
        event.preventDefault();
        if(field===hour&&validate(hour))minute.focus();else if(field===minute&&!done.disabled)done.click();
      });
    }
    body.addEventListener('click',event=>{
      const btn=event.target.closest('button');if(!btn)return;
      if(btn.hasAttribute('data-minute')){minute.value=pad(btn.dataset.minute);refresh()}
      else if(btn===done&&!done.disabled)setControlValue(control,value());
      else if(btn.classList.contains('xixu-time-empty'))setControlValue(control,'');
    });
    refresh();panelShell(control,body);
  }
  function enhanceNativeControls(){
    main.querySelectorAll('select,input[type="date"],input[type="time"]').forEach(control=>{
      if(control.dataset.xixuEnhanced||control.disabled||control.readOnly)return;control.dataset.xixuEnhanced='true';control.classList.add('xixu-native-control');
      const trigger=document.createElement('button');trigger.type='button';trigger.className='xixu-control-trigger '+(control.id==='tide-week-select'?'xixu-week-trigger':'');
      trigger.innerHTML='<span></span>'+icon(control.tagName==='SELECT'?'chevron-down':control.type==='date'?'calendar-days':'clock');
      trigger.querySelector('span').textContent=selectedText(control);
      trigger.setAttribute('aria-label',controlTitle(control));
      trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-expanded','false');
      trigger.addEventListener('pointerdown',event=>event.preventDefault());
      trigger.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();control.tagName==='SELECT'?openSelectPanel(control):control.type==='date'?openDatePanel(control):openTimePanel(control)});
      control.insertAdjacentElement('afterend',trigger);
    });
  }
  function enhanceSlidingGroups(){
    main.querySelectorAll('.tide-switch,.tide-daystrip').forEach((group,index)=>{
      const buttons=[...group.querySelectorAll('button')];if(!buttons.length)return;
      const selected=Math.max(0,buttons.findIndex(button=>button.getAttribute('aria-pressed')==='true'));
      const key=buttons[0].dataset.action||group.getAttribute('aria-label')||('group-'+index);
      const previous=switchPositions.has(key)?switchPositions.get(key):selected;
      let marker=group.querySelector('.xixu-switch-marker');
      if(!marker){marker=document.createElement('span');marker.className='xixu-switch-marker';marker.setAttribute('aria-hidden','true');group.prepend(marker)}
      const place=position=>{const button=buttons[position]||buttons[selected];marker.style.width=button.offsetWidth+'px';marker.style.height=button.offsetHeight+'px';marker.style.transform='translate3d('+button.offsetLeft+'px,'+button.offsetTop+'px,0)'};
      if(!marker.dataset.ready){place(previous);marker.getBoundingClientRect();marker.dataset.ready='true'}
      if(previous!==selected&&motionAllowed())requestAnimationFrame(()=>place(selected));else place(selected);
      switchPositions.set(key,selected);
    });
  }

  function slidingKey(group,index){
    const first=group.querySelector('button');
    return first?.dataset.action||group.getAttribute('aria-label')||('group-'+index);
  }
  function reuseSlidingGroups(oldView){
    if(!oldView)return;
    const oldGroups=new Map([...oldView.querySelectorAll('.tide-switch,.tide-daystrip')].map((group,index)=>[slidingKey(group,index),group]));
    [...main.querySelectorAll('.tide-switch,.tide-daystrip')].forEach((next,index)=>{
      const previous=oldGroups.get(slidingKey(next,index));if(!previous)return;
      const nextButtons=[...next.querySelectorAll('button')],previousButtons=[...previous.querySelectorAll('button')];
      if(nextButtons.length!==previousButtons.length)return;
      previousButtons.forEach((button,i)=>{const pressed=nextButtons[i].getAttribute('aria-pressed');if(pressed===null)button.removeAttribute('aria-pressed');else button.setAttribute('aria-pressed',pressed)});
      next.replaceWith(previous);
    });
  }

  function motionAllowed(){return !motionPreference.matches && typeof Element.prototype.animate==='function';}
  let pendingDelightCue=null;
  function captureMotionBox(element){
    if(!element)return null;const rect=element.getBoundingClientRect();
    return {left:rect.left,top:rect.top,width:rect.width,height:rect.height};
  }
  function queueDelightCue(type,payload={}){
    if(type==='agent-commit'&&!payload.from)payload={...payload,from:captureMotionBox(main.querySelector('.xixu-agent-action,.xixu-agent-answer'))};
    pendingDelightCue={type,payload};
  }
  function taskCountHtml(count){
    return '<span class="xixu-task-count" data-count="'+count+'"><span>'+count+'</span></span>';
  }

  function renderWithTaskCountTransition(){
    const previous=main.querySelector('.xixu-task-count')?.dataset.count;
    render();
    const counter=main.querySelector('.xixu-task-count');
    if(previous==null || !counter || !motionAllowed())return;
    const current=counter.dataset.count;
    if(previous===current)return;

    // Keep the accessible value current and roll only the digits that changed.
    let split=0;
    if(previous.length===current.length){
      while(previous[split]===current[split])split++;
    }
    const overlay=document.createElement('span');
    overlay.className='xixu-count-overlay';
    overlay.setAttribute('aria-hidden','true');
    overlay.textContent=current.slice(0,split);
    const slot=document.createElement('span');
    slot.className='xixu-count-slot';
    overlay.append(slot);
    const outgoing=document.createElement('span'),incoming=document.createElement('span');
    outgoing.textContent=previous.slice(split);
    incoming.textContent=current.slice(split);
    slot.append(outgoing,incoming);
    counter.firstElementChild.style.opacity='0';
    counter.append(overlay);
    const distance=Number(current)<Number(previous)?'65%':'-65%';
    const opposite=distance==='65%'?'-65%':'65%';
    const timing={duration:225,easing:'cubic-bezier(.22,.76,.26,1)',fill:'both'};
    const exit=outgoing.animate([{transform:'none',opacity:1},{transform:'translateY('+distance+')',opacity:0}],timing);
    const enter=incoming.animate([{transform:'translateY('+opposite+')',opacity:0},{transform:'none',opacity:1}],timing);
    Promise.allSettled([enter.finished,exit.finished]).then(()=>{
      counter.firstElementChild.style.opacity='';
      overlay.remove();
    });
  }
  function motionItem(id){
    return [...main.querySelectorAll('[data-id],[data-toggle]')].find(element=>element.dataset.id===id||element.dataset.toggle===id)||null;
  }
  function addTransientClass(element,className,duration=720){
    if(!element)return;element.classList.add(className);setTimeout(()=>element.isConnected&&element.classList.remove(className),duration);
  }
  function flyMotionReceipt(from,to,label,kind=''){
    if(!from||!to||!motionAllowed())return;
    const receipt=document.createElement('div');receipt.className='xixu-motion-receipt '+kind;receipt.textContent=label||'已保存';
    receipt.style.left=from.left+'px';receipt.style.top=from.top+'px';receipt.style.width=Math.max(92,Math.min(220,from.width))+'px';document.body.append(receipt);
    const dx=to.left+to.width/2-(from.left+Math.max(92,Math.min(220,from.width))/2),dy=to.top+to.height/2-(from.top+22);
    const animation=receipt.animate([{opacity:0,transform:'translate3d(0,8px,0) scale(.96)'},{opacity:1,offset:.18,transform:'translate3d(0,0,0) scale(1)'},{opacity:.9,offset:.7,transform:'translate3d('+(dx*.72)+'px,'+(dy*.72)+'px,0) scale(.72)'},{opacity:0,transform:'translate3d('+dx+'px,'+dy+'px,0) scale(.28)'}],{duration:620,easing:smoothEase,fill:'forwards'});
    animation.finished.then(()=>receipt.remove(),()=>receipt.remove());
  }
  function playDelightCue(){
    const cue=pendingDelightCue;pendingDelightCue=null;if(!cue||!motionAllowed())return;
    const payload=cue.payload||{};
    if(cue.type==='task-created'){
      const target=motionItem(payload.id);addTransientClass(target,'xixu-cue-insert');
      flyMotionReceipt(payload.from,captureMotionBox(target)||captureMotionBox(nav.querySelector('[data-page="'+(payload.page||'agenda')+'"]')),payload.label||'已加入日程','is-task');
    }else if(cue.type==='note-saved'){
      const target=main.querySelector('.xixu-note-card[data-id="'+payload.id+'"]');addTransientClass(target,'xixu-cue-note');
      flyMotionReceipt(payload.from,captureMotionBox(target)||captureMotionBox(nav.querySelector('[data-page="notes"]')),'已保存到笔记','is-note');
    }else if(cue.type==='delete'){
      flyMotionReceipt(payload.from,captureMotionBox(toast),payload.label||'已移除 · 可撤销','is-delete');
    }else if(cue.type==='restore'){
      addTransientClass(motionItem(payload.id)||main.querySelector('.xixu-note-card[data-id="'+payload.id+'"]'),'xixu-cue-restore');
    }else if(cue.type==='plan'){
      addTransientClass(motionItem(payload.id),'xixu-cue-snap');
    }else if(cue.type==='search'){
      const results=[...main.querySelectorAll('.xixu-search-results>button')];results.forEach((item,index)=>{item.style.setProperty('--xixu-reveal-index',index);addTransientClass(item,'xixu-cue-search',520+index*35)});
    }else if(cue.type==='agent-commit'){
      const from=captureMotionBox(main.querySelector('.xixu-agent-answer'))||payload.from,to=captureMotionBox(nav.querySelector('[data-page="'+(payload.destination||'today')+'"]'));
      addTransientClass(main.querySelector('.xixu-agent-answer'),'xixu-cue-agent');flyMotionReceipt(from,to,payload.label||'已保存','is-agent');
    }else if(cue.type==='destination'){
      const fallback=payload.page==='notes'?'.xixu-note-card':payload.page==='timetable'?'.is-rescheduled-in,.tide-grid-cell,.tide-lesson':'.tide-task,.tide-deadline-row,.xixu-home-task';
      addTransientClass(motionItem(payload.id)||main.querySelector(fallback),'xixu-cue-restore',900);
    }
  }
  function itemPositions(){
    const positions=new Map();
    main.querySelectorAll('.tide-task,.tide-deadline-row,.tide-course-card').forEach(el=>{
      const key=el.dataset.id||el.querySelector('[data-toggle]')?.dataset.toggle;
      if(key)positions.set(key,el.getBoundingClientRect());
    });
    return positions;
  }
  // An Agent reply changes one part of a conversation, not its entire page.
  // Reconcile this screen in place so the keyboard, composer and reading
  // position remain intact. Other routes keep their existing motion pipeline.
  function agentDomKey(node){
    if(node.nodeType!==1)return '';
    if(node.id)return 'id:'+node.id;
    if(node.dataset.messageId)return 'message:'+node.dataset.messageId;
    if(node.dataset.id&&node.dataset.action)return node.dataset.action+':'+node.dataset.id;
    const region=node.classList[0];
    return region?node.tagName+':'+region:'';
  }
  function patchAgentNode(current,next){
    if(current.nodeType!==next.nodeType||current.nodeName!==next.nodeName){current.replaceWith(next.cloneNode(true));return;}
    if(current.nodeType===3){if(current.nodeValue!==next.nodeValue)current.nodeValue=next.nodeValue;return;}
    if(current.nodeType!==1)return;
    for(const attribute of [...current.attributes])if(!next.hasAttribute(attribute.name))current.removeAttribute(attribute.name);
    for(const attribute of [...next.attributes])if(current.getAttribute(attribute.name)!==attribute.value)current.setAttribute(attribute.name,attribute.value);
    if(current.tagName==='TEXTAREA'){
      if(current.value!==next.value)current.value=next.value;
      current.defaultValue=next.defaultValue;
      return;
    }
    if(current.tagName==='INPUT'){
      if(current.type!=='file'&&current.value!==next.value)current.value=next.value;
      current.checked=next.checked;
      return;
    }
    const existing=[...current.childNodes],keyed=new Map();
    for(const child of existing){const key=agentDomKey(child);if(key&&!keyed.has(key))keyed.set(key,child);}
    const consumed=new Set();
    [...next.childNodes].forEach((desired,index)=>{
      const key=agentDomKey(desired),position=current.childNodes[index];
      let candidate=key?keyed.get(key):position;
      if(candidate&&(consumed.has(candidate)||candidate.nodeType!==desired.nodeType||candidate.nodeName!==desired.nodeName||agentDomKey(candidate)!==key))candidate=null;
      if(candidate){
        consumed.add(candidate);
        if(candidate!==position)current.insertBefore(candidate,position||null);
        patchAgentNode(candidate,desired);
      }else current.insertBefore(desired.cloneNode(true),position||null);
    });
    while(current.childNodes.length>next.childNodes.length)current.lastChild.remove();
    if(current.tagName==='SELECT')current.value=next.value;
  }
  function patchAgentView(oldView,html){
    const next=document.createElement('div');next.className='tide-view';next.innerHTML=html;
    const before=oldView?.querySelector('.xixu-agent-shell[data-conversation-id]'),after=next.querySelector('.xixu-agent-shell[data-conversation-id]');
    if(!before||!after||before.dataset.conversationId!==after.dataset.conversationId)return false;
    const scroller=oldView.querySelector('.xixu-agent-chat-scroll'),scrollTop=scroller?.scrollTop||0;
    const atBottom=scroller&&scroller.scrollHeight-scroller.clientHeight-scrollTop<64;
    const focus=document.activeElement,selection=focus?.tagName==='TEXTAREA'?{start:focus.selectionStart,end:focus.selectionEnd,direction:focus.selectionDirection}:null;
    patchAgentNode(oldView,next);
    if(focus?.isConnected&&selection){
      if(document.activeElement!==focus)focus.focus({preventScroll:true});
      const end=focus.value.length;focus.setSelectionRange(Math.min(selection.start,end),Math.min(selection.end,end),selection.direction);
    }
    const retainedScroller=oldView.querySelector('.xixu-agent-chat-scroll');
    if(retainedScroller)retainedScroller.scrollTop=atBottom?retainedScroller.scrollHeight:scrollTop;
    return true;
  }
  function paintMain(html) {
    const subScene=page==='agenda'?agendaMode:page==='timetable'?(tableMode==='plan'?[tableMode,planMonday].join(':'):[week,tableMode,day].join(':')):'';
    const scene=page+'|'+(panel?.kind||'')+'|'+(panel?.id||panel?.index||'')+'|'+(panel?'':subScene);
    if(html===renderedHtml && scene===renderedScene)return;
    cancelActiveSwipe();
    cancelSettlingSwipe();
    const routeChanged=scene!==renderedScene, switchingTab=renderedPage!==page&&!panel, connectedCommit=connectedSwipeCommit;
    connectedSwipeCommit=false;
    const oldView=main.firstElementChild;
    const animate=motionAllowed();
    const onCalendar=animate&&!routeChanged&&!panel&&page==='today';
    const oldSelection=onCalendar&&oldView?.querySelector('.xixu-day-selection');
    const movingDay=oldSelection&&oldSelection.parentElement.dataset.date!==selectedDay;
    const calendarLeft=movingDay?oldSelection.getBoundingClientRect().left:null;
    const previousPositions=!routeChanged&&animate&&panel?.kind!=='agent'?itemPositions():new Map();
    const hadScene=Boolean(renderedScene);
    if(switchingTab&&renderedPage)tabScroll.set(renderedPage,window.scrollY);
    viewAnimation?.cancel();viewAnimation=null;
    closeControlPanel();
    const patchedAgent=!routeChanged&&panel?.kind==='agent'&&patchAgentView(oldView,html);
    if(!patchedAgent)main.innerHTML='<div class="tide-view">'+html+'</div>';
    if(!switchingTab&&!panel)reuseSlidingGroups(oldView);
    enhanceSlidingGroups();
    enhanceNativeControls();
    requestAnimationFrame(playDelightCue);
    if(switchingTab)window.scrollTo({top:tabScroll.get(page)||0,behavior:'instant'});
    else if(panel&&routeChanged)window.scrollTo({top:0,behavior:'instant'});
    const changedChat=!routeChanged&&panel?.kind==='agent'&&!patchedAgent;
    if(animate&&hadScene&&!connectedCommit&&(switchingTab||routeChanged&&(panel||renderedPanel)||changedChat)){
      const chat=panel?.kind==='agent';
      // The chat workspace is fixed to the viewport. Move its content only so
      // the keyboard, toolbar and composer stay anchored during a transition.
      const surface=chat?main.querySelector('.xixu-agent-chat-content'):main.firstElementChild;
      const returning=renderedPanel&&(!panel||panel===renderedParent);
      const direction=switchingTab?Math.sign(swipeTabs.indexOf(page)-swipeTabs.indexOf(renderedPage)):returning?-1:1;
      const offset=switchingTab?24:16;
      const start=chat?'translate3d(0,8px,0)':'translate3d('+direction*offset+'px,0,0)';
      if(surface)viewAnimation=surface.animate([
        {opacity:chat ? 0.84 : 0.92,transform:start},{opacity:1,transform:'none'}
      ],{duration:switchingTab?slideDuration:chat?200:240,easing:smoothEase});
    } else if(!routeChanged&&previousPositions.size){
      // Only changed rows move; checking a task no longer fades the whole page.
      main.querySelectorAll('.tide-task,.tide-deadline-row,.tide-course-card').forEach(el=>{
        const key=el.dataset.id||el.querySelector('[data-toggle]')?.dataset.toggle;
        const before=previousPositions.get(key);if(!before)return;
        const after=el.getBoundingClientRect(),dy=before.top-after.top;
        if(Math.abs(dy)>1&&Math.abs(dy)<innerHeight)el.animate([{transform:'translateY('+dy+'px)'},{transform:'translateY(0)'}],{duration:230,easing:smoothEase});
      });
    }
    if(calendarLeft!==null){
      const marker=main.querySelector('.xixu-day-selection');
      const oldWeek=oldSelection.closest('.xixu-home-week').firstElementChild.dataset.date;
      if(marker&&marker.closest('.xixu-home-week').firstElementChild.dataset.date===oldWeek){
        const distance=calendarLeft-marker.getBoundingClientRect().left;
        if(Math.abs(distance)>1)marker.animate([{transform:'translateX('+distance+'px)'},{transform:'none'}],{duration:240,easing:smoothEase});
      }
    }
    renderedScene=scene;renderedPage=page;renderedHtml=html;renderedPanel=panel;renderedParent=previousPanel;
    syncBackState();
  }
  function positionNavMarker(){
    const selected=nav.querySelector('[aria-current="page"]'),marker=nav.querySelector('.xixu-nav-marker');
    if(!selected||!marker||nav.hidden)return;
    marker.style.width=selected.offsetWidth+'px';marker.style.height=selected.offsetHeight+'px';
    marker.style.transform='translate3d('+selected.offsetLeft+'px,'+selected.offsetTop+'px,0)';
  }
  function paintNav(){
    root.dataset.page=page;
    root.dataset.panel=panel?.kind||'';
    nav.dataset.current=page;
    if(!nav.querySelector('.xixu-nav-marker')){
    nav.innerHTML='<span class="xixu-nav-marker" aria-hidden="true"></span>'+[['today','今天','house'],['agenda','日程','flag'],['add','添加','plus'],['timetable','课表','calendar-days'],['notes','备忘录','notebook-pen']].map(([k,label,ico])=>'<button '+(k==='add'?'class="tide-add"':'')+' data-action="'+(k==='add'?'add':'nav')+'" data-page="'+k+'" aria-label="'+label+'">'+icon(ico)+(k==='add'?'':'<span>'+label+'</span>')+'</button>').join('');
      nav.classList.add('xixu-nav-initial');
      requestAnimationFrame(()=>nav.classList.remove('xixu-nav-initial'));
    }
    nav.hidden=Boolean(panel);
    nav.querySelectorAll('button[data-page]').forEach(button=>{
      if(button.dataset.page===page&&!panel)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
    });
    positionNavMarker();
    requestAnimationFrame(syncHyaliteGlass);
  }
  let swipeStart=null,swipeSettling=false,settlingSwipe=null,suppressSwipeClickUntil=0,wheelSwipe=0,wheelSwipeTimer=null;
  main.style.touchAction='pan-y pinch-zoom';
  function primaryPageHtml(name){
    return ({today:renderToday,agenda:renderAgenda,timetable:renderTimetable,notes:renderNotes}[name]||renderToday)();
  }
  function movePrimaryPage(direction){
    const current=swipeTabs.indexOf(page);if(current<0)return false;
    const next=current+direction;if(next<0||next>=swipeTabs.length)return false;
    suppressSwipeClickUntil=performance.now()+420;
    document.getSelection()?.removeAllRanges();
    page=swipeTabs[next];panel=null;previousPanel=null;render();return true;
  }
  function adjacentPage(state,direction){
    const current=swipeTabs.indexOf(page),target=swipeTabs[current+direction];
    if(state.previewDirection===direction&&state.preview?.isConnected)return target;
    state.preview?.remove();state.preview=null;state.previewDirection=direction;state.target=target||null;
    if(!target)return null;
    const preview=document.createElement('div');
    preview.className='tide-view xixu-adjacent-view';preview.setAttribute('aria-hidden','true');preview.inert=true;
    preview.innerHTML=primaryPageHtml(target);
    preview.style.left=state.view.offsetLeft+'px';preview.style.width=state.view.offsetWidth+'px';
    // Preview the destination at its own saved scroll position, not the source's.
    preview.style.top=(state.view.offsetTop+window.scrollY-(tabScroll.get(target)||0))+'px';
    main.appendChild(preview);state.preview=preview;icons();return target;
  }
  function syncSwipeMarker(state,progress){
    const marker=nav.querySelector('.xixu-nav-marker'),from=nav.querySelector('[data-page="'+page+'"]'),to=state.target&&nav.querySelector('[data-page="'+state.target+'"]');
    if(!marker||!from||!to)return;
    const amount=Math.max(0,Math.min(1,progress));
    if(state.markerTarget!==state.target){
      state.markerTarget=state.target;
      state.markerFrom={left:from.offsetLeft,top:from.offsetTop,width:from.offsetWidth,height:from.offsetHeight};
      state.markerTo={left:to.offsetLeft,top:to.offsetTop,width:to.offsetWidth,height:to.offsetHeight};
    }
    const a=state.markerFrom,b=state.markerTo;
    const left=a.left+(b.left-a.left)*amount,top=a.top+(b.top-a.top)*amount;
    marker.style.width=(a.width+(b.width-a.width)*amount)+'px';
    marker.style.height=(a.height+(b.height-a.height)*amount)+'px';
    marker.style.transform='translate3d('+left+'px,'+top+'px,0)';
  }
  function placeSwipe(state,rawDx){
    const direction=rawDx<0?1:-1,target=adjacentPage(state,direction);
    let dx=rawDx;if(!target)dx=rawDx*.2;
    state.dx=dx;state.direction=direction;
    state.view.style.transform='translate3d('+dx+'px,0,0)';
    if(state.preview)state.preview.style.transform='translate3d('+(direction*state.width+dx)+'px,0,0)';
    syncSwipeMarker(state,target?Math.abs(dx)/state.width:0);
  }
  function clearSwipe(state,keepMarker=false){
    if(!state)return;
    cancelAnimationFrame(state.frame);state.frame=0;
    state.animations?.forEach(animation=>animation.cancel());
    state.view.style.transform='';state.view.style.willChange='';state.preview?.remove();
    nav.classList.remove('xixu-nav-dragging');
    if(!keepMarker)positionNavMarker();
  }
  function resetSwipeArtifacts(){
    main.querySelectorAll(':scope > .xixu-adjacent-view').forEach(view=>view.remove());
    const view=main.querySelector(':scope > .tide-view:not(.xixu-adjacent-view)');
    if(view){view.style.transform='';view.style.willChange=''}
    nav.classList.remove('xixu-nav-dragging','xixu-nav-snapping');
  }
  function cancelActiveSwipe(){
    const state=swipeStart;if(!state)return;
    swipeStart=null;
    try{main.releasePointerCapture(state.id)}catch(_){}
    clearSwipe(state);
  }
  function cancelSettlingSwipe(){
    const state=settlingSwipe;if(!state)return;
    settlingSwipe=null;swipeSettling=false;
    clearSwipe(state);nav.classList.remove('xixu-nav-snapping');
  }
  function finishPageSwipe(event,cancelled=false){
    const state=swipeStart;if(!state||event.pointerId!==state.id)return;
    cancelAnimationFrame(state.frame);state.frame=0;
    if(state.axis==='horizontal'&&!cancelled)placeSwipe(state,event.clientX-state.x);
    swipeStart=null;
    try{main.releasePointerCapture(event.pointerId)}catch(_){}
    if(state.axis!=='horizontal'){clearSwipe(state);return}
    const elapsed=Math.max(1,performance.now()-state.time),velocity=Math.abs(state.dx)/elapsed;
    const commit=!cancelled&&state.target&&(Math.abs(state.dx)>=Math.max(54,state.width*.18)||(Math.abs(state.dx)>28&&velocity>.55));
    const currentTo=commit?-state.direction*state.width:0,previewTo=commit?0:state.direction*state.width;
    const duration=motionAllowed()?Math.max(170,Math.min(260,260-Math.abs(state.dx)/state.width*75)):0;
    swipeSettling=true;suppressSwipeClickUntil=performance.now()+duration+180;
    nav.classList.remove('xixu-nav-dragging');nav.classList.add('xixu-nav-snapping');syncSwipeMarker(state,commit?1:0);
    const animations=[state.view.animate([{transform:'translate3d('+state.dx+'px,0,0)'},{transform:'translate3d('+currentTo+'px,0,0)'}],{duration,easing:smoothEase,fill:'forwards'})];
    if(state.preview)animations.push(state.preview.animate([{transform:'translate3d('+(state.direction*state.width+state.dx)+'px,0,0)'},{transform:'translate3d('+previewTo+'px,0,0)'}],{duration,easing:smoothEase,fill:'forwards'}));
    state.animations=animations;settlingSwipe=state;
    Promise.allSettled(animations.map(animation=>animation.finished)).then(()=>{
      if(settlingSwipe!==state)return;
      settlingSwipe=null;
      clearSwipe(state,true);nav.classList.remove('xixu-nav-snapping');swipeSettling=false;
      if(commit){connectedSwipeCommit=true;page=state.target;panel=null;previousPanel=null;render()}else positionNavMarker();
    });
  }
  main.addEventListener('pointerdown',event=>{
    if(!event.isPrimary){cancelActiveSwipe();return}
    if(!event.isPrimary||event.button>0||panel||controlPanel||swipeSettling)return;
    if(event.target.closest('input,textarea,select,[contenteditable="true"]'))return;
    if(swipeStart)cancelActiveSwipe();
    resetSwipeArtifacts();
    const view=main.querySelector(':scope > .tide-view:not(.xixu-adjacent-view)');if(!view)return;
    swipeStart={id:event.pointerId,x:event.clientX,y:event.clientY,lastX:event.clientX,time:performance.now(),axis:'',view,width:view.getBoundingClientRect().width,dx:0,direction:0,target:null,preview:null,previewDirection:0};
  },{passive:true});
  main.addEventListener('pointermove',event=>{
    const state=swipeStart;if(!state||event.pointerId!==state.id)return;
    const dx=event.clientX-state.x,dy=event.clientY-state.y;state.lastX=event.clientX;
    if(!state.axis&&Math.max(Math.abs(dx),Math.abs(dy))>8){state.axis=Math.abs(dx)>Math.abs(dy)*1.12?'horizontal':'vertical';if(state.axis==='horizontal'){viewAnimation?.cancel();viewAnimation=null;try{main.setPointerCapture(event.pointerId)}catch(_){}}}
    if(state.axis!=='horizontal')return;
    event.preventDefault();document.getSelection()?.removeAllRanges();suppressSwipeClickUntil=performance.now()+420;
    state.view.style.willChange='transform';nav.classList.add('xixu-nav-dragging');
    if(!state.frame)state.frame=requestAnimationFrame(()=>{state.frame=0;if(swipeStart===state)placeSwipe(state,state.lastX-state.x)});
  },{passive:false});
  main.addEventListener('pointercancel',event=>finishPageSwipe(event,true));
  main.addEventListener('pointerup',event=>finishPageSwipe(event,false));
  // Touch starts with implicit capture on the card. Its bubbling loss event
  // during transfer to main is not a cancellation of our swipe capture.
  main.addEventListener('lostpointercapture',event=>{if(event.target===main)finishPageSwipe(event,true)});
  window.addEventListener('blur',()=>{cancelActiveSwipe();cancelSettlingSwipe()});
  window.addEventListener('resize',()=>{cancelActiveSwipe();cancelSettlingSwipe()});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelActiveSwipe();cancelSettlingSwipe()}});
  nav.addEventListener('click',event=>{const button=event.target.closest('button');if(button)tactile(button.classList.contains('tide-add')?11:6)});
  main.addEventListener('change',event=>{if(event.target.matches('[data-toggle]')&&event.target.checked)tactile([7,24,9])});
  main.addEventListener('wheel',event=>{
    if(panel||controlPanel)return;
    const dx=Math.abs(event.deltaX)>Math.abs(event.deltaY)*1.15?event.deltaX:event.shiftKey?event.deltaY:0;
    if(!dx)return;
    event.preventDefault();wheelSwipe+=dx;
    clearTimeout(wheelSwipeTimer);wheelSwipeTimer=setTimeout(()=>{wheelSwipe=0},180);
    if(Math.abs(wheelSwipe)>=70){const direction=wheelSwipe>0?1:-1;wheelSwipe=0;movePrimaryPage(direction)}
  },{passive:false});
  root.addEventListener('click',event=>{
    if(main.contains(event.target)&&performance.now()<suppressSwipeClickUntil){event.preventDefault();event.stopImmediatePropagation();}
  },true);
  const navResize = new ResizeObserver(positionNavMarker);navResize.observe(nav);
  motionPreference.addEventListener('change',()=>{
    if(motionPreference.matches){viewAnimation?.cancel();root.getAnimations({subtree:true}).forEach(a=>a.cancel());}
  });
