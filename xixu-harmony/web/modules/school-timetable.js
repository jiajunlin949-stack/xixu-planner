  const schoolSlotKey=l=>JSON.stringify([l.day,lessonPeriodNumbers(l),l.room.trim()]);
  const schoolGroupKey=(name,w)=>JSON.stringify([name,w]);
  const schoolSlotList=slots=>JSON.stringify([...slots.keys()].sort());
  const schoolDate=(term,w,day)=>addDays(term,(w-1)*7+day);
  function schoolRetainKnownRooms(g){
    for(const [key,row] of g.incoming){
      if(row.room!=='教室待确认')continue;
      const matches=[...g.local.values()].filter(l=>l.day===row.day&&l.room!==row.room&&String(lessonPeriodNumbers(l))===String(lessonPeriodNumbers(row)));
      if(matches.length!==1)continue;
      const retained={...row,room:matches[0].room};
      g.incoming.delete(key);g.incoming.set(schoolSlotKey(retained),retained);
    }
  }
  function schoolPlan(data){
    const state=agentPreferences.schoolTimetable,tracked=state?.term===data.termStart?state:null;
    const ids=new Map(tracked?.courses||[]),names=new Map(data.courses.map(c=>[c.id,c.name.trim()]));
    const localNames=new Map([...ids].map(([name,id])=>[id,name]));
    const groups=new Map();
    function group(name,w){
      const key=schoolGroupKey(name,w);
      if(!groups.has(key))groups.set(key,{key,name,w,local:new Map(),incoming:new Map(),protected:false});
      return groups.get(key);
    }
    const previous=new Map(tracked?.weeks||[]);
    for(const key of previous.keys()){const [name,w]=JSON.parse(key);group(name,w)}
    for(const row of data.lessons)for(const w of row.weeks)group(names.get(row.course),w).incoming.set(schoolSlotKey(row),row);
    for(const c of courses)if(!ids.has(c.name)&&!localNames.has(c.id))ids.set(c.name,c.id);
    for(const row of lessons){
      const name=localNames.get(row.course)||course(row.course)?.name;
      for(const w of row.weeks){
        const g=groups.get(schoolGroupKey(name,w));if(!g)continue;
        const date=schoolDate(data.termStart,w,row.day);
        if(row.dateOverride||row.cancelledDates?.includes(date))g.protected=true;
        if(lessonOnDate(row,date)?.isRescheduledOut)continue;
        g.local.set(schoolSlotKey(row),row);
      }
    }
    for(const g of groups.values())schoolRetainKnownRooms(g);
    // A teacher may have moved a single class across weeks. A third destination
    // in the file needs review as one change, otherwise both meetings appear.
    const unresolvedMoves=new Set();
    for(const row of lessons){
      if(!row.dateOverride||!row.rescheduledFrom)continue;
      const name=localNames.get(row.course)||course(row.course)?.name;
      const sourceWeek=weekOfDate(row.rescheduledFrom.date),targetWeek=weekOfDate(row.dateOverride);
      const source=groups.get(schoolGroupKey(name,sourceWeek)),target=groups.get(schoolGroupKey(name,targetWeek));
      if(source&&previous.has(source.key)&&schoolSlotList(source.incoming)!==previous.get(source.key)&&!target?.incoming.has(schoolSlotKey(row)))unresolvedMoves.add(name);
    }
    const changes=[];
    for(const g of groups.values()){
      g.value=schoolSlotList(g.incoming);
      const current=schoolSlotList(g.local),prior=previous.get(g.key);
      if(g.value===current){previous.set(g.key,g.value);continue}
      if(g.value===prior&&!g.protected)continue; // A personal edit survives an unchanged school file.
      if(unresolvedMoves.has(g.name))g.protected=true;
      g.conflict=g.protected||(prior===undefined?g.local.size>0:current!==prior);
      g.selected=!g.conflict&&g.incoming.size>0; // Missing rows need explicit acceptance.
      changes.push(g);
    }
    return {ids,previous,changes};
  }
  function schoolDescribe(slots){
    return [...slots.values()].map(row=>shortWeekdays[row.day]+' '+compactRange(lessonPeriodNumbers(row))+' 节 · '+row.room).join('；')||'无排课';
  }
  function schoolImpacts(g,term){
    const titles=new Set();
    for(const [key,row] of g.incoming){
      if(g.local.has(key))continue;
      const from=lessonStart(row),to=lessonEnd(row);
      if(!assistantClock(from)||!assistantClock(to))continue;
      const date=schoolDate(term,g.w,row.day);
      const personal=assistantSchedule({date,start_time:from,end_time:to}).conflicts;
      for(const item of personal)if(item.label!==g.name)titles.add(item.label+(item.estimated?'（时长估算）':''));
    }
    return [...titles];
  }
  function schoolPreview(draft){
    const {changes}=draft.plan;
    let html='<div class="tide-section"><h2>核对课表变化</h2></div><p>'+esc(draft.filename)+' · '+draft.data.courses.length+' 门课 · 学期首周 '+esc(draft.data.termStart)+'</p>';
    if(!changes.length)html+='<p>没有需要应用的排课变化。可以确认本次核对时间。</p>';
    for(const [i,g] of changes.entries()){
      const impacts=schoolImpacts(g,draft.data.termStart);
      const tag=g.protected?'保留临时调课':g.conflict?'与本机排课不同':!g.incoming.size?'文件中已缺少':g.local.size?'排课变化':'新增排课';
      html+='<section class="tide-surface"><label class="xixu-check-line"><input type="checkbox" data-school-index="'+i+'" '+(g.protected?'disabled':g.selected?'checked':'')+'><strong>'+esc(g.name)+' · 第 '+g.w+' 周</strong></label><p>'+esc(tag)+'</p><p>本机 · '+esc(schoolDescribe(g.local))+'</p><p>教务文件 · '+esc(schoolDescribe(g.incoming))+'</p>'+(impacts.length?'<p>时间重叠 · '+esc(impacts.join('、'))+'</p>':'')+'</section>';
    }
    return html+'<button class="tide-primary tide-full" data-action="school-apply">确认核对并保存</button>';
  }
  function renderSchool(){
    const stamp=agentPreferences.schoolTimetable?.checkedAt;
    return top('深圳技术大学课表更新')+'<div class="tide-surface"><p>在学校官网打开本学期个人课表，选择导出的文件，在本机核对变化。</p><button class="tide-secondary" data-action="agent-web-source" data-url="https://jwxt.sztu.edu.cn/">打开学校教务系统</button>'+
      (stamp?'<p>上次文件核对 · '+esc(new Date(stamp).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}))+'</p>':'')+'</div><label class="tide-field">本次课表所属学期的首周周一<input id="school-term" type="date" value="'+esc(panel.term||TERM_MONDAY)+'" '+(lessons.length?'readonly':'')+'></label><label class="tide-field">选择完整个人课表（PDF 或 Excel）<input id="school-file" type="file" accept=".pdf,.xls,.xlsx"></label><div id="school-review" aria-live="polite">'+(panel.draft?schoolPreview(panel.draft):'')+'</div>';
  }
  function schoolUpdateAnswer(){
    const state=agentPreferences.schoolTimetable;
    const checked=state?.checkedAt?new Date(state.checkedAt).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'';
    let answer=checked?'最近一次课表文件核对：'+checked+'。':'还没有核对过学校文件。可以在「设置 → 课表设置 → 深圳技术大学课表更新」选择个人课表。';
    if(checked){
      const report=state.report;
      if(report)answer+='\n这次应用 '+report.applied+' 项周排课变化，保留 '+report.skipped+' 项差异。'+(report.lines.length?'\n'+report.lines.join('\n'):'')+(report.applied>report.lines.length?'\n这里只列出前 '+report.lines.length+' 项。':'');
    }
    return {answer,refs:[],action:{type:'none'},source:'local',tool:'get_schedule'};
  }
  function schoolApply(draft){
    const {data,plan}=draft;
    const keepWeeks=new Map(),added=[],stagedCourses=[];
    const report={applied:0,skipped:0,lines:[]};
    for(const g of plan.changes){
      if(!g.selected||g.protected){report.skipped++;continue}
      report.applied++;
      if(report.lines.length<20){
        const impacts=schoolImpacts(g,data.termStart);
        report.lines.push(g.name+' · 第 '+g.w+' 周：'+schoolDescribe(g.local)+' → '+schoolDescribe(g.incoming)+(impacts.length?'。核对时段重叠：'+impacts.join('、'):''));
      }
      let id=plan.ids.get(g.name);
      if(!id||!courses.some(c=>c.id===id)&&!stagedCourses.some(c=>c.id===id)){
        id=uid();plan.ids.set(g.name,id);stagedCourses.push({id,name:g.name,short:g.name,mark:g.name.slice(0,1),source:'school',image:null});
      }
      for(const row of lessons){
        if(row.course!==id||!row.weeks.includes(g.w)||g.incoming.has(schoolSlotKey(row)))continue;
        if(!keepWeeks.has(row))keepWeeks.set(row,new Set(row.weeks));
        keepWeeks.get(row).delete(g.w);
      }
      for(const [key,row] of g.incoming){
        if(g.local.has(key))continue;
        let target=added.find(item=>item.course===id&&schoolSlotKey(item)===key);
        if(!target){target={id:uid(),course:id,day:row.day,block:row.block,period:row.period,room:row.room,spans:row.spans,end:row.end,weeks:[]};added.push(target)}
        target.weeks.push(g.w);
      }
      plan.previous.set(g.key,g.value);
    }
    const revised=lessons.flatMap(row=>{
      if(!keepWeeks.has(row))return [row];
      const weeks=[...keepWeeks.get(row)];return weeks.length?[{...row,weeks,rule:'第 '+compactRange(weeks)+' 周'}]:[];
    });
    for(const row of added){row.weeks.sort((a,b)=>a-b);row.rule='第 '+compactRange(row.weeks)+' 周';revised.push(row)}
    if(courses.length+stagedCourses.length>300||revised.length>3000)throw Error('课表超过当前容量，本次更新未保存。');
    const before={courses:courses.slice(),lessons:lessons.slice(),term:TERM_MONDAY,state:agentPreferences.schoolTimetable};
    const usedNames=new Set(data.courses.map(c=>c.name.trim()));
    for(const [key,value] of plan.previous){if(value==='[]')plan.previous.delete(key);else usedNames.add(JSON.parse(key)[0])}
    courses.push(...stagedCourses);lessons.splice(0,lessons.length,...revised);TERM_MONDAY=data.termStart;
    agentPreferences.schoolTimetable={term:data.termStart,checkedAt:new Date().toISOString(),report,courses:[...plan.ids].filter(([name])=>usedNames.has(name)),weeks:[...plan.previous]};
    if(!persist()){
      courses.splice(0,courses.length,...before.courses);lessons.splice(0,lessons.length,...before.lessons);TERM_MONDAY=before.term;
      if(before.state)agentPreferences.schoolTimetable=before.state;else delete agentPreferences.schoolTimetable;
      throw Error('无法保存，本机课表已恢复。请重新核对。');
    }
  }
  root.addEventListener('change',async event=>{
    if(panel?.kind!=='school')return;
    if(event.target.id==='school-term'){
      panel.term=event.target.value;delete panel.draft;delete panel.readToken;render(false);return;
    }
    if(event.target.matches('[data-school-index]')){
      const g=panel.draft?.plan.changes[Number(event.target.dataset.schoolIndex)];
      if(g&&!g.protected)g.selected=event.target.checked;
      return;
    }
    if(event.target.id!=='school-file')return;
    const file=event.target.files?.[0];if(!file)return;
    const owner=panel,token=Symbol(),box=main.querySelector('#school-review');
    const term=main.querySelector('#school-term').value;
    owner.readToken=token;delete owner.draft;event.target.value='';box.textContent='正在读取课表…';
    try{
      if(!validCalendarDate(term)||new Date(term+'T12:00:00Z').getUTCDay()!==1)throw Error('请填写学期首周的周一日期。');
      if(!/\.(pdf|xlsx?)$/i.test(file.name))throw Error('请选择 PDF 或 Excel 课表。');
      const data=await readTimetableFile(file,box);
      if(panel!==owner||owner.readToken!==token)return;
      if(!data.lessons.length)throw Error('文件中没有识别到排课，请选择完整的个人课表。');
      if(lessons.length&&TERM_MONDAY!==term)throw Error('本机学期已变化，请重新打开本页。');
      data.termStart=term;
      owner.draft={data,filename:file.name,plan:schoolPlan(data),version:schoolVersion()};
      render(false);
    }catch(error){if(panel===owner&&owner.readToken===token){delete owner.draft;main.querySelector('#school-review').textContent=error.message}}
  });
  function schoolVersion(){
    return JSON.stringify([TERM_MONDAY,scheduleSettings,courses.map(c=>[c.id,c.name]),lessons,agentPreferences.schoolTimetable,tasks.map(t=>[t.title,t.date,t.time,t.done,t.type,t.durationMinutes,t.sessions])]);
  }
  root.addEventListener('click',event=>{
    if(!event.target.closest('[data-action="school-apply"]')||panel?.kind!=='school'||!panel.draft)return;
    const draft=panel.draft;
    if(draft.version!==schoolVersion()){
      delete panel.draft;render(false);notify('课表或日程刚刚发生变化，请重新选择文件核对。');return;
    }
    try{schoolApply(draft);delete panel.draft;render(false);notify('已保存本次课表核对')}
    catch(error){delete panel.draft;render(false);notify(error.message)}
  });
