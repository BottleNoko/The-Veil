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

// Only the visible ceremony counts. This fallback also covers browsers denying storage.
const seenMorphs=new Set();
const seal='<svg class="iv-signet" viewBox="0 0 24 24" aria-hidden="true">'+
 '<path class="iv-old-book" d="'+icons.book+'"/>'+
 '<g class="iv-secret-seal"><path d="M2 6Q7 5 12 9Q17 5 22 6V19Q17 18 12 21Q7 18 2 19ZM12 16V21"/>'+
 '<path d="M5 12Q12 4 19 12Q12 20 5 12ZM12 2V5M5 3L7 5M19 3L17 5"/>'+
 '<path fill="currentColor" stroke="none" d="M12 9L14 12L12 15L10 12Z"/></g></svg>';
// Draw our own single-stroke runes so the cipher also works without a Runic font.
const runes=[
 ['ᚠ','M3 15V2M3 6L10 1M3 10L10 5'],['ᚢ','M2 15V1L10 6V15'],
 ['ᚦ','M3 1V15M3 4L10 8L3 12'],['ᚨ','M3 15V1L10 6M3 6L10 11'],
 ['ᚱ','M3 15V1L10 5L3 9L10 15'],['ᚷ','M2 2L10 14M10 2L2 14'],
 ['ᛉ','M6 15V1M1 3L6 8L11 3'],['ᛏ','M6 15V1M1 6L6 1L11 6'],
 ['ᛟ','M1 15L10 6L6 1L2 6L11 15'],['ᛞ','M2 1L10 15V1L2 15Z'],
 ['ᛒ','M3 15V1L9 5L3 8L9 11Z'],['ᛗ','M2 15V1L10 9V1L2 9']
];
function createMorphLayer(){
 const layer=document.createElement('div');
 layer.id='iv-keeper-morph';layer.setAttribute('aria-hidden','true');
 // Positions, paths and timings are constants. No room or keeper data is copied into the effect.
 const tongues=[[14,.46,.34,365],[32,-.72,.55,315],[54,.8,.74,380],[118,-.88,.69,390],
  [145,.58,.44,420],[80,1.03,.98,298],[101,-.62,.49,450],[65,-.54,.4,480]];
 const embers=[[8,52,9,388],[22,82,-10,497],[34,62,5,616],[45,99,-8,363],
  [59,79,11,548],[71,94,-4,420],[83,59,7,653],[93,77,-7,500]];
 layer.innerHTML=`<div class="iv-morph-frame">
  <div class="iv-halo"></div>
  <svg class="iv-fire" viewBox="0 0 160 104" preserveAspectRatio="none">
   <defs>
    <linearGradient id="iv-violet" x1="0" y1="1" x2=".1" y2="0">
     <stop stop-color="#7e22ce"/><stop offset=".38" stop-color="#a855f7"/>
     <stop offset=".75" stop-color="#c084fc"/><stop offset="1" stop-color="#e9d5ff"/>
    </linearGradient>
    <linearGradient id="iv-heart" x1="0" y1="1" x2="0" y2="0">
     <stop stop-color="#fff4df"/><stop offset=".4" stop-color="#eedbff"/><stop offset="1" stop-color="#d8b4fe" stop-opacity=".18"/>
    </linearGradient>
   </defs>
   <g class="iv-astrolabe" fill="none" stroke="#d8b4fe" stroke-width=".85">
    <path pathLength="1" d="M15 98A65 65 0 0 1 145 98M25 98A55 55 0 0 1 135 98"/>
    <path d="M80 17V51M72 33L80 22L88 33L80 44ZM20 65L33 72M140 65L127 72M47 37L53 48M113 37L107 48"/>
    <path d="M80 38A60 60 0 0 0 20 98M80 38A60 60 0 0 1 140 98" stroke-dasharray="1 5"/>
   </g>
   ${tongues.map(([x,w,h,delay])=>`<g transform="translate(${x} 102) scale(${w} ${h})">
    <g class="iv-flame" style="--iv-lag:${delay}ms">
     <path fill="url(#iv-violet)" d="M-19 0C-29-24-6-36-16-56C-7-54-6-43-6-43C12-63-8-70 8-94C1-70 29-57 13-29C18-30 20-36 21-39C29-17 19-15 22 0Z"/>
     <path fill="url(#iv-heart)" d="M-13 0C-16-20 4-25-2-49C13-37 1-25 9-18L16-28Q11-14 15 0Z"/>
     <path fill="none" stroke="#f4daff" stroke-width="1" d="M-20-7C-24-23-8-33-13-47M11-39C22-60 4-64 6-81"/>
    </g></g>`).join('')}
  </svg>
  ${embers.map(([x,y,dx,delay],i)=>`<svg class="iv-ember" viewBox="0 0 12 16" style="left:${x}%;--iv-rise:-${y}px;--iv-drift:${dx}px;--iv-lag:${delay}ms">
   <path d="${i%2?runes[i][1]:'M6 0L7.5 6L12 8L7.5 10L6 16L4.5 10L0 8L4.5 6Z'}"/></svg>`).join('')}
  <svg class="iv-trace" viewBox="0 0 150 34" preserveAspectRatio="none">
   <path pathLength="1" d="M1 34V10Q1 1 10 1H140Q149 1 149 10V34"/>
   <path pathLength="1" d="M4 22V11Q4 4 12 4H54L58 7H92L96 4H138Q146 4 146 11V22"/>
  </svg>
  <div class="iv-sweep"></div><div class="iv-inscription">${[...'调查员手册'].map(ch=>
   `<span class="iv-glyph"><span>${ch}</span><svg viewBox="0 0 12 16"><path/></svg></span>`).join('')}</div>
 </div>`;
 document.body.append(layer);
 return layer
}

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
 // Paper slips have neither a personal-book revision nor a local draft.
 const paperState=()=>({rows:[],draft:'',open:false,busy:false});
 let slips=paperState();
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
  if(!res.ok){
   const withDetail=res.status!==401&&(res.status===400||path.startsWith('keeper/')||body?.op==='send-kp-note');
   const detail=withDetail?await res.json().catch(()=>null):null;
   if(res.status===401||(res.status===403&&!String(detail?.error||'').endsWith('_disabled'))){
    // GET denials are handled by loadKeeper with its sequence guard. A rejected
    // write must also clear the current view immediately, before any refresh.
    if(body&&s===keeper)denyKeeper();
    throw Error(String(res.status))
   }
   throw Error(detail?.message||detail?.error||String(res.status))
  }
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
   const slipsChanged=s===active&&!same(slips.rows,remote.whispers||[]);
   if(s===active)slips.rows=remote.whispers||[];
   const changed=(slipsChanged&&mode==='notes')||(statusChanged&&['profile','health'].includes(mode))||!same(remote.shared,s.shared)||!same(s.intel,intel)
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
   if(['403','401'].includes(e.message)){s.intel=[];s.personal=null;s.handouts=[];s.discoveries=[];s.shared=[];if(active===s){slips=paperState();draw()}}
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
  if(v)stopMorph();
  if(!v){
   if(root.classList.contains('iv-wide')){root.classList.remove('iv-wide');widthToggle.textContent='宽屏'}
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
  if(!room||room.archived||(room.ai_kp_enabled===false&&room.kp_control!=="human_assisted")||!card?.id||!row?.name)return;
  const weapon=card.weapons?.includes(row),max=weapon?1:Number(row.quantity??1);
  const others=(room.members||[]).filter(m=>m.is_active!==false&&m.status!=='removed'&&!m.kp_seat&&!m.kp_suspended&&m.character_card?.id&&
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
 function renderSlips(){
  const r=window.currentRoom,member=self(),s=active,p=slips;
  if(!s||!card?.id||r?.kp_control!=='human_assisted'||r.invisible_view||member?.kp_seat||member?.kp_suspended||
    [member?.room_role,member?.role].some(role=>['observer','spectator'].includes(role)))return;
  const box=add(list,'details','','iv-slips');
  add(box,'summary','给 KP 递纸条'+(p.rows.length?' · '+p.rows.length:''));
  box.open=p.open;box.ontoggle=()=>{p.open=box.open};
  add(box,'small','仅你与本房间在席 KP 可见。纸条草稿不会自动保存。');
  if(!r.archived){
   const body=add(box,'textarea','');body.placeholder='写下秘密行动或想告诉 KP 的事…';
   body.setAttribute('aria-label','给 KP 的纸条');body.autocomplete='off';body.maxLength=2000;body.value=p.draft;
   const submit=add(box,'button',p.busy?'递送中…':'递交纸条');submit.type='button';submit.disabled=p.busy||!p.draft.trim();
   body.oninput=()=>{p.draft=body.value;submit.disabled=p.busy||!p.draft.trim()};
   submit.onclick=async()=>{
    if(p!==slips||s!==active||p.busy||!p.draft.trim())return;
    const value=p.draft;p.busy=true;submit.disabled=true;submit.textContent='递送中…';
    try{
     await api(s,s.url,{op:'send-kp-note',body:value});
     if(s!==active||p!==slips)return;
     if(p.draft===value)p.draft='';
     p.open=true;schedule(s,0)
    }catch(e){if(p===slips)alert(e.message)}
    finally{p.busy=false;if(p===slips&&s===active&&mode==='notes')draw()}
   }
  }
  for(const row of p.rows){
   const boxRow=add(box,'article','');
   add(boxRow,'small',row.created.replace('T',' ')+' · '+(row.seen_by_kp?'KP 已读':'未读'));
   add(boxRow,'p',row.body)
  }
 }
 function draw(){
  if(keeper){drawKeeper();return}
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
  if(mode==='notes')renderSlips();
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
 // A closing drawer can move the bookmark under a stationary mouse. Only an
 // explicit click or keyboard activation should skip the ceremony.
 tab.onpointerenter=e=>{
  if(!morph&&e.pointerType==='mouse'&&!root.classList.contains('iv-open')){
   clearTimeout(delay);delay=setTimeout(()=>show(true),120)
  }
 };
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
  if(!anchor?.isConnected){
   anchor=document.getElementById('chatComposer');
   if(anchor)ro.observe(anchor)
  }
  const r=anchor?.getBoundingClientRect();
  root.hidden=!key||!r?.width||r.top<40||r.top>innerHeight||getComputedStyle(anchor).visibility==='hidden';
  if(root.hidden){show(false);placeMorph();return}
  root.style.right=Math.max(8,Math.min(innerWidth-root.offsetWidth-8,innerWidth-r.right+(innerWidth<600?8:16)))+'px';
  root.style.bottom=(innerHeight-r.top-1)+'px';root.style.height=Math.min(572,r.top-8)+'px';
  placeMorph()
 }
 const messages=new MutationObserver(records=>{
  if(active&&records.some(r=>[...r.addedNodes].some(n=>n.nodeType===1&&(n.matches('.message')||n.querySelector('.message')))))schedule(active,650)
 });
 const ro=new ResizeObserver(place);
 // Keeper snapshots have their own lifetime. No reference is stored in the personal cache.
 let keeper=null,revoked=null,morph=null;
 const reduceMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
 // Only observe while waiting for the home tab, composer or a covering dialog.
 const pendingView=new MutationObserver(records=>{
  if(morph&&!morph.started&&records.some(r=>!root.contains(r.target)))place()
 });
 function stopMorph(){
  if(!morph)return;
  pendingView.disconnect();
  clearTimeout(morph.tick);clearTimeout(morph.end);
  morph.layer?.remove();morph=null;
  root.classList.remove('iv-morphing','iv-keeper-settle','iv-quiet')
 }
 function rememberMorph(mark){
  if(seenMorphs.has(mark))return true;
  try{
   if(localStorage.getItem(mark)==='1')return true;
   localStorage.setItem(mark,'1')
  }catch{seenMorphs.add(mark)}
  return false
 }
 function cipher(m){
  if(m!==morph)return;
  const elapsed=performance.now()-m.start;
  if(m.owner!==keeper||keeperScope()!==m.owner.key){stopMorph();return}
  m.glyphs.forEach((slot,i)=>{
   if(elapsed<280+i*50||slot.classList.contains('iv-decoded'))return;
   const text=slot.firstElementChild;
   if(elapsed>=574+i*95){
    text.textContent='守密人手册'[i];slot.className='iv-glyph iv-decoded';return
   }
   const [glyph,d]=runes[(Math.floor(elapsed/68)+i*5)%runes.length];
   if(text.textContent===glyph)return;
   text.textContent=glyph;slot.querySelector('path').setAttribute('d',d);
   slot.classList.add('iv-encoded')
  });
  if(elapsed<954)m.tick=setTimeout(()=>cipher(m),52)
 }
 function visibleBookmark(){
  if(root.hidden||document.hidden||!anchor?.isConnected||!root.isConnected)return null;
  const home=document.querySelector('#mainContent > #home');
  if(home&&(!home.classList.contains('active')||!home.contains(anchor)))return null;
  const workspace=anchor.closest('#homeChatBody');
  if(workspace?.dataset.roomLayout==='canvas'&&workspace.dataset.roomPanel!=='chat')return null;
  if(document.body.classList.contains('modal-open')||document.querySelector('.modal.show,.modal-backdrop.show,dialog[open]'))return null;
  const visibility={checkOpacity:true,checkVisibilityCSS:true};
  if(anchor.checkVisibility&&(!anchor.checkVisibility(visibility)||!tab.checkVisibility(visibility)))return null;
  const r=tab.getBoundingClientRect();
  if(!r.width||!r.height||r.top<0||r.bottom>innerHeight||Math.abs(r.bottom-anchor.getBoundingClientRect().top)>5)return null;
  return tab.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))?r:null
 }
 function placeMorph(){
  const m=morph;
  if(!m)return;
  if(m.owner!==keeper||keeperScope()!==m.owner.key){stopMorph();return}
  const r=visibleBookmark();
  if(!r){
   if(m.started){stopMorph();return}
   pendingView.observe(document.body,{subtree:true,childList:true,attributes:true,
    attributeFilter:['class','hidden','open','style','data-room-panel','data-room-layout']});
   return
  }
  if(!m.started){
   pendingView.disconnect();m.started=true;
   const seen=rememberMorph('veil.kp.morph.v1:'+keeper.user+':'+keeper.room);
   if(reduceMotion.matches||seen){
    root.classList.add('iv-keeper-settle');
    if(reduceMotion.matches)root.classList.add('iv-quiet');
    m.end=setTimeout(stopMorph,reduceMotion.matches?250:280);return
   }
   m.layer=createMorphLayer();m.glyphs=m.layer.querySelectorAll('.iv-glyph');
   root.classList.add('iv-morphing');m.start=performance.now();
   m.tick=setTimeout(()=>cipher(m),280);m.end=setTimeout(stopMorph,1450)
  }
  if(!m.layer)return;
  const frame=m.layer.firstElementChild, title=$('.iv-keeper-title').getBoundingClientRect();
  const x=Math.max(0,Math.min(document.documentElement.clientWidth-r.width,r.left));
  frame.style.transform='translate3d('+x+'px,'+r.top+'px,0)';
  frame.style.width=r.width+'px';frame.style.height=r.height+'px';
  const label=m.layer.querySelector('.iv-inscription');
  label.style.left=title.left-r.left+'px';label.style.width=title.width+'px'
 }
 listen(reduceMotion,'change',()=>{if(reduceMotion.matches&&morph?.started)stopMorph()});
 listen(window,'trpg:tab-changed',place);
 listen(document,'visibilitychange',place);
 listen(document,'hidden.bs.modal',place);
 listen(window,'pageshow',place);
 listen(window,'pagehide',()=>{if(morph?.started)stopMorph()});
 const widthToggle=add($('.iv-top'),'button','宽屏','iv-width');
 $('.iv-top').insertBefore(widthToggle,find);widthToggle.hidden=true;
 widthToggle.onclick=()=>{
  const wide=root.classList.toggle('iv-wide');
  widthToggle.textContent=wide?'书签':'宽屏';pin(true);place()
 };
 function clearKeeper(){
  stopMorph();
  if(!keeper)return;
  const draft=document.querySelector('#chatInput[data-keeper-draft]');
  if(draft){draft.value='';delete draft.dataset.keeperDraft}
  window.dispatchEvent(new CustomEvent('trpg:keeper-cleared'));
  keeper.snapshot=null;keeper=null;
  root.classList.remove('iv-keeper','iv-wide');
  tab.classList.remove('iv-alert');$('.iv-cloud').textContent='';
  widthToggle.hidden=true;widthToggle.textContent='宽屏';
  $('.iv-foot').hidden=false;
  list.replaceChildren();$('.iv-tabs').replaceChildren();
  tab.innerHTML=icon('book')+'调查员手册'+icon('up');
  tab.setAttribute('aria-label','调查员手册');tab.removeAttribute('aria-description');
  $('strong').textContent='调查员笔记';
  search.value='';show(false);key=null
 }
 function denyKeeper(){clearKeeper();root.hidden=true;window.refreshCurrentRoomMembers?.()}
 function keeperScope(){
  const r=window.currentRoom;
  if(revoked&&revoked.room===r?.id&&revoked.user===uid()&&(r.kp_revision??0)<revoked.revision)return null;
  // The two seats share one editor. Transferring primary changes only the ending control.
  return r?.id!=null&&window.currentUser?.user_id!=null&&r.kp_control==='human_assisted'&&
   ['primary','assistant'].includes(self()?.kp_seat)&&!r.invisible_view?
   JSON.stringify([uid(),r.id,r.dialogue_epoch,r.scenario_id,r.scenario_version,!!r.archived,r.ai_kp_enabled]):null
 }
 async function loadKeeper(s){
  const seq=++s.seq;
  try{
   const result=await api(s,s.url);
   if(keeper!==s||keeperScope()!==s.key||seq!==s.seq)return;
   if(s.editing){s.stale=true;$('.iv-cloud').textContent='有更新 · 可刷新';return}
   s.stale=false;s.snapshot=result;drawKeeper()
  }catch(e){
   if(keeper!==s||seq!==s.seq)return;
   s.snapshot=null;list.replaceChildren();
   add(list,'p','无法读取手册，请检查席位与连接。');
   if(['401','403'].includes(e.message))denyKeeper()
  }
 }
 function enterKeeper(scope){
  if(keeper?.key===scope)return;
  clearKeeper();show(false);slips=paperState();active=null;data=empty();selection=null;key=scope;
  const room=String(window.currentRoom.id);
  keeper={key:scope,user:uid(),room,url:'keeper/'+encodeURIComponent(room),seq:0,page:'npcs'};
  root.classList.add('iv-keeper');tab.classList.remove('iv-alert');
  tab.innerHTML=seal+'<span class="iv-keeper-title">守密人手册</span>'+icon('up');
  tab.setAttribute('aria-label','守密人手册 · 含剧透');
  morph={owner:keeper};
  $('strong').textContent='守密人视角 · 含剧透';$('.iv-cloud').textContent='';
  widthToggle.hidden=false;$('.iv-editor').hidden=true;$('.iv-foot').hidden=true;
  search.hidden=false;search.value='';$('.iv-tabs').replaceChildren();list.replaceChildren();
  add(list,'p','正在读取房间…');loadKeeper(keeper)
 }
 function drawKeeper(){
  const s=keeper;
  if(!s?.snapshot||s.key!==keeperScope())return;
  const {players,npcs,assets,world:w}=s.snapshot;
  const x=s.snapshot.extensions||{},unread=(x.whispers||[]).filter(r=>!r.seen_by_kp).length;
  const cards=[...(x.suggestions||[])].reverse();
  const pending=cards.filter(card=>card.status==='pending'),alerts=unread+pending.length;
  const attention=[unread&&unread+' 张未读纸条',pending.length&&pending.length+' 张待确认建议'].filter(Boolean).join(' · ');
  const archived=x.archived||window.currentRoom?.archived;
  const difficulties=[['regular','常规'],['hard','困难'],['extreme','极难']];
  tab.classList.toggle('iv-alert',alerts>0);
  if(alerts)tab.setAttribute('aria-description',attention);else tab.removeAttribute('aria-description');
  $('.iv-cloud').textContent=archived?'已归档 · 只读':s.asking?'参谋思考中…':s.working|| (alerts?'待办 '+alerts:'');
  const q=search.value.trim().toLowerCase();
  const match=obj=>!q||JSON.stringify(obj).toLowerCase().includes(q);
  const text=value=>typeof value==='object'?JSON.stringify(value,null,2):String(value);
  const line=(box,label,val)=>{if(val!==undefined&&val!==null&&val!==''&&text(val)!=='[]'&&text(val)!=='{}')add(box,'p',label+'  '+text(val))};
  const name=id=>players.find(p=>p.user_id===String(id))?.card.name||id;
  const placeName=id=>w.nodes.find(n=>n.id===id)?.title||id||'未定位';
  const places=w.nodes.filter(n=>n.kind!=='act').map(n=>[n.id,n.title]);
  function button(box,label,fn,cls=''){
   const b=add(box,'button',label,cls);b.type='button';
   b.onclick=async()=>{
    if(keeper!==s||s.key!==keeperScope())return;
    b.disabled=true;pin(true);
    try{await fn()}catch(e){if(keeper===s)alert(e.message||'操作未完成')}
    finally{b.disabled=false}
   };return b
  }
  async function send(action,fields={},onSaved){
   if(s!==keeper||s.key!==keeperScope())return;
   if(archived)throw Error('房间已归档，手册只读');
   if(s.saving)throw Error('上一次操作还在保存，请稍候');
   s.saving=true;
   try{
    const result=await api(s,s.url,{action,...fields});
    if(keeper===s&&s.key===keeperScope()){
     onSaved?.(result);s.editing=false;await loadKeeper(s);
     if(action==='ending')window.refreshCurrentRoomMembers?.()
    }
   }catch(e){
    // Another keeper may have completed the selection while refresh events were paused.
    if(keeper===s&&s.key===keeperScope()&&(['401','403'].includes(e.message)||
       ['apply_suggestions','dismiss_suggestion'].includes(action))){s.editing=false;await loadKeeper(s)}
    throw e
   }finally{s.saving=false}
  }
  function group(box,title,open=false){
   const d=add(box,'details','');d.open=open;add(d,'summary',title);return d
  }
  function field(box,label,value='',options=null,type='text'){
   const wrap=add(box,'label','');add(wrap,'span',label);
   const el=add(wrap,options?'select':type==='area'?'textarea':'input','');
   if(options)for(const [id,title] of options)el.add(new Option(title,id));
   else if(type!=='area')el.type=type;
   el.value=value??'';el.autocomplete='off';el.oninput=()=>{s.editing=true};return el
  }
  function tick(box,title,checked=false){
   const label=add(box,'label','','iv-check'),el=add(label,'input','');
   el.type='checkbox';el.checked=checked;el.onchange=()=>{s.editing=true};
   add(label,'span',title);return el
  }
  const choose=(box,all=false)=>field(box,'收件人',all?'':players[0]?.user_id,
    [...(all?[['','全房间']]:[]),...players.map(p=>[p.user_id,p.card.name+' · '+p.username])]);
  const destination=box=>places.length?field(box,'地点',w.location||places[0][0],places):field(box,'地点',w.location);
  const heading=title=>add(list,'h4',title);
  const panel=()=>add(list,'article','');
  function item(box,uid){
   const d=group(box,'增减随身物品');
   const recipient=uid?null:choose(d),what=field(d,'物品名称'),delta=field(d,'数量（扣除填负数）',1,null,'number');
   button(d,'确认调整',()=>send('item',{name:what.value,user_id:uid||recipient.value,delta:delta.value}))
  }
  function intel(box,uid){
   const draft=uid?null:s.intelDraft,d=group(box,'密函与暗投',!!draft);
   const recipient=uid?null:choose(d),body=field(d,'私人观察',draft?.body||'',null,'area');
   if(draft){
    if(draft.uid)recipient.value=draft.uid;
    body.oninput=()=>{draft.body=body.value;s.editing=true};
    recipient.onchange=()=>{draft.uid=recipient.value;delete draft.card};
    if(draft.focus){
     draft.focus=false;
     queueMicrotask(()=>{if(body.isConnected){body.focus();d.scrollIntoView({block:'nearest'})}})
    }
   }
   const skill=field(d,'技能（留空直接送达）');
   const difficulty=field(d,'难度','regular',difficulties);
   add(d,'small','暗投失败时，收件人只会看到检定结果。');
   button(d,'密封发出',()=>send('intel',{user_id:uid||recipient.value,body:body.value,skill:skill.value,
    difficulty:difficulty.value,recipient_card:draft?.card},()=>{if(draft)delete s.intelDraft}));
   if(draft)button(d,'放弃草稿',()=>{delete s.intelDraft;s.editing=false;drawKeeper()})
  }
  function npcForm(parent,npc={}){
   const state=npc.state||{},d=group(parent,npc.id?'编辑状态与备注':'新增 NPC');
   const fields={};
   if(!w.graph){
    fields.title=field(d,'称呼',npc.title);
    fields.summary=field(d,'简介',npc.summary);
    fields.body=field(d,'详细设定',npc.body,null,'area')
   }
   fields.public_name=field(d,'公开称呼',state.public_name);
   fields.location=field(d,'位置',state.location||w.location,places.length?[['','未定位'],...places]:null);
   fields.attitude=field(d,'态度',state.attitude||0,null,'number');
   fields.status=field(d,'状态',state.status);
   fields.following=field(d,'跟随',state.following,[['','未跟随'],...players.map(p=>[p.user_id,p.card.name])]);
   fields.restrained_by=field(d,'拘束',state.restrained_by);
   fields.kp_notes=field(d,'KP 备注',state.kp_notes??npc.kp_notes,null,'area');
   const visible=field(d,'可见性',String(state.visible??(npc.visibility==='public')),[['true','可见'],['false','隐藏']]);
   button(d,'保存 NPC',()=>send('npc',{id:npc.id,visible:visible.value==='true',
    ...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]))}))
  }
  function draftIntel(body='',uid='',card=null){
   if(s.intelDraft?.body&&!confirm('覆盖尚未发送的密函草稿？'))return;
   s.intelDraft={body,uid,card,focus:true};s.page='assets';s.editing=false;search.value='';drawKeeper()
  }
  function suggestionLabel(item){
   const p=item.params,who=p.user_id?name(p.user_id):'全房间';
   const delta=p.delta>0?'+'+p.delta:p.delta;
   switch(item.kind){
    case 'move':return (p.user_id?who:p.scope==='scene'?'主场景':'全队')+' → '+placeName(p.id);
    case 'npc':{
     const fields={location:'位置',attitude:'态度',status:'状态',public_name:'公开称呼',kp_notes:'KP 备注'};
     const changes=Object.entries(fields).filter(([k])=>k in p).map(([k,label])=>
      label+' '+(k==='location'?placeName(p[k]):p[k]));
     return (npcs.find(n=>n.id===p.id)?.title||p.id)+' · '+changes.join('，')
    }
    case 'reveal':{
     const clue=assets.clues.find(c=>c.id===p.id)||assets.objects.find(o=>o.key===p.id);
     return '揭示「'+(clue?.title||clue?.name||p.id)+'」给'+who
    }
    case 'flag':return '旗标 '+p.id+' → '+JSON.stringify(p.value);
    case 'clock':return '时钟 '+p.id+' '+delta;
    case 'item':return who+' · '+p.name+' '+delta;
    case 'hp':case 'san':return who+' · '+item.kind.toUpperCase()+' '+delta;
    case 'check_hint':return who+' · '+p.skill+' · '+difficulties.find(([id])=>id===p.difficulty)?.[1]+
     (p.bonus_dice?' · '+(p.bonus_dice>0?'奖励':'惩罚')+Math.abs(p.bonus_dice)+' 骰':'')
   }
   return '请刷新后核对'
  }
  async function runAssistant(action,fields,progress){
   if(s.working)return;
   s.working=progress;s.editing=false;$('.iv-cloud').textContent=progress;
   try{
    const result=await api(s,s.url,{action,...fields});
    if(keeper!==s||s.key!==keeperScope())return;
    if(action==='analyze_suggestions'){
     s.showCards=true;window.refreshRoomUsage?.()
    }else{
     const hint=result.result?.degraded?'已使用备用配图':'已更新房间氛围';
     window.showNotification?.(action==='voice_message'?'配音已就绪，点击消息旁的喇叭播放':hint,'success');
     if(action==='voice_message')void window.reloadRoomMessages?.()
    }
   }finally{
    s.working='';
    if(keeper===s&&s.key===keeperScope())await loadKeeper(s)
   }
  }
  function suggestionPanel(){
   const modes={manual:'手动',after_kp:'KP 发言后',after_player:'玩家发言后'};
   const enabled=!archived&&x.ai_enabled!==false;
   const box=group(panel(),'世界树记账建议 · '+(pending.length?'待确认 '+pending.length:modes[x.bookkeeper_mode]),
    s.showCards??!!pending.length);
   box.className='iv-ledger';
   box.ontoggle=()=>{if(box.isConnected)s.showCards=box.open};
   const tools=add(box,'div','','iv-kp-tools');
   add(tools,'small','触发方式 · '+modes[x.bookkeeper_mode]);
   if(enabled)button(tools,'立即分析本轮',()=>runAssistant('analyze_suggestions',{},'正在分析…'),'iv-primary').disabled=!!s.working;
   add(box,'small','分析计入房间用量。只会执行你勾选并确认的变更。');
   if(!pending.length)add(box,'p',cards[0]?.status==='empty'?cards[0].summary:'暂无待确认建议。');
   s.checked??=new Set();
   const valid=new Set(pending.flatMap(c=>c.items.filter(i=>i.status==='pending').map(i=>i.id)));
   for(const key of s.checked)if(!valid.has(key))s.checked.delete(key);
   for(const card of pending.filter(match)){
    const block=add(box,'section','','iv-proposal');
    add(block,'small',modes[card.trigger]+' · '+card.created_at.replace('T',' '));
    add(block,'p',card.summary,'iv-question');
    const fields={suggestion_id:card.id},checks=[];
    for(const item of card.items.filter(i=>i.status==='pending')){
     const row=add(block,'div','','iv-proposal-row'),label=suggestionLabel(item);
     if(!enabled||item.kind==='check_hint')add(row,'b',label);
     else{
      const el=tick(row,label,s.checked.has(item.id));
      checks.push([item.id,el]);
      el.onchange=()=>{if(el.checked)s.checked.add(item.id);else s.checked.delete(item.id);syncApproval()}
     }
     add(row,'small',item.reason);
     if(enabled&&item.kind==='check_hint'){
      button(row,'推送骰桌',()=>send('apply_suggestions',{...fields,item_ids:[item.id],push_check:true}));
      button(row,'忽略检定',()=>send('dismiss_suggestion',{...fields,item_ids:[item.id]}))
     }
    }
    if(!enabled)continue;
    const actions=add(block,'div','','iv-kp-tools');
    const selected=()=>checks.filter(([,el])=>el.checked).map(([id])=>id);
    const approve=checks.length?button(actions,'确认勾选落盘',async()=>{
     const ids=selected();if(!ids.length)return;
     await send('apply_suggestions',{...fields,item_ids:ids},res=>{
      if(res.remaining)alert('已执行 '+res.applied+' 项，其余 '+res.remaining+' 项请核对条件后重试。')
     })
    },'iv-primary'):null;
    function syncApproval(){if(approve)approve.disabled=!selected().length}
    syncApproval();
    button(actions,'忽略',()=>confirm('忽略本卡全部剩余建议？')&&send('dismiss_suggestion',fields))
   }
   const done=cards.filter(c=>c.status!=='pending').filter(match);
   if(done.length){
    const log=group(box,'近期分析 · '+done.length);
    for(const c of done){
     add(log,'p',c.summary);
     for(const i of c.items)add(log,'small',(i.status==='applied'?'已执行':'已忽略')+' · '+suggestionLabel(i))
    }
   }
  }
  function ambiencePanel(){
   const a=x.ambience;
   const profiles={daily:'日常',suspense:'悬疑',unease:'不安',horror:'恐怖',urgency:'紧迫',sorrow:'悲伤',awe:'庄严',aftermath:'余波'};
   const box=group(panel(),'沉浸氛围 · '+a.scene+' · '+(a.sound||profiles[a.profile]||'日常'),!!s.showAmbience);
   box.className='iv-ambience';
   box.ontoggle=()=>{if(box.isConnected)s.showAmbience=box.open};
   add(box,'small','氛围会同步给全房，音量和静音由每位玩家自己决定。');
   if(archived||x.ai_enabled===false)return;
   function hint(key,label,placeholder){
    const el=field(box,label,s[key]||'');el.placeholder=placeholder;el.maxLength=800;
    el.oninput=()=>{s[key]=el.value;s.editing=true};return el
   }
   function cue(node,label,action,fields,progress){
    button(node,label,()=>{s.showAmbience=true;return runAssistant(action,fields(),progress)}).disabled=!!s.working
   }
   if(a.music||a.ambient){
    const mood=hint('mood','氛围词','留空跟随场景，如悬疑、雷雨、篝火');
    const bar=add(box,'div','','iv-kp-tools');
    if(a.music)cue(bar,'切换配乐','ambience_music',()=>({mode:'music',mood:mood.value}),'配乐中…');
    if(a.ambient)cue(bar,'切换环境音','ambience_music',()=>({mode:'ambient',mood:mood.value}),'切换中…')
   }else add(box,'small','当前房间未开启配乐或环境音。');
   if(a.illustration){
    const image=hint('picture','画面提示','留空使用当前场景，请避免剧透');
    cue(box,'生成当前场景配图','ambience_illustration',()=>({prompt:image.value}),'绘制中…')
   }else add(box,'small','场景配图未开启。');
   if(a.voice&&a.message_id&&!a.voiced){
    cue(box,'为最近一条 KP 旁白配音','voice_message',()=>({message_id:a.message_id}),'配音中…')
   }else add(box,'small',!a.voice?'旁白配音未启用或引擎不可用。':a.voiced?'最近旁白已配音，可在聊天中重播。':'请先发送一条公开旁白。')
  }
  function assistancePage(){
   if(x.bookkeeper_mode)suggestionPanel();
   if(x.ambience)ambiencePanel();
   const prompts=[
    ['场景润色','按剧本润色当前场景，写一段可公开朗读的旁白，避免提前揭示线索。'],
    ['NPC 台词','为当前在场 NPC 拟三句台词，注明公开称呼和语气。'],
    ['检定建议','这里适合什么检定？给出难度与失败后果。'],
    ['线索梳理','梳理已知线索与待查项，分开列出已公开和仅 KP 知道的内容。']
   ];
   heading('私密 AI 参谋');
   const box=panel();
   add(box,'small','仅本房在席 KP 共享。请核对剧透。草稿需手动发送，提问计入房间用量。');
   if(x.ai_enabled===false)add(box,'p','本房已关闭 AI，仍可查看历史、纸条和备忘。');
   else if(!archived){
    const quick=add(box,'div',''),question=field(box,'向参谋提问',s.question||'',null,'area');
    question.maxLength=2000;question.placeholder='按当前场景、调查员和线索提问…';
    question.oninput=()=>{s.question=question.value;s.editing=true};
    const rules=tick(box,'检索 CoC7 规则',s.rules===true);
    rules.onchange=()=>{s.rules=rules.checked};
    for(const [label,prompt] of prompts)button(quick,label,()=>{
     question.value=s.question=prompt;rules.checked=s.rules=label==='检定建议';question.focus()
    });
    const submit=button(box,s.asking?'参谋思考中…':'私下提问',async()=>{
     if(s.asking)return;
     const value=question.value;
     if(!value.trim()){question.focus();return}
     s.asking=true;s.editing=false;submit.textContent='参谋思考中…';$('.iv-cloud').textContent='参谋思考中…';
     try{
      await api(s,s.url,{action:'advisor',question:value,rules:rules.checked});
      if(keeper===s&&s.key===keeperScope()){
       if(s.question===value)s.question='';
       window.refreshRoomUsage?.()
      }
     }finally{
      s.asking=false;
      if(keeper===s){submit.textContent='私下提问';await loadKeeper(s)}
     }
    },'iv-primary');
    submit.disabled=!!s.asking
   }
   const history=x.advisor||[];
   if(history.length&&!archived)button(box,'清空问答',()=>confirm('清空本房所有 KP 共享的参谋问答？')&&send('clear_advisor'));
   for(const row of [...history].reverse().filter(match)){
    const entry=panel();entry.classList.add('iv-advice');
    add(entry,'small',row.author_name+' · '+row.created_at.replace('T',' '));
    add(entry,'p',row.question,'iv-question');add(entry,'p',row.answer);
    if(archived)continue;
    button(entry,'填入聊天框',()=>{
     const chat=document.querySelector('#chatInput'),voice=document.querySelector('#keeperVoice');
     if(!chat||!voice)throw Error('当前无法使用聊天框');
     if(chat.value.trim()&&!confirm('覆盖尚未发送的聊天草稿？'))return;
     voice.value='narrator';chat.dataset.keeperDraft='true';chat.value=row.answer;
     show(false);chat.focus()
    });
    button(entry,'转密函',()=>draftIntel(row.answer));
    button(entry,'去道具工坊',()=>{
     if(!window.TrpgPropEditor?.open)throw Error('道具工坊尚未加载');
     if(row.answer.length>800&&!confirm('工坊的已知线索最多 800 字，仅填入前 800 字？'))return;
     show(false);window.TrpgPropEditor.open({roomId:s.room,keeperDraft:row.answer.slice(0,800)})
    })
   }
   heading('玩家秘密纸条 · '+unread+' 未读');
   if(!x.whispers?.length)add(list,'p','本分支还没有收到纸条。');
   for(const row of (x.whispers||[]).filter(match)){
    const entry=panel();
    add(entry,'b',row.sender+(row.seen_by_kp?' · 已读':' · 未读'),row.seen_by_kp?'':'iv-gold');
    add(entry,'small','　'+row.created.replace('T',' '));add(entry,'p',row.body);
    if(!archived&&!row.seen_by_kp)button(entry,'标记已读',()=>send('read_whisper',{id:row.id}));
    if(!archived&&row.can_reply)button(entry,'回复密函',()=>draftIntel('',row.uid,row.card));
    if(!row.can_reply)add(entry,'small','原收件角色卡不在场')
   }
   heading('KP 内部悄悄话');
   if(!archived){
    const compose=panel(),note=field(compose,'共享备忘',s.note||'',null,'area');
    note.maxLength=2000;note.placeholder='仅在席 KP 可见，保留最近 200 条';
    note.oninput=()=>{s.note=note.value;s.editing=true};
    button(compose,'发送悄悄话',()=>{
     const value=note.value;
     return send('note',{text:value},()=>{if(s.note===value)s.note=''})
    },'iv-primary')
   }
   for(const note of [...(x.notes||[])].reverse().filter(match)){
    const entry=panel();
    add(entry,'small',note.author_name+' · '+note.created_at.replace('T',' '));
    add(entry,'p',note.text);
    if(!archived&&note.author_id===s.user)button(entry,'删除留言',()=>confirm('删除自己的这条备忘？')&&send('delete_note',{id:note.id}))
   }
  }
  function playerControls(box,p){
   const u=p.user_id;
   if(archived)return;
   if(p.controlled){
    if(x.ai_enabled!==false)button(box,'让 TA 行动一轮',async()=>{
     if(s.acting)throw Error('已有 AI 玩家正在行动');
     s.acting=true;
     try{
      const url='/api/rooms/'+encodeURIComponent(s.room)+'/members/'+encodeURIComponent(u)+'/ai-act';
      const response=await window.TrpgApi.post(url,{}, {headers:{'X-Book-User':s.user}});
      if(!response?.success)throw Error(response?.message||'AI 玩家未能行动');
      if(s===keeper){window.refreshRoomUsage?.();await loadKeeper(s)}
     }finally{s.acting=false}
    });
    return
   }
   const d=group(box,'点名检定（推骰桌）');
   const skill=field(d,'技能或属性'),difficulty=field(d,'难度','regular',difficulties);
   const bonus=field(d,'奖惩骰','0',[['-2','惩罚 2'],['-1','惩罚 1'],['0','无'],['1','奖励 1'],['2','奖励 2']]);
   const reason=field(d,'公开理由（可选）');reason.maxLength=200;
   button(d,'推送骰桌',()=>send('request_check',{user_id:u,skill:skill.value,difficulty:difficulty.value,
    bonus_dice:Number(bonus.value),reason:reason.value},()=>window.showNotification?.('已推送骰桌，等待调查员投掷','success')))
  }
  function bagRequests(){
   const rows=x.bag_requests||[];
   if(!rows.length)return;
   heading('待裁定的背包申请 · '+rows.length);
   for(const row of rows.filter(match)){
    const box=panel();add(box,'b',row.sender);add(box,'p',row.content);
    if(archived)continue;
    const reason=field(box,'公开裁定说明（可选）');reason.maxLength=200;
    for(const [action,label] of [['bag_approve','批准结算'],['bag_reject','驳回']]){
     button(box,label,()=>send(action,{message_id:row.message_id,reason:reason.value}),action==='bag_approve'?'iv-primary':'')
    }
   }
  }
  function combatPanel(){
   const battle=x.combat;
   const title=battle?'战斗控场 · 第 '+battle.round+' 轮 · '+battle.current:'战斗控场';
   const pane=group(panel(),title,!!s.combatOpen);
   pane.ontoggle=()=>{if(pane.isConnected)s.combatOpen=pane.open};
   const turn=battle?{id:battle.id,round:battle.round,turn:battle.turn}:{};
   if(battle){
    for(const row of battle.order){
     line(pane,(row.name===battle.current?'▶ ':'')+row.name,
      'HP '+row.hp+'/'+row.max_hp+' · DEX '+row.dex+' · '+row.status)
    }
    if(!archived){
     if(battle.npc_turn){
      const targets=battle.order.filter(p=>p.name!==battle.current).map(p=>[p.name,p.name]);
      const target=field(pane,'行动目标',targets[0]?.[0],targets);
      const guns=(battle.weapons||[]).filter(v=>v.name).map(v=>[v.name,v.name]);
      const gun=guns.length?field(pane,'射击武器',guns[0][0],guns):null;
      const defense=field(pane,'近战防御','dodge',[['dodge','闪避'],['counter','反击'],['none','不防御']]);
      const maneuver=field(pane,'战技类型','disarm',[['disarm','缴械'],['trip','推倒'],['pin','压制'],['escape','脱离'],['knockout','击晕']]);
      for(const [move,label] of [['attack','攻击'],['shoot','射击'],['maneuver','战技'],['delay','延迟'],['skip','跳过本回合'],['skip_next','跳过下一回合']]){
       const b=button(pane,label,()=>send('combat_act',{...turn,actor:battle.current,move,target:target.value,
        weapon:move==='shoot'?gun?.value:'',defense:defense.value,maneuver:maneuver.value}));
       if(move==='shoot'&&!gun){b.disabled=true;b.title='当前 NPC 未携带枪械'}
      }
     }else add(pane,'small','当前为调查员回合，可在战斗面板行动。');
     const controls=add(pane,'div','');
     button(controls,'下一回合',()=>send('combat_next',turn));
     button(controls,'结束战斗',()=>confirm('结束本场战斗？')&&send('combat_end',turn))
    }
   }
   if(archived)return;
   const form=group(pane,battle?'添加参战 NPC':'选择参战角色',!battle);
   const ids=battle?[]:players.map(p=>[p.user_id,tick(form,p.card.name,true)]);
   const specs=new Map();
   function appendNPC(){
    const row=add(form,'div','','iv-npc-row'),name=field(row,'NPC 公开称呼');
    name.maxLength=60;
    const grid=add(row,'div','','iv-stat-grid');
    const stat=(label,val)=>field(grid,label,val,null,'number');
    const hp=stat('HP',10),dex=stat('DEX',50),melee=stat('格斗',40),dodge=stat('闪避',25),shoot=stat('射击',30);
    const gun=tick(row,'携带手枪 · 1D6 / 6 发');
    specs.set(row,()=>({name:name.value,hp:Number(hp.value),dex:Number(dex.value),
     skills:{格斗:Number(melee.value),闪避:Number(dodge.value),射击:Number(shoot.value)},
     weapons:gun.checked?[{name:'手枪',skill:'射击(手枪)',damage:'1D6',range:'15 yards',attacks:'1',ammo:'6'}]:[]}));
    if(specs.size>1)button(row,'移除 NPC',()=>{row.remove();specs.delete(row)});
    return name
   }
   const first=appendNPC();
   const controls=add(pane,'div','');
   if(!battle)button(controls,'再加一名 NPC',()=>{form.open=true;appendNPC().focus()});
   button(controls,battle?'拉入战斗':'开始战斗',()=>{
    const npcs=[...specs.values()].map(read=>read());
    s.combatOpen=true;
    return battle?send('combat_add',{...turn,npc:npcs[0]}):
     send('combat_start',{player_ids:ids.filter(([,el])=>el.checked).map(([id])=>id),npcs})
   },'iv-primary');
   return publicName=>{
    pane.open=form.open=s.combatOpen=true;
    first.value=publicName||'神秘人';s.editing=true;first.focus();first.select()
   }
  }
  function npcPage(){
   const enterCombat=combatPanel();
   button(list,s.here?'当前地点 · 查看全部':'全部 · 仅看在场',()=>{s.here=!s.here;drawKeeper()});
   if(!w.graph)npcForm(panel());
   for(const n of npcs.filter(match)){
    const state=n.state||{};
    if(s.here&&(!w.location||state.location!==w.location))continue;
    const box=panel(),d=group(box,n.title+' · '+placeName(state.location));
    line(d,'别名',n.aliases);line(d,'简介',n.summary);line(d,'设定',n.body);line(d,'可见性',n.visibility);
    line(d,'KP 备注',state.kp_notes??n.kp_notes);line(d,'运行状态',state);
    line(d,'幕后日程',n.plan);line(d,'目击与已知称呼',n.sightings);line(d,'对话记录',n.witnesses);
    npcForm(d,n);
    if(enterCombat)button(box,'设为参战 NPC',()=>enterCombat(state.public_name));
    button(box,'代此 NPC 发言',()=>{
     const voice=document.querySelector('#keeperVoice');
     const publicName=prompt('玩家会看到的称呼',state.public_name||'神秘人')?.trim();
     if(!voice||!publicName)return;
     voice.value='npc';voice.dataset.npc=n.id;voice.dataset.name=publicName;
     voice.options[1].text=publicName;show(false);document.querySelector('#chatInput')?.focus()
    })
   }
  }
  function worldPage(){
   combatPanel();
   heading('游戏时钟');const clock=panel();
   add(clock,'b',w.room_clock?.current||'尚未开始');
   for(const [step,label] of [['15m','+15 分钟'],['1h','+1 小时'],['day','次日']]){
    button(clock,label,()=>{
     if(!w.clock_enabled&&!confirm('本房尚未启用游戏时钟。开启时钟并推进时间？'))return;
     return send('time',{step,enable:!w.clock_enabled})
    })
   }
   heading('当前场景 · '+placeName(w.location));
   const here=panel(),current=w.nodes.find(n=>n.id===w.location);
   line(here,'原文',current?.body||current?.summary);line(here,'KP 备注',current?.kp_notes);
   line(here,'出口',w.exits);line(here,'兴趣点与编号',w.pois);
   for(const p of players)line(here,(p.team||'未编队')+' · '+p.card.name,placeName(p.location));
   const next=destination(here);
   button(here,'切换主场景',()=>send('move',{id:next.value,scope:'scene'}));
   button(here,'移动全队',()=>send('move',{id:next.value}));
   const memo=field(here,'场景备忘',w.memo,null,'area');button(here,'保存备忘',()=>send('memo',{text:memo.value}));
   if(w.graph){
    const tree=group(panel(),'定位树 · '+w.nodes.length);
    for(const n of w.nodes.filter(match)){
     const d=group(tree,n.kind+' · '+n.title+' · '+(w.node_status[n.id]||'未到达'));
     line(d,'节点',n.id);line(d,'上级',n.parent);line(d,'正文',n.body||n.summary);line(d,'KP 备注',n.kp_notes)
    }
   }
   heading('旗标与活动时钟');const controls=panel();
   for(const [key,val] of Object.entries(w.flags))button(controls,key+' · '+text(val),()=>send('flag',{id:key,value:!val}));
   const flag=field(controls,'旗标名'),value=field(controls,'值','true');
   button(controls,'写入旗标',()=>{let v=value.value;try{v=JSON.parse(v)}catch{}return send('flag',{id:flag.value,value:v})});
   for(const [key,val] of Object.entries(w.clocks)){
    const row=add(controls,'div','');add(row,'b',key+' · '+val.value+(val.threshold?'/'+val.threshold:''));
    for(const delta of [-1,1])button(row,delta===1?'+1':'−1',()=>send('clock',{id:key,delta}))
   }
   const activity=field(controls,'时钟名');button(controls,'增加一格',()=>send('clock',{id:activity.value,delta:1}));
   for(const t of w.triggers?.triggers||[])button(controls,'触发 · '+(t.label||t.title||t.id||t.trigger_id),()=>
    confirm('触发事件并向全房发放可公开的资料？')&&send('trigger',{id:t.id||t.trigger_id,publish:true}));
   button(list,'标记结局并提议进入幕间',()=>confirm('标记剧情结束？幕间结算仍需确认。')&&send('ending'),
    'iv-ending').hidden=self()?.kp_seat!=='primary'
  }
  function assetPage(){
   bagRequests();
   heading('A · 世界树线索与场景物件');
   if(!w.graph)add(list,'p','无剧本房间可使用下方道具工坊、密函与背包。');
   for(const n of [...assets.clues,...assets.objects].filter(match)){
    const box=panel(),id=n.key||n.id,d=group(box,n.title||n.name||id);
    const recipients=n.key?w.keeper_objects?.[id]:w.revealed_clues.includes(id)?n.recipients:null;
    line(box,'已知',recipients?recipients.map(name).join('、')||'全房间':'尚未揭示');
    line(d,'摘要',n.summary);line(d,'正文',n.body);line(d,'门槛',n.reveal_when);
    line(d,'交互与检定',n.interactions);line(d,'KP 备注',n.kp_notes);line(d,'场景',n.scene);
    if(n.visibility==='kp_only'){add(box,'small','仅 KP 可见');continue}
    const to=choose(box,true);button(box,'揭示',()=>send('reveal',{id,user_id:to.value}))
   }
   heading('B · 道具工坊与场景资料');
   button(list,'新建 / 编辑 / AI 起草 / 遮盖',()=>{show(false);document.querySelector('#roomPropsBtn')?.click()});
   for(const p of assets.props.filter(match)){
    const box=panel();add(box,'b',p.title);line(box,'发放范围',p.visibility);
    const to=choose(box,true);button(box,'发放道具',async()=>{
     await window.TrpgPropApi.reveal(s.room,p.id,to.value?{to:[to.value]}:{all:true});
     await loadKeeper(s)
    })
   }
   for(const t of assets.materials.filter(t=>t.visibility!=='kp_only'&&match(t)))button(list,'发放 · '+(t.display_name||t.title||t.id),async()=>{
    const res=await window.TrpgApi.post('/api/rooms/'+encodeURIComponent(s.room)+'/triggers',{trigger_id:t.id,notify_room:true});
    if(!res.success)throw Error(res.message);window.reloadRoomMessages?.()
   });
   heading('C · 私人观察');intel(panel());
   heading('D · 背包与状态');item(panel())
  }
  function playerPage(){
   for(const p of players.filter(match)){
    const box=panel(),c=p.card,u=p.user_id,v={...p.state,...p.personal?.state};
    add(box,'b',c.name+' · '+(p.online?'在线':'离线')+(p.controlled?' · 托管':''));
    line(box,p.team||'未编队',placeName(p.location));
    line(box,'HP '+(v.current_hp??c.currentHp??'—')+'   SAN '+(v.current_san??c.currentSan??'—'),
     'MP '+(v.current_mp??c.currentMp??'—')+'   幸运 '+(v.current_luck??c.currentLuck??c.attributes?.LUC??'—'));
    for(const [k,label] of Object.entries({dying:'濒死',dead:'死亡',unconscious:'昏迷',major_wound:'重伤',poisoned:'中毒',
     temporary_insanity:'临时疯狂',indefinite_insanity:'不定性疯狂',permanent_insanity:'永久疯狂'}))if(v[k])add(box,'b',label,'iv-danger');
    const d=group(box,'调查员详情与操作',!!q);
    line(d,'属性',c.attributes);line(d,'职业',c.occupationName||p.personal?.profile?.occupationName);
    line(d,'背景',c.background||p.personal?.profile?.background);line(d,'关系',c.relationships||p.personal?.profile?.relationships);
    const skills=group(d,'技能表',!!q),filter=field(skills,'检索技能'),rows=add(skills,'div','');
    const renderSkills=()=>{
     rows.replaceChildren();
     const query=filter.value.trim().toLowerCase();
     for(const [key,skill] of Object.entries(c.skills||{})){
      const name=skill?.name||key,value=skill?.value??skill?.total??skill;
      if((name+' '+text(value)).toLowerCase().includes(query))line(rows,name,value)
     }
    };
    filter.oninput=renderSkills;renderSkills();
    line(d,'装备',c.equipment);line(d,'武器',c.weapons);line(d,'近期受伤',p.personal?.injuries);
    line(d,'掌握的线索',p.clues.map(id=>assets.clues.find(n=>n.id===id)?.title||id));
    for(const letter of p.intel)line(d,letter.created+' '+letter.result,letter.text||'未通过，正文未送达');
    const delta=field(d,'调整量（减少填负数）',-1,null,'number');
    for(const stat of ['hp','san'])button(d,'调整 '+stat.toUpperCase(),()=>send(stat,{user_id:u,delta:delta.value}));
    item(d,u);intel(d,u);playerControls(box,p);
    const place=destination(d);button(d,'移动调查员',()=>send('move',{user_id:u,id:place.value}));
    const clues=assets.clues.filter(n=>n.visibility!=='kp_only').map(n=>[n.id,n.title]);
    if(clues.length){const clue=field(d,'线索',clues[0][0],clues);button(d,'单独揭示',()=>send('reveal',{id:clue.value,user_id:u}))}
   }
  }
  $('.iv-tabs').replaceChildren();
  for(const [id,label] of Object.entries({npcs:'NPC 信息',world:'世界树',assets:'线索道具',players:'玩家信息',assist:'AI 辅助'})){
   const b=button($('.iv-tabs'),label,()=>{
    s.page=id;search.value='';s.editing=false;drawKeeper();list.scrollTop=0;
    if(s.stale){s.stale=false;return loadKeeper(s)}
   },s.page===id?'on':'');
   if(id==='assist'&&alerts){b.dataset.unread=alerts;b.setAttribute('aria-label','AI 辅助 · '+attention)}
  }
  const scroll=list.scrollTop;
  list.replaceChildren();({npcs:npcPage,world:worldPage,assets:assetPage,players:playerPage,assist:assistancePage})[s.page]();
  if(!list.childElementCount)add(list,'p','暂无记录。');
  button(list,'刷新手册',()=>{s.editing=false;return loadKeeper(s)});
  list.scrollTop=scroll
 }
 function refreshKeeper(){
  if(!keeper||keeper.saving)return;
  if(keeper.editing){keeper.stale=true;$('.iv-cloud').textContent='有更新 · 可刷新';return}
  loadKeeper(keeper)
 }
 listen(window,'trpg:keeper_changed',refreshKeeper);
 listen(window,'trpg:combat-changed',e=>{
  const before=keeper?.snapshot?.extensions?.combat,next=e.detail?.state;
  if(keeper&&(!!before!==!!next?.active||(next?.active&&['round','turn','current'].some(k=>before?.[k]!==next[k]))))refreshKeeper()
 });
 listen(window,'trpg:book_changed',()=>{if(active)schedule(active,0)});
 listen(window,'trpg:kp_changed',e=>{
  const r=window.currentRoom,{active_kp_ids:ids,kp_revision:revision}=e.detail||{};
  if(!r||(e.detail?.room_id!=null&&String(e.detail.room_id)!==String(r.id))||revision<r.kp_revision)return;
  if(Array.isArray(ids)&&ids.some(id=>String(id)===uid()))return;
  // Clear before the members request completes. Ignore older room snapshots during that gap.
  revoked={room:r.id,user:uid(),revision};
  if(keeper){clearKeeper();root.hidden=true}
 });
 function personalScope(k,r,bound){
  return JSON.stringify([k,r?.scenario_id,r?.scenario_version,r?.dialogue_epoch,bound?.id||bound,
   r?.kp_control,self()?.kp_suspended,!!r?.archived])
 }
 function sync(){
  const scopeKey=keeperScope();
  if(scopeKey){
   enterKeeper(scopeKey);
   const ending=$('.iv-ending');
   if(ending)ending.hidden=self()?.kp_seat!=='primary';
   messages.disconnect();anchor=document.querySelector("#chatComposer");
   ro.disconnect();if(anchor)ro.observe(anchor);place();return
  }
  clearKeeper();
  const u=window.currentUser?.user_id,r=window.currentRoom;
  card=self()?.character_card;
  const next=u!=null&&r?.id!=null?prefix+JSON.stringify([String(u),String(r.id),String(card?.id??'')]):null;
  const scope=personalScope(next,r,card);
  if(scope!==intelScope){
   intelScope=scope;slips=paperState();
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
 // Approval can arrive with the investigator drawer open. Wait for the tab to
 // settle back on the composer, without relayout for every animated spark.
 listen(document,'transitionend',e=>{
  if(!root.contains(e.target)||(morph&&!morph.started&&e.target===$('.iv-leaf')))place()
 });
 listen(document,'animationend',e=>{
  if(!root.contains(e.target)&&!morph?.layer?.contains(e.target))place()
 });
 listen(window,'resize',place);listen(window,'scroll',place);listen(window,'trpg:room-members-rendered',e=>{
  if(e.detail?.room?.id!==window.currentRoom?.id)return;
  if(keeper||keeperScope()||!card?.id||personalScope(key,window.currentRoom,self()?.character_card)!==intelScope||
     ['profile','health','items'].includes(mode))sync();
  else{card=self()?.character_card;updateBadge()}
 });
 listen(window,'trpg:room-changed',sync);listen(window,'trpg:room-meta',sync);listen(window,'trpg:user-changed',sync);sync();
 return {unmount(){clearKeeper();messages.disconnect();clearInterval(clock);cache.forEach(s=>clearTimeout(s.timer));clearTimeout(delay);ro.disconnect();ac.abort();root.remove();cache.clear()}}
}
(window.TrpgAppPlugins||={})['investigator-book']={mountBook};
})();
