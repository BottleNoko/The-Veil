(()=>{
"use strict";
function mount(){
 const life=new AbortController(),on=(node,e,fn)=>node.addEventListener(e,fn,{signal:life.signal});
 function el(parent,tag,text,cls){
  const node=document.createElement(tag);
  if(text!=null)node.textContent=text;
  if(cls)node.className=cls;
  parent.append(node);return node
 }
 const root=el(document.body,'div',null,'dmg-screen');root.hidden=true;
 let key='',room='',uid='',screen=null,items=[],monsters=[],section=0,epoch=0,busy=false,serial=0;
 const trigger=el(root,'button','DM 手册','dmg-tab');
 trigger.type='button';trigger.setAttribute('aria-expanded','false');
 const pane=el(root,'section',null,'dmg-pane');pane.hidden=true;pane.setAttribute('aria-label','地下城主指南');
 const head=el(pane,'header');el(head,'strong','地下城主指南　DMG');el(head,'small','仅 DM 可见');
 function action(parent,title,fn,cls){
  const b=el(parent,'button',title,cls);b.type='button';
  b.onclick=async()=>{
   const session=key;
   if(!session||session!==seat()||busy)return;
   try{await fn()}catch(e){if(key===session)status.textContent=e.message||'请刷新后再试'}
  };return b
 }

 let editor=null;
 function dismissEditor(){if(editor){editor.close();editor.remove();editor=null}}
 async function explore(sid){
  const base='/api/plugins/veil-map/rooms/'+room+'/map',url=sid?base+'/prepare?scene='+encodeURIComponent(sid):base,snapshot=(await request(url))?.data;
  const m=snapshot?.map;
  if(!m?.background)throw Error('请先切换到一张地图');
  if(!snapshot.can_manage||!/^\/(?!\/)/.test(m.background))throw Error('请使用在席 DM 上传的本地底图');
  dismissEditor();
  const dialog=el(root,'dialog',null,'exp-window');editor=dialog;
  const bar=el(dialog,'header');el(bar,'strong',(sid?'开团前框选 · ':'混合探索 · ')+m.title);
  const regions=[];
  const original={...m.fog};
  const leave=()=>{if(!saving&&(!regions.length||confirm('放弃未保存的框选？')))dismissEditor()};
  action(bar,sid?'关闭':'完成',leave);
  const tools=el(dialog,'div',null,'exp-tools'),buttons=[];
  let mode=sid?'conceal':'reveal',grid=m.grid_size,ox=m.grid_offset.x,oy=m.grid_offset.y,half=Math.floor(m.bounds_cells/2);
  let fog=m.fog,drag=null,point=null,saving=false;
  for(const [key,label] of [['reveal','揭示'],['conceal','隐藏'],['auto','恢复自动']]){
   const b=action(tools,label,()=>{mode=key;buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));drag=null;paint()});
   b.setAttribute('aria-pressed',String(key===mode));buttons.push(b)
  }
  if(sid){
   action(tools,'撤销上一步',()=>{if(!saving&&regions.length){regions.pop();preview()}});
   action(tools,'保存到房间',async()=>{
    if(!ready||saving||!regions.length){hint.textContent='请先框选区域';return}
    if(snapshot.active&&!confirm('这是全桌当前地图，保存后玩家立即看到更新。确认保存？'))return;
    saving=true;
    try{
     const res=await request(url,{regions,background:m.background,active:snapshot.active,revision:m.revision});
     fog=res.fog;m.revision=res.revision;Object.assign(original,fog);
     regions.length=0;hint.textContent='已保存到本房间 · '+(snapshot.active?'已同步当前战桌':'未切换战桌，启用该图时生效');paint()
    }catch(e){hint.textContent=e.message}finally{saving=false}
   },'dmg-primary')
  }else{
  const radius=input(tools,'视野（格）','number',fog.vision_cells);
  radius.min=1;radius.max=400;
  const scope=el(tools,'select');scope.setAttribute('aria-label','探索范围');
  scope.add(new Option('个人探索','observer'));scope.add(new Option('仅共享探索记录','party'));scope.add(new Option('共享实时视野与探索记录','party_live'));scope.value=fog.scope;
  action(tools,'应用设置',()=>{
   if(!radius.value||!radius.checkValidity()){hint.textContent='请输入 1–400 的视野半径';return}
   if(scope.value==='party_live'&&fog.scope!=='party_live'&&!confirm('全队将看到彼此的视野、探索记录和可见敌人。DM 锁区仍隐藏。确认开启？'))return;
   if(scope.value==='party'&&fog.scope!=='party'&&!confirm('把所有人的探索记录合并为公共记忆？切回个人模式后不会撤回已分享部分。'))return;
   return edit({action:'settings',radius:Number(radius.value),scope:scope.value})
  });
  action(tools,'重置探索',()=>confirm('清除本场景的探索记忆及手动标记，按当前棋子位置重新计算？')&&edit({action:'reset'}));
  }
  const hint=el(dialog,'div',sid?'拖动或点击单格。红色强制隐藏，金色强制揭示，其他区域按探索显示。保存前可撤销。':'拖动框选或点击单格，松手后对全队生效。金色为揭示，红色为隐藏，未标记区域随棋子探索。','exp-note');
  const wrap=el(dialog,'div',null,'exp-board'),canvas=el(wrap,'canvas');
  const ctx=canvas.getContext('2d'),img=new Image();
  const colors={reveal:'#f3c463',conceal:'#f06558',auto:'#80d7c3'};
  let scale=1,ready=false;
  function box(x,y,w,h,color){
   const left=img.width/2+ox+x*grid,top=img.height/2+oy+y*grid;
   ctx.fillStyle=color+'63';ctx.fillRect(left,top,grid*w,grid*h);
   ctx.strokeStyle=color;ctx.lineWidth=1.5/scale;ctx.strokeRect(left,top,grid*w,grid*h)
  }
  function paint(){
   if(!ready)return;
   ctx.setTransform(scale,0,0,scale,0,0);ctx.drawImage(img,0,0);
   const n=m.bounds_cells;
   for(const k of ['reveal','conceal']){
    const bytes=atob(fog[k]||'');
    for(let i=0;i<n*n;i++)if(bytes.charCodeAt(i>>3)&(1<<(i&7)))box(i%n-half,Math.floor(i/n)-half,1,1,colors[k])
   }
   for(const t of m.tokens.filter(t=>t.kind==='pc')){
    ctx.fillStyle='#166d81';ctx.beginPath();
    ctx.arc(img.width/2+ox+(t.cell_x+.5)*grid,img.height/2+oy+(t.cell_y+.5)*grid,grid*.3,0,Math.PI*2);ctx.fill();
    ctx.strokeStyle='white';ctx.stroke()
   }
   if(drag&&point)box(Math.min(drag[0],point[0]),Math.min(drag[1],point[1]),Math.abs(drag[0]-point[0])+1,Math.abs(drag[1]-point[1])+1,colors[mode])
  }
  function cell(e){
   const r=canvas.getBoundingClientRect();
   return [Math.floor(((e.clientX-r.left)*img.width/r.width-img.width/2-ox)/grid),
           Math.floor(((e.clientY-r.top)*img.height/r.height-img.height/2-oy)/grid)]
  }
  function preview(){
   const n=m.bounds_cells;
   for(const k of ['conceal','reveal']){
    const bytes=new Uint8Array(Math.ceil(n*n/8)),raw=atob(original[k]||'');
    for(let i=0;i<bytes.length;i++)bytes[i]=raw.charCodeAt(i);
    for(const op of regions){
     const [x,y,X,Y]=op.rect;
     for(let j=Math.min(y,Y);j<=Math.max(y,Y);j++)for(let i=Math.min(x,X);i<=Math.max(x,X);i++){
      const index=(j+half)*n+i+half;
      if(k===op.mode)bytes[index>>3]|=1<<(index&7);else bytes[index>>3]&=~(1<<(index&7))
     }
    }
    fog[k]=btoa(String.fromCharCode(...bytes))
   }
   hint.textContent=regions.length?'有 '+regions.length+' 处修改待保存 · 红色隐藏，金色揭示':'尚未修改';
   paint()
  }
  async function edit(data){
   if(saving||editor!==dialog||!ready)return;
   saving=true;hint.textContent='正在同步…';
   try{
    const res=await request(base+'/exploration',{...data,scene_id:m.scene_id,revision:m.revision});
    m.revision=res.revision;fog=res.fog;
    hint.textContent='已同步 · 金色揭示，红色隐藏，蓝点为角色。恢复自动后按视野及已有记忆显示。';paint()
   }catch(e){hint.textContent=e.message}
   finally{saving=false}
  }
  canvas.onpointerdown=e=>{if(!ready||saving||drag||e.button!==0)return;canvas.setPointerCapture(e.pointerId);drag=point=cell(e);paint()};
  canvas.onpointermove=e=>{if(drag&&canvas.hasPointerCapture(e.pointerId)){point=cell(e);paint()}};
  canvas.onpointerup=e=>{
   if(!drag||!canvas.hasPointerCapture(e.pointerId))return;
   const rect=[...drag,...cell(e)];drag=point=null;paint();
   if(!sid)return edit({action:mode,rect});
   if(regions.length>=100){hint.textContent='请先保存当前 100 处修改';return}
   regions.push({mode,rect:rect.map(x=>Math.max(-half,Math.min(m.bounds_cells-half-1,x)))});preview()
  };
  canvas.onpointercancel=()=>{drag=point=null;paint()};
  dialog.oncancel=e=>{e.preventDefault();leave()};
  img.onload=()=>{scale=Math.min(1,2400/Math.max(img.width,img.height));canvas.width=Math.round(img.width*scale);canvas.height=Math.round(img.height*scale);ready=true;paint()};
  img.onerror=()=>{hint.textContent='底图读取失败，请检查场景或重新上传。'};
  img.src=m.background;dialog.showModal()
 }


 on(window,'veil:prepare-map',e=>{
  if(!key || key!==seat() || String(e.detail)!==decodeURIComponent(room))return;
  e.preventDefault();pane.hidden=false;trigger.setAttribute('aria-expanded','true');section=0;
  refresh().catch(err=>{status.textContent=err.message})
 });
 function close(){suggestion=null;cancelPick();dismissEditor();pane.hidden=true;trigger.setAttribute('aria-expanded','false');body.replaceChildren();serial++}
 action(head,'刷新',()=>refresh());action(head,'关闭',close);
 const nav=el(pane,'nav'),status=el(pane,'div','','dmg-status'),body=el(pane,'div','','dmg-content');
 const icons=['fort-awesome','shield','cube','users','book','search'];
 const tabs=['场景','战斗','检定','队伍','剧本','速查'].map((label,i)=>action(nav,label,()=>{section=i;render()}));
 tabs.forEach((b,i)=>{const icon=document.createElement('i');icon.className='fa fa-'+icons[i];icon.setAttribute('aria-hidden','true');b.prepend(icon)});
 let suggestion=null;
 function seat(){
  const r=window.currentRoom,u=window.currentUser?.user_id;
  const m=r?.members?.find(x=>String(x.user_id)===String(u)&&x.status!=='removed'&&x.is_active!==false);
  return u!=null&&r?.id!=null&&r.ruleset_id==='dnd5e'&&r.kp_control==='human_assisted'&&!r.invisible_view&&
   ['primary','assistant'].includes(m?.kp_seat)?JSON.stringify([u,r.id,m.kp_seat,r.kp_revision,r.scenario_version,r.archived]):''
 }
 function position(){
  const composer=document.getElementById('chatComposer'),rect=composer?.getBoundingClientRect();
  root.hidden=!key||!rect?.width||rect.top<40||rect.top>innerHeight||getComputedStyle(composer).visibility==='hidden';
  if(root.hidden){if(!pane.hidden)close();return}
  root.style.right=Math.max(6,innerWidth-rect.right+10)+'px';
  root.style.bottom=Math.max(4,innerHeight-rect.top+3)+'px';
  pane.style.maxHeight=Math.max(120,rect.top-54)+'px';
 }
 const observer=new ResizeObserver(position);
 function sync(){
  const next=seat();
  if(next!==key){
   epoch++;key=next;close();screen=null;items=[];monsters=[];status.textContent='';busy=false;section=0;
   room=encodeURIComponent(window.currentRoom?.id||'');uid=String(window.currentUser?.user_id||'');
  }
  observer.disconnect();const composer=document.getElementById('chatComposer');
  if(composer&&key)observer.observe(composer);position()
 }
 async function request(url,data){
  const stamp=epoch;
  if(!key||key!==seat())throw Error('主持席位已变化');
  const upload=data instanceof FormData;
  const res=await fetch(url,{method:data?'POST':'GET',headers:{...(upload?{}:{'Content-Type':'application/json'}),
    'X-CSRF-Token':window.currentUser.csrf_token||'','X-Book-User':uid},cache:'no-store',signal:life.signal,
    body:upload?data:data?JSON.stringify(data):undefined});
  const result=await res.json().catch(()=>null);
  if(stamp!==epoch||seat()!==key)throw Error('房间已变化');
  if(res.status===403||res.status===401){close();screen=null;throw Error('请核对主持席位')}
  if(!res.ok||!result||result.success===false)throw Error(result?.message||result?.error||'操作失败，请刷新核对');
  return result
 }
 const artApi=()=>'/api/plugins/veil-map/rooms/'+room+'/originals';
 const api=()=>'/api/plugins/dnd5e-dmg/rooms/'+room;
 async function refresh(){
  const id=++serial;status.textContent='正在读取房间…';body.replaceChildren();screen=null;
  const [snap,panels,catalog,originals]=await Promise.all([request(api()),request('/api/plugins/dnd5e-vtt/panels?room='+room).catch(()=>null),
    monsters.length?{monsters}:request(api()+'?catalog=monsters').catch(()=>({monsters:[]})),request(artApi())]);
  if(id!==serial||pane.hidden)return;
  screen=snap;screen.originals=originals.items||[];items=panels?.data?.panels?.find(p=>p.id==='scenes')?.items||[];monsters=catalog.monsters;render()
 }
 async function save(data,url=api()){
  if(busy||!screen||screen.archived)return;
  const stamp=epoch;busy=true;status.textContent='正在执行…';
  try{
   const reply=await request(url,data);
   if(epoch===stamp&&!pane.hidden){
    await refresh();
    if(data?.dmg_turn&&stamp===epoch&&section===1&&screen){
     const res=reply?.data?.result;
     const msg=el(body,'div',res?.summary||reply?.message||'行动已提交，请查看战报','dmg-card');
     if(res?.awaiting||res?.pending||reply?.data?.ai_dm_handoff?.awaiting)el(msg,'div','等待豁免或反应，请在战桌完成。');
     body.prepend(msg);body.scrollTop=0
    }
   }
  }
  finally{if(stamp===epoch)busy=false}
 }
 trigger.onclick=()=>{if(!pane.hidden)return close();if(!key||key!==seat())return;
  pane.hidden=false;trigger.setAttribute('aria-expanded','true');refresh().catch(e=>{status.textContent=e.message})};
 function input(parent,label,type='text',value=''){
  const wrap=el(parent,'label',label),field=el(wrap,'input');field.placeholder=label;field.type=type;field.value=value;return field
 }
 function display(v){return v??'—'}
 function scenes(){
  const scene=screen.notes.find(m=>String(m.id)===String(screen.location));
  if(scene){
   el(body,'h3',scene.title,'folio-title');
   if(/炉火边的委托/.test(scene.title))el(body,'div',null,'folio-tavern').setAttribute('aria-hidden','true');
   el(body,'p',scene.text,'folio-story');
   if(!screen.archived){
    const rows=sceneChecks(scene);
    if(rows.length){
     const group=el(body,'section',null,'folio-checks');
     el(group,'h3','场景检定');
     for(const entry of rows){
      const row=el(group,'div');
      el(row,'strong',entry.skill.replace(/检定$/,''));
      el(row,'span','DC '+entry.dc);
      action(row,'推送检定',()=>{suggestion=entry;section=2;render()})
     }
    }
   }
  }
  if(!screen.archived){
   const bar=el(body,'div',null,'folio-actions');action(bar,'管理视野',()=>explore(),'dmg-primary');
   el(body,'small','自动跟随棋子探索。可在当前底图上框选揭示、隐藏或恢复自动。');
   const file=el(body,'input');file.type='file';file.accept='image/png,image/jpeg,image/webp';file.hidden=true;
   action(bar,'上传地图',()=>file.click(),'folio-upload');
   file.onchange=async()=>{
    const image=file.files[0];file.value='';
    if(!image||!confirm('将「'+image.name+'」存入本房间并框选隐藏区？不会切换战桌。'))return;
    try{
     const url='/api/plugins/veil-map/rooms/'+room+'/map',current=await request(url);
     const form=new FormData();form.append('file',image);form.append('request_id',Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join(''));
     form.append('revision',String(current.data.map.revision));form.append('new_scene','1');
     form.append('prepare','1');
     const result=await request(url+'/import',form);
     await refresh();
     await explore(result.data.map.scene_id)
    }catch(e){status.textContent=e.message}
   }
  }
  if(screen.originals.length){
   el(body,'h3','原书附图 · 仅 DM 预览');
   const relevant=r=>r.scenes.includes(String(screen.location));
   for(const item of screen.originals.slice().sort((a,b)=>Number(relevant(b))-Number(relevant(a)))){
    const row=el(body,'div',null,'dmg-card');
    const details=el(row,'details');el(details,'summary',(relevant(item)?'当前地点 · ':'')+item.title);
    const img=el(details,'img',null,'dmg-preview');img.src=item.thumb;img.alt=item.title;
    el(details,'p','开图后按探索范围显示。手绘线条不会自动变成阻挡视线的墙。');
    if(!screen.archived)action(details,'开团前框选',()=>explore('original-'+item.scene_id));
    if(item.active)el(details,'small','当前底图');
    else if(!screen.archived)action(details,'按探索范围切换战桌',()=>confirm('按探索范围切换到「'+item.title+'」？')&&save({publish:true,scene_id:item.scene_id},artApi()),'dmg-primary')
   }
  }
  el(body,'h3','战桌底图');el(body,'small','切换底图对全桌生效，不推进剧情。');
  if(!items.length&&!screen.originals.length)el(body,'p','当前没有可切换的底图。');
  for(const item of items.filter(r=>!String(r.scene_id).startsWith('original-source'))){
   const row=el(body,'div',null,'dmg-row');
   if(typeof item.thumb==='string'&&/^\/(?!\/)/.test(item.thumb)){const img=el(row,'img');img.src=item.thumb;img.alt='';img.loading='lazy'}
   el(row,'strong',item.title);
   if(!screen.archived&&item.scene_id)action(row,'框选隐藏区',()=>explore(item.scene_id));
   if(item.active)el(row,'small','当前');
   else if(!screen.archived)action(row,'切换',()=>confirm('将全桌底图切换到「'+item.title+'」？')&&
    save({},'/api/plugins/dnd5e-vtt/rooms/'+room+'/scenes/'+encodeURIComponent(item.scene_id)+'/activate'))
  }
 }
 async function formation(players,npcs){
  const result=(await request('/api/plugins/veil-map/rooms/'+room+'/map')).data,m=result.map;
  if(!result.can_manage)throw Error('请由当前主持人布阵');
  const tokens=m.tokens||[],units=[],grid=m.grid_size,half=Math.floor(m.bounds_cells/2);
  for(const id of players){
   const t=tokens.find(t=>t.kind==='pc'&&String(t.owner_user_id)===String(id));
   if(!t)throw Error('玩家棋子尚未就绪，请刷新');
   units.push({uid:id,name:screen.party.find(p=>p.id===id).name,t,x:t.cell_x,y:t.cell_y,w:t.w,h:t.h})
  }
  for(const npc of npcs)units.push({npc,name:npc.name,w:1,h:1});
  let fixed=tokens.filter(t=>!units.some(u=>u.t===t));
  dismissEditor();
  const dlg=editor=el(root,'dialog',null,'exp-window');
  const header=el(dlg,'header');el(header,'strong','战斗布置 · 核对站位');
  action(header,'返回名单',dismissEditor);
  const tools=el(dlg,'div',null,'exp-tools');
  const list=el(tools,'select');list.setAttribute('aria-label','待布置棋子');
  const info=el(dlg,'div','滚轮缩放，拖动平移，点击格子调整站位。敌人可点空格放置，或点已有 NPC 绑定。','exp-note');
  const wrap=el(dlg,'div',null,'exp-board'),board=el(wrap,'canvas'),ctx=board.getContext('2d');
  const bottom=el(dlg,'div',null,'exp-tools');
  const summary=el(bottom,'strong');
  const submit=action(bottom,'确认开战',async()=>{
   const formation={confirmed:true,revision:m.revision,scene_id:m.scene_id,players:{}};
   const enemies=[];
   for(const u of units){
    if(!Number.isInteger(u.x)||!Number.isInteger(u.y))return;
    if(u.uid)formation.players[u.uid]={x:u.x,y:u.y};
    else enemies.push({...u.npc,placement:{x:u.x,y:u.y,token:u.token}})
   }
   submit.disabled=true;
   try{
    await save({action:'combat_start',player_ids:players,npcs:enemies,formation});
    if(editor===dlg)dismissEditor()
   }catch(e){info.textContent=e.message+' · 可返回名单重新载入战桌';submit.disabled=false}
  },'dmg-primary');
  let current=0,ready=false;
  const img=new Image(),size=m.bounds_cells,cell=Math.min(60,3200/size),origin=half*cell;
  board.width=board.height=Math.round(size*cell);
  const pos=(x,y)=>[origin+x*cell,origin+y*cell];
  let magnify=1,pan=null,suppress=false;
  wrap.style.cssText='overflow:auto;display:block;height:58dvh;overscroll-behavior:contain;touch-action:none';
  board.style.cssText='display:block;max-height:none;max-width:none;margin:auto;touch-action:none';
  action(tools,'适应',()=>resize(1));
  const scaleLabel=el(tools,'span');
  function resize(value,px,py){
   const r=wrap.getBoundingClientRect(),before=board.getBoundingClientRect();
   const x=px??r.left+wrap.clientWidth/2,y=py??r.top+wrap.clientHeight/2;
   const fx=(x-before.left)/(before.width||1),fy=(y-before.top)/(before.height||1);
   magnify=Math.max(1,Math.min(12,value));
   const side=Math.round(Math.min(r.width,r.height)*magnify);
   board.style.width=board.style.height=side+'px';
   board.style.marginTop=Math.max(0,(wrap.clientHeight-side)/2)+'px';
   const after=board.getBoundingClientRect();
   wrap.scrollLeft+=after.left+after.width*fx-x;wrap.scrollTop+=after.top+after.height*fy-y;
   scaleLabel.textContent=Math.round(magnify*100)+'%';
  }
  action(tools,'−',()=>resize(magnify/1.3));
  action(tools,'＋',()=>resize(magnify*1.3));
  wrap.addEventListener('wheel',e=>{
   e.preventDefault();e.stopPropagation();
   resize(magnify*Math.exp(-Math.max(-250,Math.min(250,e.deltaY*(e.deltaMode?16:1)))*.002),e.clientX,e.clientY)
  },{passive:false});
  board.onpointerdown=e=>{
   if(e.button!==0&&e.button!==1)return;
   suppress=false;pan={id:e.pointerId,x:e.clientX,y:e.clientY,left:wrap.scrollLeft,top:wrap.scrollTop};
   board.setPointerCapture(e.pointerId)
  };
  board.onpointermove=e=>{
   if(!pan||pan.id!==e.pointerId)return;
   const dx=e.clientX-pan.x,dy=e.clientY-pan.y;
   if(!suppress&&Math.hypot(dx,dy)<5)return;
   suppress=true;wrap.scrollLeft=pan.left-dx;wrap.scrollTop=pan.top-dy
  };
  board.onpointerup=board.onpointercancel=()=>{pan=null};

  function paint(){
   ctx.fillStyle='#152127';ctx.fillRect(0,0,board.width,board.height);
   if(ready)ctx.drawImage(img,origin-(img.width/2+m.grid_offset.x)*cell/grid,origin-(img.height/2+m.grid_offset.y)*cell/grid,img.width*cell/grid,img.height*cell/grid);
   ctx.strokeStyle=ready?'#7f623782':'#93afb450';ctx.lineWidth=1.4;
   ctx.beginPath();
   for(let i=0;i<=size;i++){
    ctx.moveTo(i*cell,0);ctx.lineTo(i*cell,board.height);ctx.moveTo(0,i*cell);ctx.lineTo(board.width,i*cell)
   }
   ctx.stroke();
   function token(x,y,w,h,name,color,active){
    if(x==null)return;
    const [a,b]=pos(x,y),width=w*cell,height=h*cell;
    ctx.fillStyle=color;ctx.fillRect(a+2,b+2,width-4,height-4);
    ctx.lineWidth=active?5:2;ctx.strokeStyle=active?'#ffda66':'#fff9';ctx.strokeRect(a+2,b+2,width-4,height-4);
    ctx.fillStyle='#fff';ctx.textAlign='center';ctx.textBaseline='middle';ctx.font='bold '+Math.round(cell*.53)+'px sans-serif';
    ctx.fillText(name,a+width/2,b+height/2,width*.92)
   }
   for(const t of fixed)token(t.cell_x,t.cell_y,t.w,t.h,t.name.slice(0,2),'#64665d',false);
   list.replaceChildren();
   units.forEach((u,i)=>{
    list.add(new Option((u.uid?'玩家 ':'敌人 ')+u.name+' · '+(u.x==null?'待放置':(u.token?'已选棋子 ':'')+'('+u.x+', '+u.y+')'),i));
    token(u.x,u.y,u.w,u.h,u.uid?u.name.slice(0,2):String(i-players.length+1),u.uid?'#18698c':'#ac4134',current===i)
   });
   list.value=String(current);
   const count=units.filter(u=>u.x!=null).length;
   summary.textContent=players.length+' 名玩家 · '+npcs.length+' 名敌人　已定位 '+count+'/'+units.length;
   submit.disabled=dlg.stale||count!==units.length
  }
  list.onchange=()=>{current=+list.value;paint()};
  const overlap=(x,y,w,h,a,b,c,d)=>x<a+c&&x+w>a&&y<b+d&&y+h>b;
  board.onclick=e=>{
   if(suppress)return;
   const r=board.getBoundingClientRect(),x=Math.floor((e.clientX-r.left)*size/r.width)-half,y=Math.floor((e.clientY-r.top)*size/r.height)-half;
   const u=units[current],t=fixed.find(t=>overlap(x,y,1,1,t.cell_x,t.cell_y,t.w,t.h));
   const borrow=t&&!u.uid&&t.kind==='npc'&&!t.combat&&!t.owner_user_id;
   const w=borrow?t.w:u.uid?u.w:1,h=borrow?t.h:u.uid?u.h:1;
   const a=borrow?t.cell_x:x,b=borrow?t.cell_y:y;
   if(a+w>size-half||b+h>size-half||fixed.some(f=>!(borrow&&t===f)&&overlap(a,b,w,h,f.cell_x,f.cell_y,f.w,f.h))||
      units.some(v=>u!==v&&v.x!=null&&overlap(a,b,w,h,v.x,v.y,v.w,v.h))){
    info.textContent='该位置已被占用或越界，请换一个格子。';return
   }
   u.edited=true;Object.assign(u,{x:a,y:b,w,h,token:borrow?t.id:null});
   info.textContent=u.name+' 已'+(borrow?'选中 '+t.name:'放置于 ('+a+', '+b+')')+' · 确认前只对你可见';
   if(current<units.length-1)current++;
   paint()
  };
  if(m.background&&/^\/(?!\/)/.test(m.background)){
   img.onload=()=>{ready=true;paint()};img.onerror=()=>{info.textContent='底图加载失败，可返回名单重试，或在网格布阵'};img.src=m.background
  }
  dlg.syncBoard=async()=>{
   const fresh=(await request('/api/plugins/veil-map/rooms/'+room+'/map')).data.map;
   if(editor!==dlg||busy)return;
   if(fresh.scene_id!==m.scene_id||fresh.grid_size!==m.grid_size||fresh.bounds_cells!==m.bounds_cells||
     fresh.background!==m.background||JSON.stringify(fresh.grid_offset)!==JSON.stringify(m.grid_offset)){
    info.textContent='场景已切换，请返回名单重新布置';dlg.stale=true;submit.disabled=true;return
   }
   if(m.revision===fresh.revision)return;
   for(const u of units){
    const t=fresh.tokens.find(t=>t.id===(u.t?.id||u.token));
    if(u.uid&&t){u.t=t;if(!u.edited){u.x=t.cell_x;u.y=t.cell_y}}
    if(u.token&&(!t||t.cell_x!==u.x||t.cell_y!==u.y)){u.token=null;u.x=u.y=null}
   }
   fixed=fresh.tokens.filter(t=>!units.some(u=>u.t===t));
   m.revision=fresh.revision;paint();info.textContent='战桌已同步，请核对站位后确认。'
  };
  dlg.oncancel=e=>{e.preventDefault();dismissEditor()};paint();dlg.showModal();resize(1)
 }


  let dmPick=null;
 function cancelPick(){
  if(dmPick)dmPick.bar.remove();
  dmPick=null
 }
 function startPick(box,x,data){
  cancelPick();
  const bar=el(box,'div',null,'dmg-card'),note=el(bar,'strong',x.name+' · 请点击地图棋子');
  const picks=new Set(),multi=x.scope==='多目标';
  const submit=async()=>{
   if(!picks.size||busy)return;
   if(multi)data.targets=[...picks];
   cancelPick();
   try{await save(data,'/api/plugins/dnd5e/rooms/'+room+'/combat/action')}catch(e){status.textContent=e.message}
  };
  dmPick={bar,data,choose(t){
   const name=t.combat.combatant_name;
   if(data.kind==='attack'&&name===data.actor){note.textContent='请选择其他棋子';return}
   if(busy)return;
   if(!multi){data.target=name;data.target_token=t.id}
   data.target_tokens=data.target_tokens||Object.create(null);
   data.target_tokens[name]=t.id;
   if(multi&&picks.has(name)){picks.delete(name);delete data.target_tokens[name]}else picks.add(name);
   if(multi)note.textContent=x.name+' · '+([...picks].join('、')||'请点击地图棋子');
   else submit()
  }};
  if(multi)action(bar,'确认施放',submit);
  action(bar,'取消瞄准',cancelPick);bar.scrollIntoView({block:'nearest'})
 }
 on(window,'veil:dm-target',e=>{
  if(!dmPick)return;
  const t=e.detail.token;
  if(!dmPick.bar.isConnected||pane.hidden||section!==1||room!==String(e.detail.room)||key!==seat()){
   cancelPick();return
  }
  if(t.combat.combat_id!==dmPick.data.dmg_turn.id){cancelPick();return}
  e.preventDefault();
  dmPick.choose(t)
 });


 function battle(staging=false){
  const b=screen.battle;
  if(!b&&!staging&&!screen.archived){
   el(body,'h3','战斗准备');
   el(body,'p','先选择参战玩家，添加敌人，再到地图核对各自的起始位置。确认开战后才会掷先攻。');
   action(body,'进入战斗布置',()=>{body.replaceChildren();battle(true)},'dmg-primary');return
  }
  const livePanel=el(body,'section',null,'be-live');
  const selected=[];
  const paintOrder=()=>{
   const b=screen.battle;
   livePanel.replaceChildren();
  el(livePanel,'h3',b?'先攻顺序 · 第 '+b.round+' 轮':'选择参战角色');
  screen.order.forEach((p,i)=>el(livePanel,'div',(i===b.turn?'▶ ':'')+display(p.initiative)+'　'+p.name+'　HP '+display(p.hp)+' / '+display(p.max)+'　AC '+display(p.ac),'dmg-card'));
  if(screen.archived)return;

  if(b){
   for(const [i,p] of screen.order.entries()){
    if(!p.card)continue;
    const now=i===b.turn,box=el(livePanel,'details',null,'dmg-card');box.open=now;
    el(box,'summary',p.name+' · '+(now?'本回合行动':'查看怪物卡'));
    const c=p.card;
    el(box,'div',[c.profile?.identity,'速度 '+c.speed+' 尺',c.profile?.movement,c.profile?.senses,c.profile?.languages,c.profile?.cr,c.profile?.traits].filter(Boolean).join(' · '));
    el(box,'div',['str','dex','con','int','wis','cha'].map((k,i)=>['力','敏','体','智','感','魅'][i]+' '+(c.abilities?.[k]??'—')).join('　'));
    el(box,'small',Object.entries(c.skills||{}).map(([k,v])=>k+' '+v).join(' · '));
    const opts=[...c.attacks.map(x=>({kind:'attack',name:x.name+' · '+(x.kind==='ranged'?'远程':'近战')+' '+x.damage_dice+(x.damage_bonus? (x.damage_bonus>0?'+':'')+x.damage_bonus:''),id:x.id||x.name})),...c.moves];
    for(const x of opts){
     const slot=c.slots?.[x.level],txt=x.name+(x.scope?' · '+x.scope:'')+(slot?' · '+x.level+' 环 '+(slot.max-slot.used)+'/'+slot.max:'');
     if(['反应触发','手动裁定'].includes(x.scope)){
      const note=el(box,'details');el(note,'summary',txt);el(note,'div',x.text||'请依据规则裁定');
      if(now && x.scope==='手动裁定')action(note,'在战桌选择效果',()=>{
       const evt=new CustomEvent('veil:manual-spell',{cancelable:true,detail:{room:decodeURIComponent(room),actor:p.name,id:x.id}});
       if(!window.dispatchEvent(evt))close();
       else throw Error('请在当前行动者的战桌法术栏选择可用法术')
      })
      continue
     }
     if(!now||x.kind==='manual'){el(box,'div',txt+(x.kind==='manual'?' · 手动裁定 '+(x.text||''):''));continue}
     action(box,txt,async()=>{
      const data={kind:x.kind,actor:p.name,dmg_turn:b,request_id:Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')};
      if(x.kind==='attack')data.weapon=x.id;
      if(x.kind==='spell'){
       data.spell=x.id;
       if(x.scope==='自身')data.target=p.name;
      }
      if(x.kind==='tactical'){
       data.action=x.id;
       if(x.id==='shove')data.mode=confirm('推倒目标？取消则推开 5 尺。')?'prone':'push';
       if(x.id==='ready'){data.trigger=prompt('触发条件');if(!data.trigger)return;data.readied_action=prompt('预备动作');if(!data.readied_action)return}
      }
      if(x.kind==='attack'||(x.kind==='spell'&&x.scope!=='自身')||
         (x.kind==='tactical'&&['shove','grapple','help','stabilize'].includes(x.id))){
       startPick(box,x,data);return
      }
      await save(data,'/api/plugins/dnd5e/rooms/'+room+'/combat/action')
     },'be-use')
    }
   }

   const tools=el(livePanel,'div',null,'dmg-row');
   action(tools,'下一回合',()=>save({...b,action:'combat_next'}));
   action(tools,'结束战斗',()=>confirm('结束本场战斗并撤下敌方棋子？')&&save({...b,action:'combat_end'}))
  }else for(const p of screen.party){
   const c=input(livePanel,p.name,'checkbox');c.checked=true;selected.push([p.id,c])
  }
  };
  livePanel.updateOrder=paintOrder;paintOrder();
  if(screen.archived)return;
  const roster=[],queue=el(body,'div');
  function showRoster(){
   queue.replaceChildren();
   if(!roster.length)return;
   el(queue,'h3','待布置敌人 · '+roster.length);
   for(const row of roster){
    const bar=el(queue,'div',null,'dmg-row');el(bar,'strong',row.name+' · HP '+row.hp+' / AC '+row.card.ac);
    action(bar,'移除',()=>{roster.splice(roster.indexOf(row),1);showRoster()})
   }
   action(queue,'布置玩家与敌人',()=>{
    const ids=selected.filter(x=>x[1].checked).map(x=>x[0]);
    if(!ids.length)throw Error('请至少选择一名参战角色');
    return formation(ids,roster)
   },'dmg-primary')
  }
  el(body,'h3','怪物手册 · '+monsters.length+' 项');
  if(!monsters.length)el(body,'p','怪物资料未加载，请刷新重试，或手动填写敌人。');
  const search=input(body,'按中英文名称或类型搜索'),list=el(body,'select');
  list.setAttribute('aria-label','怪物类型');
  const preview=el(body,'small'),paper=el(body,'section',null,'beast'),stats={},fields={};
  const grid=(p,k=2)=>el(p,'div',null,'be-grid be-'+k);
  const title=t=>el(paper,'h4',t);
  const line=()=>el(paper,'hr');
  const name=input(paper,'敌人公开称呼');name.className='be-name';
  const field=(p,k,t)=>fields[k]=input(p,t);
  field(paper,'identity','体型 · 类型 · 阵营');
  line();
  const basics=grid(paper,3),ac=input(basics,'护甲 AC','number',10),hp=input(basics,'HP','number',10),speed=input(basics,'速度（尺）','number',30);
  const extra=grid(paper);field(extra,'formula','生命骰');field(extra,'movement','其他速度');
  line();
  const six=grid(paper,6);
  for(const [k,t] of Object.entries({str:'力量',dex:'敏捷',con:'体质',int:'智力',wis:'感知',cha:'魅力'})){
   const f=stats[k]=input(six,t,'number',10),out=el(f.parentElement,'strong');
   f.oninput=()=>{const mod=Math.floor((Number(f.value)-10)/2);out.textContent=(mod>=0?'+':'')+mod};f.oninput()
  }
  line();
  const meta=grid(paper);
  field(meta,'senses','感官');field(meta,'languages','语言');field(meta,'cr','挑战等级 / XP');field(meta,'traits','特性');
  const native=el(paper,'div',null,'be-native');
  title('技能');
  const skills=el(paper,'div'),moves=[];
  function addSkill(n='',v=0){
   const row=el(skills,'div',null,'be-skill');
   const f=input(row,'技能名','text',n);input(row,'加值','number',v);
   action(row,'移除',()=>row.remove());if(!n)f.focus()
  }
  action(paper,'＋ 添加技能',()=>addSkill());
  title('动作与法术');
  const tools=grid(paper),picker=el(paper,'div'),tray=el(paper,'div'),casting=el(paper,'div');
  const hit=input(casting,'施法加值（豁免 DC = 8 + 加值）','number',4),levels=grid(casting,3);
  casting.hidden=true;
  function sync(){
   const spells=moves.filter(m=>m.mode==='spell');
   casting.hidden=!spells.length;
   const lvl=new Set(spells.map(m=>m.level).filter(Boolean));
   for(const f of [...levels.querySelectorAll('input')])if(!lvl.has(+f.dataset.level))f.parentElement.remove();
   for(const k of lvl)if(!levels.querySelector('[data-level="'+k+'"]'))input(levels,k+' 环位（共享）','number',1).dataset.level=k
  }
  function add(x){
   if(x.id&&moves.some(m=>m.id===x.id&&m.mode===x.mode))throw Error('该条目已经添加');
   const m={...x},row=el(tray,'div',null,'be-move');moves.push(m);
   const bar=el(row,'div',null,'be-bar');
   el(bar,'strong',m.mode==='spell'?m.level+' 环 · '+m.name+' · '+m.scope:m.mode==='tactical'?'战术 · '+m.name:m.source?'来自 '+m.source:m.mode==='manual'?'手动裁定':'自定义攻击');
   action(bar,'移除',()=>{moves.splice(moves.indexOf(m),1);row.remove();sync()});
   if(['spell','tactical'].includes(m.mode)){
    const details=el(row,'details');el(details,'summary','规则说明');el(details,'div',m.text||'详见规则表')
   }else{
    const edit=grid(row),manual=m.mode==='manual';
    const f=input(edit,manual?'动作名':'攻击名称','text',m.name||'');
    f.oninput=()=>m.name=f.value;
    if(manual){
     const note=input(edit,'效果（选填）');note.oninput=()=>m.text=note.value
    }else{
     const dice=input(edit,'伤害','text',m.damage||'');dice.placeholder='1d6+2 或 5';dice.oninput=()=>m.damage=dice.value;
     const mode=el(el(edit,'label','攻击模式'),'select');
     mode.add(new Option('近战','melee'));mode.add(new Option('远程','ranged'));mode.value=m.mode;mode.onchange=()=>m.mode=mode.value;
     const bonus=input(edit,'命中加值','number',m.bonus??4);bonus.oninput=()=>m.bonus=Number(bonus.value)
    }
    if(!m.name)f.focus()
   }
   sync();picker.replaceChildren();row.scrollIntoView({block:'nearest'})
  }
  action(tools,'＋ 添加攻击',()=>add({mode:'melee'}));
  action(tools,'＋ 添加动作',()=>add({mode:'manual'}));
  let library;
  const aliases={Bite:'撕咬',Bites:'群咬',Rend:'撕裂',Claw:'爪击',Slam:'猛击',Gore:'角刺',Scratch:'抓挠',Hooves:'蹄击',Tail:'尾击',Longbow:'长弓',Ram:'冲撞',Beak:'啄击',Javelin:'标枪',Sting:'蜇刺',Talons:'利爪',Shortsword:'短剑',Scimitar:'弯刀',Pseudopod:'伪足','Heavy Crossbow':'重弩',Tentacle:'触手',Spear:'矛'};
  async function openTable(spell){
   library=library||await request(api()+'?catalog=tables');
   const entries=spell?library.spells:library.moves;
   picker.replaceChildren();
   const q=input(picker,spell?'搜索法术 · 名称或环级':'搜索动作 · 名称或怪物'),sel=el(picker,'select'),desc=el(picker,'div');
   sel.setAttribute('aria-label','知识库结果');
   function select(){
    const x=entries[sel.value];
    desc.textContent=!x?'暂无匹配条目':spell?x.scope+' · '+(x.text||x.range||'详见规则表'):x.text||[x.source,x.mode==='melee'?'近战':'远程','命中 '+x.bonus,'伤害 '+x.damage,x.dtype].join(' · ');
    send.disabled=!x
   }
   const bar=grid(picker),send=action(bar,'导入到怪物卡',()=>{
    const x=entries[sel.value];add(spell?{...x,mode:'spell'}:{...x,name:aliases[x.name]||x.name})
   });action(bar,'取消',()=>picker.replaceChildren());
   sel.onchange=select;
   q.oninput=()=>{
    sel.replaceChildren();
    entries.forEach((x,i)=>{
     const label=(spell?x.level+'环':x.source||'战术')+' · '+(aliases[x.name]?aliases[x.name]+' / ':'')+x.name+(x.english?' / '+x.english:'')+(x.damage&&!spell?' · '+x.damage:'');
     if((label+' '+x.id+(x.id==='dodge'?' 闪避':'')).toLowerCase().includes(q.value.trim().toLowerCase()))sel.add(new Option(label,i))
    });select()
   };q.oninput();q.focus();picker.scrollIntoView({block:'nearest'})
  }
  action(tools,'法术表',()=>openTable(true));action(tools,'动作表',()=>openTable(false));
  function readCard(){
   return {...Object.fromEntries(Object.entries(stats).map(([k,f])=>[k,+f.value])),
    ...Object.fromEntries(Object.entries(fields).map(([k,f])=>[k,f.value])),
    ac:+ac.value,speed:+speed.value,casting:+hit.value,
    skills:[...skills.children].map(row=>({name:row.querySelector('input').value,bonus:+row.querySelector('input[type=number]').value})),
    moves:moves.map(m=>m.mode==='spell'?{mode:m.mode,id:m.id,slots:Number(levels.querySelector('[data-level="'+m.level+'"]')?.value??1)}:m)}
  }
  let last='';
  function choose(){
   const m=monsters.find(x=>x.id===list.value),z=m?.detail||{};
   if(!name.value.trim()||name.value===last)name.value=m?.name||'';
   last=m?.name||'';preview.textContent=m?'已载入 '+m.name+' · 原有动作将保留':'手动填写敌人数据';
   hp.value=m?.hp??10;ac.value=m?.ac??10;speed.value=z.speed?.walk??(m?0:30);
   for(const [k,f] of Object.entries(stats)){f.value=z.abilities?.[k]??10;f.oninput()}
   const words={tiny:'微型',small:'小型',medium:'中型',large:'大型',huge:'巨型',gargantuan:'超巨型',unaligned:'无阵营',beast:'野兽',humanoid:'类人生物',undead:'不死生物',dragon:'龙',fiend:'邪魔',swim:'游泳',fly:'飞行',climb:'攀爬',burrow:'掘穴',darkvision_ft:'黑暗视觉',passive_perception:'被动察觉',blindsight_ft:'盲视',perception:'察觉',stealth:'隐匿'};
   const fmt=o=>Object.entries(o||{}).filter(([k])=>k!=='walk').map(([k,v])=>(words[k]||k)+' '+v).join('，');
   fields.identity.value=[z.size,m?.type,z.alignment].filter(Boolean).map(k=>words[k]||k).join(' ');
   fields.formula.value=m?.formula||'';fields.movement.value=fmt(z.speed);
   fields.senses.value=fmt(z.senses);fields.languages.value=z.languages?.join('，')||(m?'无':'');
   fields.cr.value=m?m.cr+' · '+z.xp+' XP':'';fields.traits.value=(z.traits||[]).map(t=>t.name).join('、');
   skills.replaceChildren();for(const [k,v] of Object.entries(z.skills||{}))addSkill(words[k]||k,v);
   native.replaceChildren();
   for(const a of z.actions||[])el(native,'div',a.name+'　'+(a.damage?.map(d=>d.dice+' '+d.type).join(' + ')||'手动裁定'))
  }

  search.oninput=()=>{
   const q=search.value.trim().toLowerCase(),old=list.value;
   const types={aberration:'异怪',beast:'野兽',celestial:'天界生物',construct:'构装生物',dragon:'龙',elemental:'元素生物',fey:'精类',fiend:'邪魔',giant:'巨人',humanoid:'类人生物',monstrosity:'怪兽',ooze:'泥怪',plant:'植物',undead:'不死生物 亡灵'};
   const rows=monsters.filter(m=>[m.name,m.english,m.id,m.type,types[String(m.type).toLowerCase()]].some(v=>String(v??'').toLowerCase().includes(q)));
   list.replaceChildren(new Option('手动填写 · '+rows.length+' 条匹配',''));
   for(const m of rows)list.add(new Option(m.name+' · '+m.english+' · CR '+m.cr,m.id));
   if(q&&rows.length)list.value=(rows.find(m=>[m.name,m.english,m.id].some(v=>String(v).toLowerCase()===q))||rows[0]).id;else if(!q&&old)list.value=old;
   choose();if(!rows.length)preview.textContent='未找到匹配怪物，可手动填写。'
  };list.onchange=choose;search.oninput();
  const count=input(body,b?'本次增援 1 名':'数量（1–30）','number',1);count.parentElement.hidden=!!b;
  action(body,b?'添加敌人到战桌':'加入布置名单',()=>{
   const n=b?1:Number(count.value),label=name.value.trim();
   if(!label||!Number.isInteger(n)||n<1||n>30)throw Error('请核对敌人称呼与数量');
   const npc={name:label,monster_id:list.value,hp:+hp.value,dex:+stats.dex.value,card:readCard()};
   if(b)return save({...screen.battle,action:'combat_add',npc});
   if(roster.length+n>30)throw Error('每场最多布置 30 名敌人');
   for(let i=0;i<n;i++)roster.push({...npc,name:n>1?label+' '+(i+1):label});
   showRoster();search.value='';list.value='';name.value='';count.value=1;moves.length=0;tray.replaceChildren();picker.replaceChildren();hit.value=4;sync();search.oninput();body.scrollTop=0
  },'dmg-primary')
 }
 function sceneChecks(scene){
  const options=new Set(),rows=[];
  const skills=screen.skills||[];
  const beforeDC=new Set();
  for(const skill of skills){
   const name=skill.replace(/检定$/,'');
   const prefix=new RegExp(name+'[）)]?(?:检定)?\\s*DC\\s*\\d{1,2}','gi');
   for(const hit of String(scene.text||'').matchAll(prefix))beforeDC.add(hit.index+hit[0].toUpperCase().indexOf('DC'))
  }
  for(const s of skills){
   const label=s.replace(/检定$/,'');
   const re=new RegExp('(?:DC\\s*(\\d{1,2})\\s*(?:力量|敏捷|体质|智力|感知|魅力)?[（(]?'+label+'|'+label+'[）)]?(?:检定)?\\s*DC\\s*(\\d{1,2}))','gi');
   for(const hit of String(scene.text||"").matchAll(re)){
    const value=Number(hit[1]||hit[2]),title=s+' · DC '+value;
    if(options.has(title)||value<1||value>40)continue;
    if(hit[1]&&beforeDC.has(hit.index))continue;
    if(hit[1]&&/[（(]/.test(scene.text[hit.index+hit[0].length]||' '))continue;
    options.add(title);rows.push({skill:s,dc:value,title})
   }
  }
  return rows
 }
 function checks(){
  el(body,'h3','点名检定');
  const pending=screen.pending;
  if(pending)el(body,'p','等待 '+pending.roller_name+' 掷骰，请在结算后刷新。');
  if(screen.archived)return;
  function select(label,rows){
   const l=el(body,'label',label),s=el(l,'select');s.setAttribute('aria-label',label);
   for(const [id,name] of rows)s.add(new Option(name,id));return s
  }
  const player=select('指定玩家',screen.party.filter(p=>!p.ai).map(p=>[p.id,p.name]));
  const skill=select('检定项目',screen.skills.map(s=>[s,s]));
  skill.value='察觉检定';
  const dc=input(body,'难度 DC','number',12);dc.min=1;dc.max=40;
  if(suggestion){skill.value=suggestion.skill;dc.value=suggestion.dc;suggestion=null;player.focus()}
  const mode=select('掷骰方式',[['normal','正常'],['adv','优势'],['dis','劣势']]);
  const send=action(body,'推送给指定玩家',async()=>{
   if(!player.value||!skill.value||!dc.value||!dc.checkValidity())throw Error('请选择角色并填写 1–40 的整数 DC');
   await save({action:'check',user_id:player.value,skill:skill.value,dc:Number(dc.value),mode:mode.value});
  },'dmg-primary');send.disabled=!!pending||!player.value;
  const scene=screen.notes.find(m=>String(m.id)===String(screen.location));
  if(!scene)return;
  el(body,'h3','当前场景 · '+scene.title);
  el(body,'small','点击建议填入检定，确认触发条件后再推送。仅 DM 可见下方剧本。');
  for(const entry of sceneChecks(scene))action(body,entry.title,()=>{skill.value=entry.skill;dc.value=entry.dc;body.scrollTop=0});
  el(body,'p',scene.text)
 }


 function party(){
  el(body,'h3','在场角色');
  for(const p of screen.party){
   const row=el(body,'div',null,'dmg-card');el(row,'strong',p.name+' · '+display(p.job)+' '+display(p.level));
   const now=screen.order.find(x=>x.pc&&x.name===p.name);
   el(row,'p','HP '+display(now?.hp??p.hp)+'　AC '+display(now?.ac??p.ac))
  }
  if(!screen.party.length)el(body,'p','暂无绑定角色的玩家。')
 }
 function story(){
  const q=input(body,'搜索场景、NPC 与线索'),list=el(body,'div');
  q.oninput=()=>{list.replaceChildren();for(const m of screen.notes){
   if(!(m.title+' '+m.text).toLowerCase().includes(q.value.trim().toLowerCase()))continue;
   const row=el(list,'details',null,'dmg-card');el(row,'summary',m.title);el(row,'p',m.text)
  }};q.oninput()
 }
 function reference(){
  el(body,'h3','难度等级 DC');el(body,'p','5 极易　10 简单　15 中等\n20 困难　25 极难　30 近乎不可能');
  el(body,'h3','掩护');el(body,'p','半身 +2　四分之三 +5\n加值适用于 AC 和敏捷豁免。全身掩护阻挡直接指定目标。');
  el(body,'h3','维持专注');el(body,'p','受伤时进行体质豁免。DC 取 10 与伤害一半（向下取整）中的较高值，最高 30。');
  action(body,'打开战桌规则速查',()=>{const b=document.querySelector('[data-vtt-tool="rules"]');if(!b)throw Error('请先打开战桌');close();b.click()},'dmg-primary')
 }
 function render(){
  if(!screen||pane.hidden)return;
  cancelPick();tabs.forEach((b,i)=>b.setAttribute('aria-pressed',String(section===i)));
  status.textContent=screen.archived?'已归档 · 只读':'D&D 5e　/　2024　·　'+screen.party.length+' 名角色';
  body.replaceChildren();[scenes,battle,checks,party,story,reference][section]();body.scrollTop=0
 }
 for(const event of ['trpg:room-changed','trpg:user-changed','trpg:room-meta','trpg:room-members-rendered','trpg:tab-changed'])on(window,event,sync);
 on(window,'trpg:kp_changed',e=>{if(e.detail?.room?.id===window.currentRoom?.id||String(e.detail?.room_id)===String(window.currentRoom?.id)){close();root.hidden=true;key='';epoch++}});
 let loadingLive=false,channel=null;
 async function follow(){
  if(channel!==window.TrpgSocket){
   channel?.off?.('room_map_changed',signalChange);channel=window.TrpgSocket;
   channel?.on?.('room_map_changed',signalChange)
  }
  if(loadingLive||busy||!screen||pane.hidden||section!==1||document.hidden)return;
  const old=screen;
  loadingLive=true;
  try{
   const live=await request(api()+'?live=1');
   if(busy||old!==screen||section!==1||pane.hidden)return;
   if(old.battle?.id!==live.battle?.id||old.archived!==live.archived){
    dismissEditor();await refresh();return
   }
   if(editor?.syncBoard){await editor.syncBoard();return}
   if(!live.battle||JSON.stringify([old.order,old.battle])===JSON.stringify([live.order,live.battle]))return;
   Object.assign(screen,live);
   body.querySelector('.be-live')?.updateOrder?.()
  }catch(e){if(old===screen)status.textContent=e.message}
  finally{loadingLive=false}
 }
 function signalChange(event){if(String(event?.room_id)===String(room))follow()}
 const liveTimer=setInterval(follow,4000);
 on(document,'visibilitychange',follow);
 on(window,'resize',position);on(document,'keydown',e=>{if(e.key==='Escape'){if(editor?.oncancel)return;if(editor){e.preventDefault();dismissEditor()}else close()}});sync();
 return {unmount(){clearInterval(liveTimer);channel?.off?.('room_map_changed',signalChange);dismissEditor();life.abort();epoch++;observer.disconnect();root.remove()}}
}
(window.TrpgAppPlugins||={})['dnd5e-dmg']={mount};
})();
