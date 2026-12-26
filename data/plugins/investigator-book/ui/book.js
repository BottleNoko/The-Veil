(()=>{
const icons={
 book:'M5 20V5Q5 3 7 3H19V21H7Q3 20 7 17H19M9 3V17M13 7H16',
 up:'M5 15L12 8L19 15',close:'M6 6L18 18M18 6L6 18',
 search:'M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10M15 15L21 21',
 pin:'M8 3H16L15 10L19 15H5L9 10ZM12 15V22',
 edit:'M4 16L16 4L20 8L8 20H4ZM13 7L17 11',
 lock:'M5 10H19V21H5ZM8 10V7A4 4 0 0 1 16 7V10M12 14V17',
 bag:'M5 10Q5 6 10 6H14Q19 6 19 10V21H5ZM9 6V3H15V6M8 20V13H16V20',
 trash:'M3 6H21M9 6V3H15V6M6 6L7 21H17L18 6M10 10V17M14 10V17'
};
const icon=k=>'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+icons[k]+'"/></svg>';
const button=(k,title)=>'<button type="button" title="'+title+'" aria-label="'+title+'">'+icon(k)+'</button>';
function mountBook(){
 const root=document.createElement('div'), ac=new AbortController();
 root.id='ivbook';root.hidden=true;
 root.innerHTML=`<div class="iv-leaf"><button class="iv-tab" aria-expanded="false">${icon('book')}调查员手册${icon('up')}</button>
 <section class="iv-pane" inert><div class="iv-top"><strong>调查员笔记</strong><small class="iv-cloud"></small>${button('search','搜索')}${button('pin','固定手册')}${button('close','收起')}</div>
 <div class="iv-tabs"></div><input hidden class="iv-search" type="search" placeholder="搜索当前分类">
 <div class="iv-list"></div><div class="iv-editor"><textarea placeholder="快速记一笔…" aria-label="快速记录"></textarea>
 <div class="iv-bar"><span></span><button class="iv-spacer">取消</button><button class="iv-save">记下</button></div></div>
 <div class="iv-foot">${icon('lock')}<span>仅自己可见</span><button class="iv-history">历史手册</button><button hidden>摘录选中内容</button></div></section></div>`;
 document.body.append(root);
 const $=s=>root.querySelector(s),tab=$('.iv-tab'),pane=$('section'),list=$('.iv-list'),input=$('textarea'),search=$('input'),save=$('.iv-save'),cancel=$('.iv-spacer'),clip=$('.iv-foot button:last-child'),status=$('.iv-bar span');
 const [find,fix,fold]=root.querySelectorAll('.iv-top button');
 const labels={profile:'角色',health:'状态',items:'道具',clues:'证据',notes:'笔记',shared:'共享'},states=['待调查','已确认','存疑'];
 let key,data,card,mode='notes',locked=false,selection,delay,anchor,temporary=false;
 const paper=r=>String(r.id).startsWith('paper-');
 const cache=new Map(),prefix='veil.iv.2:',empty=()=>({notes:[],clues:[],drafts:{}});
 function same(a,b){
  if(a===b)return true;
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
  const keys=Object.keys(a).filter(k=>a[k]!==undefined);
  return keys.length===Object.keys(b).filter(k=>b[k]!==undefined).length&&keys.every(k=>Object.hasOwn(b,k)&&same(a[k],b[k]))
 }
 const uid=()=>String(window.currentUser?.user_id);
 const newId=()=>crypto.randomUUID?.()||String(Date.now())+'-'+Math.random();
 let active,intelScope;
 function local(s){
  try{localStorage.setItem(s.key,JSON.stringify({base:s.base,doc:s.doc}));s.failed=false}catch{s.failed=true}
  if(s===active){temporary=s.failed;hint()}
 }
 function mark(s,text){
  s.state=text;
  if(s===active)$('.iv-cloud').textContent=text
 }
 async function api(s,path,body){
  if(uid()!==s.user)throw Error('账号已切换');
  const headers={'X-Book-User':s.user,'X-CSRF-Token':window.currentUser?.csrf_token||''};
  if(body)headers['Content-Type']='application/json';
  const res=await fetch('/api/plugins/investigator-book/'+path,{headers,cache:'no-store',signal:ac.signal,
    method:body?'POST':'GET',body:body?JSON.stringify(body):undefined});
  if(!res.ok)throw Error(String(res.status));
  return res.json()
 }
 // Merge by record, comparing each side with the last acknowledged server copy.
 function merge(base,mine,theirs){
  const out=empty();
  for(const k of ['notes','clues']){
   const [b,l,r]=[base,mine,theirs].map(doc=>new Map(doc[k].map(x=>[x.id,x])));
   for(const id of new Set([...l.keys(),...r.keys()])){
    const old=b.get(id),a=l.get(id),z=r.get(id);
    if(!same(a,old)&&!same(z,old)&&!same(a,z)){
     if(a&&z)out[k].push({...a,id:newId(),text:'【并行修改副本】'+a.text});
     out[k].push(z||a);
    }else{
     const value=same(a,old)?z:a;
     if(value)out[k].push(value)
    }
   }
   const a=mine.drafts[k],z=theirs.drafts[k],old=base.drafts[k];
   if(a&&z&&!same(a,z)&&!same(a,old)&&!same(z,old)){
    out[k].unshift({...z,id:newId(),time:'草稿副本',status:states[0]})
   }
   const draft=same(a,old)?z:same(z,old)?a:a||z;
   if(draft)out.drafts[k]=draft;
   out[k].sort((a,b)=>parseInt(b.id,10)-parseInt(a.id,10))
  }
  return out
 }
 function schedule(s,ms=500){
  clearTimeout(s.timer);s.timer=setTimeout(()=>flush(s),ms)
 }
 async function flush(s,action){
  if(!s||ac.signal.aborted||uid()!==s.user)return;
  if(s.busy){if(action)s.queued=action;else schedule(s,700);return}
  const scope=intelScope;
  s.busy=true;
  try{
   const remote=await api(s,s.url);
   if(ac.signal.aborted||s.user!==uid())return;
   if(s===active&&scope!==intelScope){schedule(s,0);return}
   const before=s.doc;
   if(!same(s.base,remote.doc)){
    s.doc=merge(s.base,s.doc,remote.doc);s.base=JSON.parse(JSON.stringify(remote.doc));
    if(s===active)data=s.doc;
    local(s)
   }
   const statusChanged=!same(s.personal,remote.personal);
   s.personal=remote.personal;
   if(statusChanged&&s===active)updateBadge();
   // Keep sealed observations out of the local note cache and historical snapshots.
   const intel=s===active?remote.private_intel||[]:[];
   const changed=(statusChanged&&['profile','health'].includes(mode))||!same(remote.shared,s.shared)||!same(s.intel,intel)
    ||!same(remote.handouts||[],s.handouts)||!same(remote.discoveries||[],s.discoveries);
   s.intel=intel;
   s.discoveries=remote.discoveries||[];
   s.handouts=remote.handouts||[];
   s.shared=s===active?remote.shared:[];
   if(s===active&&(before!==s.doc||changed)){
    if(['notes','clues'].includes(mode)&&!same(before.drafts[mode],s.doc.drafts[mode]))loadEditor();
    draw()
   }
   let rev=remote.rev;
   if(!same(s.doc,s.base)){
    const doc=JSON.parse(JSON.stringify(s.doc));
    const saved=await api(s,s.url,{op:'save',rev,doc});
    rev=saved.rev;s.base=saved.doc;local(s)
   }
   if(action&&s===active&&scope===intelScope){
    const res=await api(s,s.url,{...action,rev});
    if(active===s&&scope===intelScope){s.shared=res.shared;mode='shared';search.value='';draw()}
   }
   const dirty=!same(s.doc,s.base);
   mark(s,dirty?'待同步':'云端已同步');
   if(dirty)schedule(s)
  }catch(e){
   if(ac.signal.aborted)return;
   if(['403','401'].includes(e.message)){s.intel=[];s.personal=null;s.handouts=[];s.discoveries=[];s.shared=[];if(active===s)draw()}
   mark(s,e.message==='403'?'暂无权限':e.message==='401'?'请重新登录':e.message==='413'?'内容过大，未同步':e.message==='400'?'格式异常，未同步':'待同步');
   if(action)alert('操作未确认，请检查共享列表后重试。');
   if(e.message==='409')schedule(s,350)
  }finally{
   s.busy=false;
   if(s.queued){const action=s.queued;s.queued=null;if(s===active)flush(s,action)}
  }
 }
 function openState(k){
  if(cache.has(k))return cache.get(k);
  const [user,room,character]=JSON.parse(k.slice(prefix.length));
  const s={key:k,user,handouts:[],shared:[],base:empty(),doc:empty(),state:'同步中',url:'book/'+encodeURIComponent(room)+'?card='+encodeURIComponent(character)};
  try{
   const stored=localStorage.getItem(k);
   if(stored){const obj=JSON.parse(stored);s.doc=obj.doc;s.base=obj.base}
   else s.doc=JSON.parse(localStorage.getItem(k.replace(prefix,'veil.iv.1:')))||empty()
  }catch{s.failed=true}
  cache.set(k,s);return s
 }
 function persist(){
  if(!active)return;
  local(active);mark(active,'待同步');schedule(active)
 }
 function retry(){
  for(const s of cache.values())if(s.user===uid()&&(s===active||!same(s.doc,s.base)))flush(s)
 }
 function migrate(){
  try{
   for(const k of Object.keys(localStorage)){
    if(!k.startsWith('veil.iv.1:')&&!k.startsWith(prefix))continue;
    if(JSON.parse(k.slice(prefix.length))[0]!==uid())continue;
    const s=openState(prefix+k.slice(prefix.length));
    if(s!==active&&!same(s.doc,s.base))schedule(s,900)
   }
  }catch{}
 }
 const clock=setInterval(()=>{if(!document.hidden)retry()},12000);
 window.addEventListener('online',retry,{signal:ac.signal});
 window.addEventListener('focus',retry,{signal:ac.signal});
 $('.iv-history').onclick=async()=>{
  const s=active;pin(true);
  try{
   const books=await api(s,'history');
   if(s!==active)return;
   mode='history';draw();
   list.replaceChildren();
   if(!books.length)add(list,'div','暂无已保存的手册','iv-empty');
   for(const book of books){
    const row=add(list,'article','');
    add(row,'button',book.title).onclick=async()=>{
     try{
      const {doc}=await api(s,'book/'+encodeURIComponent(book.room)+'?card='+encodeURIComponent(book.card));
      if(active!==s||mode!=='history')return;
      list.replaceChildren();add(list,'b',book.title);
      for(const k of ['notes','clues'])for(const entry of doc[k]){
       const art=add(list,'article','');add(art,'header',(paper(entry)?'资料 · '+entry.ref:labels[k])+' · '+entry.time);add(art,'p',entry.text)
      }
     }catch{alert('读取失败，请稍后重试。')}
    }
   }
  }catch{alert('暂时无法读取云端手册。')}
 };
 function hint(){
  save.disabled=!input.value.trim();cancel.hidden=!input.value&&!data.drafts[mode]?.id;
  status.textContent=temporary?'本机缓存失败':data.drafts[mode]?.id?'正在编辑':input.value?'草稿已保存':'⌘ / Ctrl + Enter';
 }
 function pin(v){locked=v;fix.classList.toggle('on',v);fix.setAttribute('aria-pressed',v);fix.title=v?'取消固定':'固定手册'}
 function show(v){
  clearTimeout(delay);
  if(!v){
   pin(false);if(pane.contains(document.activeElement))document.activeElement.blur();
   list.querySelectorAll('details[open][data-intel]').forEach(d=>{d.open=false})
  }
  if(v&&active&&!active.busy)flush(active);root.classList.toggle('iv-open',v);tab.setAttribute('aria-expanded',v);pane.inert=!v;
 }
 function add(parent,tag,text,cls=''){
  const el=document.createElement(tag);el.className=cls;el.textContent=text;parent.append(el);return el
 }
 function actions(article,row){
  const room=window.currentRoom;
  if(!room||room.archived||room.ai_kp_enabled===false||!card?.id||!row?.name)return;
  const weapon=card.weapons?.includes(row),max=weapon?1:Number(row.quantity??1);
  const others=(room.members||[]).filter(m=>m.is_active!==false&&m.status!=='removed'&&m.character_card?.id&&
    m.character_card.id!==card.id&&String(m.user_id)!==uid()&&/^\d+$/.test(String(m.user_id)));
  const controls=add(article,'div','','iv-controls'),box=add(article,'div','','iv-request');
  box.hidden=true;
  for(const action of (weapon?['使用','转交']:['使用','消耗','转交'])){
   const b=add(controls,'button',action);
   b.onclick=()=>{
    pin(true);
    if(!box.hidden&&box.dataset.action===action){box.hidden=true;return}
    box.dataset.action=action;box.replaceChildren();box.hidden=false;
    const transfer=action==='转交';
    if(transfer&&!others.length){add(box,'span','暂无其他已绑定角色卡的队友。');return}
    const target=add(box,'select','');target.hidden=!transfer;target.setAttribute('aria-label','接收人');
    add(target,'option','选择接收人').value='';
    others.forEach((m,i)=>{add(target,'option',m.character_card.name+' · '+(m.username||m.user_id)).value=String(i)});
    const line=add(box,'label',action==='使用'?'使用后数量不变':'数量 ');
    const amount=add(line,'input','');amount.type='number';amount.min='1';amount.max=String(max);amount.value='1';amount.hidden=action==='使用';amount.disabled=weapon;
    const note=add(box,'input','');note.type='text';note.maxLength=160;note.placeholder='用途或行动描述（可选）';
    const submit=add(box,'button','发到房间，请 KP 裁定');
    submit.onclick=()=>{
     const n=amount.valueAsNumber,to=others[Number(target.value)];
     if(transfer&&!target.value){target.focus();return}
     if(!Number.isInteger(n)||n<1||n>max){alert('请填写背包范围内的整数数量。');return}
     const field=document.querySelector('#chatInput'),send=document.querySelector('#sendButton');
     if(!field||field.disabled||!send||send.disabled||window.currentRoom?.id!==room.id){alert('请等待当前回合结束。');return}
     if(field.value.trim()){alert('聊天框里还有草稿，请先处理后再提交。');return}
     if([row.name,...(transfer?[to.character_card.name]:[])].some(v=>!v||/[「」\r\n]/.test(v)||v.length>100)){alert('名称包含特殊符号或过长，请先调整名称。');return}
     field.value='【背包】'+action+(weapon?'武器':'物品')+'「'+row.name+'」×'+n+(transfer?' 给「'+to.character_card.name+'」#'+to.user_id:'')+(note.value.trim()?'，'+note.value.trim():'');
     field.dispatchEvent(new Event('input',{bubbles:true}));field.dataset.forceTarget='kp';
     submit.disabled=true;show(false);send.click();delete field.dataset.forceTarget;box.hidden=true
    };
   }
  }
 }
 function self(){
  return window.currentRoom?.members?.find(m=>String(m.user_id)===uid()&&m.status!=='removed'&&m.is_active!==false)
 }
 function vitals(){
  const s=active?.personal?.state||self()?.character_state||{},a=card?.attributes||{},flags=card?.status||{};
  const meters=[
   ['生命','HP',s.current_hp??card?.currentHp,s.max_hp??card?.maxHp,'#a34633'],
   ['理智','SAN',s.current_san??card?.currentSan,s.max_san??card?.maxSan,'#315e62'],
   ['魔法','MP',s.current_mp??card?.currentMp,s.max_mp??card?.maxMp??card?.magicPoints,'#536589'],
   ['幸运','LUC',s.current_luck??a.LUC,null,'#97702d']
  ];
  const alerts=[];
  for(const [k,f,name] of [
   ['dead','dead','死亡'],['dying','dying','濒死'],['unconscious','unconscious','昏迷'],
   ['major_wound','majorWound','重伤'],['poisoned','poisoned','中毒'],
   ['temporary_insanity','temporaryInsanity','临时疯狂'],['indefinite_insanity','indefiniteInsanity','不定期疯狂'],
   ['permanent_insanity','permanentInsanity','永久疯狂']
  ])if(s[k]??flags[f])alerts.push(name);
  const hp=meters[0];
  if(hp[2]!=null&&hp[2]<hp[3]&&!alerts.includes('死亡'))alerts.push('损失 '+(hp[3]-hp[2])+' 点生命');
  return {meters,alerts,armor:s.armor??card?.armor}
 }
 function roll(skill,roomId,cardId){
  const m=self(),room=window.currentRoom,field=document.querySelector('#chatInput'),send=document.querySelector('#sendButton');
  if(room?.id!==roomId||!m||m.character_card?.id!==cardId||room.archived||m.control_mode==='ai'||uid()!==active?.user)return;
  if(!field||!send||field.disabled||send.disabled||!window.toolManager){alert('请等待当前回合结束或检定工具就绪。');return}
  if(field.value.trim()){alert('聊天框中还有草稿，请先处理后再检定。');return}
  const token=[skill.name,skill.id,skill.skillKey].find(v=>v&&!/\s/.test(v)&&
   m.character_card.skills.find(x=>[x.name,x.id,x.skillKey].some(n=>n&&String(n).toLowerCase()===String(v).toLowerCase()))===skill);
  if(!token||!m.username||/\s/.test(m.username)){alert('无法唯一匹配这项技能，请使用房间检定工具。');return}
  field.value='/check '+m.username+' '+token;
  field.dispatchEvent(new Event('input',{bubbles:true}));send.click()
 }
 function renderSheet(q,health){
  if(!card?.id){add(list,'div','在房间成员中绑定角色卡后，即可在这里查看。','iv-empty');return}
  const room=window.currentRoom,att=card.attributes||{},profile={...active?.personal?.profile,...card};
  profile.background={...active?.personal?.profile?.background,...card.background};
  function group(title,open=true){
   const box=add(list,'details','','iv-group');box.open=open;
   add(box,'summary',title);return box
  }
  function pairs(box,rows){
   for(const [label,value] of rows)if(value!=null&&String(value).trim()){
    const line=add(box,'div','','iv-pair');add(line,'span',label);add(line,'div',value)
   }
  }
  if(!q){
   const head=add(list,'div','','iv-person');
   add(head,'b',card.name||'调查员');add(head,'span',[profile.occupationName,profile.age&&profile.age+' 岁'].filter(Boolean).join(' · '));
   const grid=add(list,'div','','iv-vitals');
   for(const [name,unit,value,max,color] of health.meters){
    const box=add(grid,'div','','iv-meter');box.style.setProperty('--tone',color);
    add(box,'span',name+' '+unit);add(box,'b',(value??'—')+(max!=null?' / '+max:''));
    const line=add(box,'i','');line.style.setProperty('--fill',value!=null&&(max??100)>0?Math.max(0,Math.min(100,100*value/(max??100)))+'%':'0%')
   }
  }
  if(mode==='health'){
   const tags=add(list,'div','','iv-tags');
   if(!health.alerts.length)add(tags,'span','暂无已记录的异常');
   for(const label of health.alerts)add(tags,'b',label);
   const wear=group('穿戴与防护'),personal=active?.personal;
   pairs(wear,[['护甲',health.armor],['声明穿戴',personal?.worn?.join('、')||'暂无记录'],['声明携带',personal?.carried?.join('、')]]);
   add(wear,'div','穿戴来自跑团声明，背包数量以道具页为准。','iv-caption');
   if(personal?.injuries?.length){
    pairs(group('近期受伤记录'),personal.injuries.map(r=>[r.hp_before!=null&&r.hp_after!=null?r.hp_before+' → '+r.hp_after:'伤害 '+(r.value??'—'),r.reason||'未记录原因']))
   }
   if(profile.background?.injuriesScars||profile.background?.phobiasManias){
    pairs(group('角色背景 · 既往记录'),[['伤疤',profile.background.injuriesScars],['恐惧与狂躁',profile.background.phobiasManias]])
   }
   return
  }
  if(!q){
   const attrs=add(group('基础属性'),'div','','iv-attrs');
   for(const [name,value] of [['力量',att.STR],['敏捷',att.DEX],['体质',att.CON],['外貌',att.APP],['智力',att.INT],['意志',att.POW],['体型',att.SIZ],['教育',att.EDU],['移动',card.mov],['体格',card.build],['伤害',card.damageBonus],['护甲',health.armor]]){
    const cell=add(attrs,'div','');add(cell,'span',name);add(cell,'b',value??'—')
   }
  }
  const skills=(Array.isArray(card.skills)?card.skills:[]).filter(s=>s?.name&&[s.name,s.skillKey,s.specialty].some(n=>String(n||'').toLowerCase().includes(q)))
   .sort((a,b)=>Number(b.value)-Number(a.value));
  function skillTable(title,rows,open){
   if(!rows.length)return;
   const grid=add(group(title,open),'div','','iv-skills');
   for(const skill of rows){
    const b=add(grid,'button','');b.type='button';add(b,'span',skill.name);add(b,'b',skill.value??'—');
    b.disabled=self()?.character_card_paused||room.archived||self()?.control_mode==='ai'||!Number.isFinite(skill.value)||(room.ruleset_id||'coc7')!=='coc7';
    b.title=b.disabled?'当前仅可查看':'公开检定 · '+skill.name;
    const id=card.id;b.onclick=()=>roll(skill,room.id,id)
   }
  }
  skillTable(q?'搜索结果 · '+skills.length:'常用技能',q?skills:skills.slice(0,6),true);
  if(!skills.length)add(list,'div',q?'没有匹配的技能':'本卡未记录技能','iv-empty');
  if(q)return;
  if(skills.length>6)skillTable('全部技能 · '+skills.length,skills,false);
  const bio=profile.background||{},assets=profile.assets||{};
  pairs(group('个人档案与背景',false),[
   ['年代',profile.era],['性别',profile.gender],['故乡',profile.birthplace],['住处',profile.residence],['教育',bio.education],['外貌',bio.appearance],['特质',bio.traits],
   ['信念',bio.ideology],['重要之人',bio.significantPeople],['重要之地',bio.meaningfulLocations],['宝贵之物',bio.treasuredPossessions],
   ['过往',bio.story],['伤疤',bio.injuriesScars],['恐惧与狂躁',bio.phobiasManias],['典籍',bio.arcaneTomes],['法术',bio.spells],['遭遇',bio.encounters],
   ['信用',profile.creditRating],['现金',assets.cash],['消费水平',assets.spendingLevel],['资产',assets.assetsText],
   ...(profile.relationships||[]).map(r=>[r.name,r.description||r.player]),
   ...(profile.experiencedScenarios||[]).map(r=>[r.name,[r.experience,r.sanChange,r.otherChanges].filter(Boolean).join(' · ')])
  ])
 }
 function updateBadge(){
  const n=card?.id?vitals().alerts.length:0;
  const unread=active?.intel?.some(r=>!r.seen);
  tab.classList.toggle('iv-alert',!!(n||unread));
  tab.setAttribute('aria-label','调查员手册'+(n?'，有异常状态':'')+(unread?'，有未读私人情报':''));
  $('.iv-health')?.classList.toggle('iv-alert',!!n);
  $('.iv-intel-tab')?.classList.toggle('iv-alert',!!unread)
 }
 function renderIntel(article,h,record,expanded){
  const owner=active;
  article.classList.add('iv-sealed');
  const label=add(h,'b',record.seen?'仅本人':'未读 · 仅本人','iv-gold');
  add(h,'span',record.created.replace('T',' '),'iv-spacer');
  const details=add(article,'details','');
  details.dataset.intel=record.id;
  add(details,'summary',record.result?'KP 密函 · 秘密检定':'KP 密函 · 私人情报');
  if(record.result)add(details,'p',record.result,'iv-roll');
  add(details,'p',record.text||'没有确认新的发现。');
  if(record.text)add(details,'button','分享情报').onclick=()=>{
   if(owner===active&&confirm('将以下正文分享到本房间的共享证据？检定结果仍仅本人可见。\n\n'+record.text))
    flush(owner,{op:'share-intel',id:record.id,text:record.text})
  };
  details.open=expanded.has(record.id);
  details.ontoggle=async()=>{
   if(!details.open||!details.isConnected||owner!==active)return;
   pin(true);
   if(record.seen)return;
   try{
    await api(owner,owner.url,{op:'read-intel',id:record.id});
    record.seen=1;label.textContent='仅本人';updateBadge()
   }catch{schedule(owner)}
  }
 }
 function draw(){
  const papers=active?.handouts||[],discovered=active?.discoveries||[];
  const rows={...data,notes:data.notes.filter(r=>!paper(r)),shared:active?.shared||[],
   clues:[...(active?.intel||[]).map(secret=>({secret,text:secret.text,ref:'私人情报 '+secret.result})),...data.clues,...discovered,...papers],
   items:[...papers,...data.notes.filter(paper),...(card?.equipment||[]),...(card?.weapons||[])]};
  $('.iv-tabs').replaceChildren();
  for(const [k,name] of Object.entries(labels)){
   const b=add($('.iv-tabs'),'button','',mode===k?'on':'');
   b.textContent=name;b.type='button';b.setAttribute('aria-pressed',String(mode===k));
   if(k==='health')b.classList.add('iv-health');
   if(k==='clues')b.classList.add('iv-intel-tab');
   if(rows[k]?.length)b.title=name+' · '+rows[k].length;
   b.onclick=()=>{mode=k;search.value='';search.hidden=k!=='profile';loadEditor();draw();list.scrollTop=0}
  }
  updateBadge();
  const title=({profile:'调查员档案',health:'当前状态',items:'随身道具',clues:'证据记录',notes:'调查员笔记',shared:'共享证据',history:'历史手册'})[mode];
  $('strong').textContent=title+(rows[mode]?.length?' · '+rows[mode].length:'');
  const edit=['notes','clues'].includes(mode);$('.iv-editor').hidden=!edit;clip.hidden=!selection||(!edit&&mode!=='items');
  clip.textContent=mode==='items'?'收为资料':'摘录选中内容';
  $('.iv-foot span').textContent=mode==='items'?'KP 发放 · 私人收录':mode==='shared'?'本房间成员可见':mode==='clues'?'原件随权限同步 · 摘录仅本人可见':'仅自己可见';
  find.hidden=['history','profile','health'].includes(mode);
  search.placeholder=mode==='profile'?'搜索技能名称…':'搜索当前分类';
  search.setAttribute('aria-label',search.placeholder);
  if(mode==='profile')search.hidden=false;
  if(mode==='history'||mode==='health'){search.hidden=true;search.value='';if(mode==='history')return}
  const keep=list.dataset.page===mode&&list.dataset.query===search.value;
  const scroll=keep?list.scrollTop:0;
  const expanded=keep?[...list.querySelectorAll('.iv-group')].map(x=>x.open):[];
  const openIntel=new Set(keep?[...list.querySelectorAll('details[open][data-intel]')].map(x=>x.dataset.intel):[]);
  list.dataset.page=mode;list.dataset.query=search.value;
  list.replaceChildren();
  const q=search.value.trim().toLowerCase();
  if(mode==='profile'||mode==='health'){
   $('.iv-foot span').textContent=mode==='profile'?'点击技能公开检定':'本人已知状态';
   renderSheet(q,vitals());
   list.querySelectorAll('.iv-group').forEach((x,i)=>{if(expanded[i]!=null)x.open=expanded[i]});
   list.scrollTop=scroll;return
  }
  for(const r of rows[mode].slice().sort((a,b)=>Number(!!b.pin)-Number(!!a.pin))){
   const item=mode==='items',body=item&&!paper(r)?[r.notes,r.note,r.skill,r.damage].filter(Boolean).join(' · '):r.text;
   if(![body,r.name,r.ref,r.status].join(' ').toLowerCase().includes(q))continue;
   const article=add(list,'article',''),h=add(article,'header','');
   if(mode==='clues'&&r.secret){renderIntel(article,h,r.secret,openIntel);continue}
   if((item||(mode==='clues'&&r.delivery))&&paper(r)){
    const origin=String(r.id).startsWith('paper-scene-')?'已发现 · ':'KP 发放 · ';
    add(h,'span',r.delivery?origin+r.delivery:'私人资料 · '+r.time);
    if(!r.delivery)
    add(h,'button','移除','iv-spacer').onclick=()=>{
     if(confirm('移除这份资料？已摘录的证据会保留。')){
      data.notes=data.notes.filter(x=>x!==r);persist();draw()
     }
    };
    const details=add(article,'details','');
    add(details,'summary',r.ref);
    const text=add(details,'p',body);
    if(!body){add(details,'p','请在聊天中查看原件。');continue}
    const copyLabel=mode==='clues'?'保存私人摘录':'全文存为证据';
    const excerpt=add(details,'button',copyLabel);
    let passage='';
    const select=()=>{
     const sel=window.getSelection();
     passage=sel&&text.contains(sel.anchorNode)&&text.contains(sel.focusNode)?sel.toString().trim():'';
     excerpt.textContent=passage?'摘录选中片段':copyLabel
    };
    text.onmouseup=select;text.ontouchend=()=>setTimeout(select,200);
    details.ontoggle=()=>{if(details.open)pin(true)};
    excerpt.onclick=()=>{
     const value=passage||body;
     if(!passage&&!confirm('将这份资料全文存为私人证据？'))return;
     data.clues.unshift({id:String(Date.now())+'-'+newId(),text:value,ref:r.ref,source:r.source,time:now(),status:states[0]});
     persist();mode='clues';search.value='';loadEditor();draw();list.scrollTop=0
    };
    continue
   }
   if(mode==='shared'){
    add(h,'span',r.author,'iv-gold');
    if(r.mine)add(h,'button','撤回','iv-spacer').onclick=()=>{if(confirm('撤回这条共享证据？'))flush(active,{op:'withdraw',id:r.id})};
   }else if(item){add(h,'b',r.name||String(r),'iv-gold');add(h,'span','× '+(r.quantity??1),'iv-spacer')}
   else{
    const action=(k,title,fn)=>{h.insertAdjacentHTML('beforeend',button(k,title));const b=h.lastChild;b.onclick=fn;return b};
    const t=action('pin',r.pin?'取消置顶':'置顶',()=>{r.pin=!r.pin;persist();draw();list.scrollTop=0});
    if(r.pin){t.className='iv-gold';add(h,'span','置顶','iv-gold')}
    if(mode==='clues')add(h,'button',r.status,'iv-gold').onclick=()=>{r.status=states[(states.indexOf(r.status)+1)%3];persist();draw()};
    add(h,'span',r.time);add(h,'span','','iv-spacer');
    action('edit','编辑',()=>{
     const old=data.drafts[mode];if(old?.text&&old.id!==r.id&&!confirm('替换当前草稿？'))return;
     data.drafts[mode]={id:r.id,text:r.text,source:r.source,ref:r.ref};persist();loadEditor();input.focus()
    });
    action('trash','删除',()=>{if(confirm(mode==='clues'?'删除这条私人证据？已分享的副本需到「共享」中单独撤回。':'删除这条记录？')){data[mode]=data[mode].filter(a=>a!==r);if(data.drafts[mode]?.id===r.id)delete data.drafts[mode];persist();loadEditor();draw()}});
   }
   if(body)add(article,'p',body);
   if(item)actions(article,r);
   if(mode==='clues')add(article,'button','分享给队友','iv-ref').onclick=()=>{
    if(confirm('将以下文字分享给本房间所有成员？后续修改不会自动公开。\n\n'+r.text))flush(active,{op:'share',id:r.id,text:r.text})
   };
   if(!r.source&&r.ref)add(article,'span','摘自《'+r.ref+'》','iv-ref');
   if(r.source)add(article,'button','↗ '+(r.ref||'查看原文'),'iv-ref').onclick=async e=>{
    const link=e.currentTarget,scope=active;
    link.textContent='正在定位…';
    const m=await window.revealChatMessage?.(r.source)??[...document.querySelectorAll('#chatHistory .message[data-id]')].find(x=>x.dataset.id===r.source);
    if(scope!==active)return;
    link.textContent='↗ '+(r.ref||'查看原文');
    if(!m){link.textContent='原消息未加载';return}
    show(false);m.scrollIntoView({block:'center'});m.animate([{background:'#438d77'},{}],1400)
   };
  }
  if(!list.children.length)add(list,'div',q?'没有匹配的记录':mode==='items'?'暂无道具。选中一条聊天消息里的原文，再到这里点「收为资料」。':mode==='shared'?'队友分享的证据会出现在这里。':'还没有记录，可以在下方写下第一条。','iv-empty')
 }
 function loadEditor(){
  const d=data.drafts[mode];input.value=d?.text||'';input.placeholder=mode==='clues'?'记下发现的证据…':'快速记一笔…';save.textContent=d?.id?'保存':'记下';hint()
 }
 input.oninput=()=>{data.drafts[mode]={...data.drafts[mode],text:input.value};persist()};
 cancel.onclick=()=>{delete data.drafts[mode];persist();loadEditor()};
 save.onclick=()=>{
  const d=data.drafts[mode];if(!d?.text.trim())return;
  const old=data[mode].find(a=>a.id===d.id);
  if(old)Object.assign(old,d);else data[mode].unshift({...d,id:String(Date.now())+'-'+newId(),time:new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'}),status:states[0]});
  cancel.onclick();search.value='';draw();list.scrollTop=0
 };
 find.onclick=()=>{search.hidden=!search.hidden;search.value='';draw();if(!search.hidden)search.focus()};
 search.oninput=draw;fix.onclick=()=>pin(!locked);fold.onclick=()=>show(false);
 tab.onclick=()=>{if(locked)show(false);else{show(true);pin(true)}};
 tab.onpointerenter=e=>{if(e.pointerType==='mouse'&&!root.classList.contains('iv-open')){clearTimeout(delay);delay=setTimeout(()=>show(true),120)}};
 root.onpointerenter=()=>clearTimeout(delay);
 root.onpointerleave=()=>{clearTimeout(delay);delay=setTimeout(()=>{if(!locked&&![input,search].includes(document.activeElement)&&!root.matches(':hover'))show(false)},350)};
 root.onkeydown=e=>{e.stopPropagation();if(e.key==='Escape'){show(false);tab.focus()}if(e.target===input&&e.key==='Enter'&&(e.metaKey||e.ctrlKey)&&!e.isComposing){e.preventDefault();save.click()}};
 const listen=(el,type,fn)=>el.addEventListener(type,fn,{signal:ac.signal});
 listen(document,'pointerdown',e=>{if(!locked&&!root.contains(e.target))show(false)});
 const now=()=>new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
 function capture(e){
  if(root.contains(e.target)||root.hidden)return;
  const s=getSelection(),m=s?.anchorNode?.parentElement?.closest('#chatHistory .message[data-id]');
  selection=m&&m.contains(s.focusNode)&&s.toString().trim()?{source:m.dataset.id,text:s.toString().trim(),ref:'聊天原文'}:null;
  clip.hidden=!selection||!['notes','clues','items'].includes(mode)
 }
 listen(document,'mouseup',capture);
 listen(document,'selectionchange',e=>{if(window.getSelection()?.toString().trim())capture(e)});
 clip.onclick=()=>{if(selection){
   if(selection.text.length>100000){alert('这段资料过长，请分段收录。');return}
   if(mode==='items'){
    const title=prompt('资料名称，例如「举报信」或「日记 · 第三页」',selection.text.slice(0,16))?.trim();
    if(!title)return;
    data.notes.unshift({id:'paper-'+newId(),text:selection.text,source:selection.source,ref:title.slice(0,100),time:now()});
    selection=null;search.value='';pin(true);persist();draw();list.scrollTop=0;
    const first=[...list.querySelectorAll('details')].find(el=>el.querySelector('summary').textContent===title.slice(0,100));if(first)first.open=true;
    return
   }
   input.value+=(input.value?'\n':'')+selection.text;data.drafts[mode]={...data.drafts[mode],source:selection.source,ref:selection.ref};input.oninput();selection=null;clip.hidden=true;input.focus()}};
 function place(){
  const r=anchor?.getBoundingClientRect();
  root.hidden=!key||!r?.width||r.top<40||r.top>innerHeight||getComputedStyle(anchor).visibility==='hidden';
  if(root.hidden){show(false);return}
  root.style.right=Math.max(8,Math.min(innerWidth-root.offsetWidth-8,innerWidth-r.right+(innerWidth<600?8:16)))+'px';
  root.style.bottom=(innerHeight-r.top-1)+'px';root.style.height=Math.min(572,r.top-8)+'px'
 }
 const messages=new MutationObserver(records=>{
  if(active&&records.some(r=>[...r.addedNodes].some(n=>n.nodeType===1&&(n.matches('.message')||n.querySelector('.message')))))schedule(active,650)
 });
 const ro=new ResizeObserver(place);
 function sync(){
  const u=window.currentUser?.user_id,r=window.currentRoom;
  card=self()?.character_card;
  const next=u!=null&&r?.id!=null?prefix+JSON.stringify([String(u),String(r.id),String(card?.id??'')]):null;
  const scope=JSON.stringify([next,r?.scenario_id,r?.scenario_version,r?.dialogue_epoch,card?.id||card]);
  if(scope!==intelScope){
   intelScope=scope;
   if(active){active.intel=[];active.shared=[];if(next===key)schedule(active,0)}
  }
  if(next!==key){
   show(false);key=next;mode=card?.id?'profile':'notes';selection=null;search.hidden=true;search.value='';active=key?openState(key):null;
   data=active?.doc||empty();temporary=!!active?.failed;
   $('.iv-cloud').textContent=active?.state||'';
   loadEditor();if(active){flush(active);migrate()}
  }
  const ownState=self()?.character_state;
  if(active&&ownState&&!same(active.lastRoomState,ownState)){
   if(active.personal)active.personal.state={...active.personal.state,...ownState};
   active.lastRoomState=JSON.parse(JSON.stringify(ownState))
  }
  messages.disconnect();const chat=document.querySelector('#chatHistory');if(chat&&key)messages.observe(chat,{childList:true,subtree:true});
  anchor=document.querySelector('#chatComposer');ro.disconnect();if(anchor){ro.observe(anchor);if(anchor.parentElement)ro.observe(anchor.parentElement)}place();draw()
 }
 listen(document,'transitionend',e=>{if(!root.contains(e.target))place()});listen(document,'animationend',e=>{if(!root.contains(e.target))place()});listen(window,'resize',place);listen(window,'scroll',place);listen(window,'trpg:room-members-rendered',e=>{
  if(e.detail?.room?.id!==window.currentRoom?.id)return;
  if(!card?.id||card.id!==self()?.character_card?.id||['profile','health','items'].includes(mode))sync();
  else{card=self()?.character_card;updateBadge()}
 });
 listen(window,'trpg:room-changed',sync);listen(window,'trpg:room-meta',sync);listen(window,'trpg:user-changed',sync);sync();
 return {unmount(){messages.disconnect();clearInterval(clock);cache.forEach(s=>clearTimeout(s.timer));clearTimeout(delay);ro.disconnect();ac.abort();root.remove();cache.clear()}}
}
(window.TrpgAppPlugins||={})['investigator-book']={mountBook};
})();
