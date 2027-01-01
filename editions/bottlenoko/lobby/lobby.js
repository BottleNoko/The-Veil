(() => {
  'use strict';
  const q=(sel,root=document)=>root.querySelector(sel);
  const home=q('#home');
  if(!home || q('#v2Lobby')) return;
  const lobby=document.createElement('section');
  lobby.id='v2Lobby';
  lobby.hidden=true;
  lobby.innerHTML=`
  <div class="v2wrap">
    <div class="v2line"><div><small class="v2brand">帷幕　/　VEIL</small><h1></h1></div><button data-exit>返回工作台 ↗</button></div>
    <article><div class="v2picture" aria-hidden="true"></div><div class="v2front">
      <small id="v2state"></small><h2></h2><p></p><div class="v2party" hidden><i class="fa fa-users" aria-hidden="true"></i><span></span></div>
      <div class="v2buttons"><button class="v2primary"></button><button data-jump="save">全部房间</button></div>
    </div></article>
    <nav class="v2recent" aria-label="其他房间" hidden></nav>
    <div class="v2line"><h3>我的角色卡</h3><button data-jump="character">角色管理　›</button></div>
    <div class="v2grid" id="v2characters"></div>
    <div class="v2line"><h3>剧本一览</h3><div class="v2actions"><button data-import><i class="fa fa-upload" aria-hidden="true"></i> 导入剧本</button><button data-jump="scenario">浏览剧本 ›</button></div></div>
    <div class="v2grid" id="v2scenarios"></div>
  </div>`;
  home.prepend(lobby);
  const get=s=>q(s,lobby), user=()=>window.currentUser?.user_id;
  const jump=tab=>q('#sidebar [data-tab="'+tab+'"]')?.click();
  lobby.querySelectorAll('[data-jump]').forEach(b=>b.onclick=()=>jump(b.dataset.jump));
  const picture=get('.v2picture');
  const importEntry=()=>q('#importScenarioEntry');
  get('[data-import]').onclick=()=>{
    const entry=importEntry();
    if(entry&&!entry.disabled&&!entry.hidden)entry.click();
    else jump('scenario');
  };
  function image(box,source,hero=false){
    const src=source?.getAttribute('src') || '';
    if(box.dataset.src===src) return;
    box.replaceChildren();
    box.dataset.src=src;
    if(!src || /^data:image\/svg/i.test(src)) return;
    const img=new Image();
    img.alt=''; img.decoding='async'; img.loading=hero?'eager':'lazy';
    img.onload=()=>{img.className=img.naturalWidth/img.naturalHeight<1.4?'portrait':'landscape'};
    img.onerror=()=>{
      if(box.closest('#v2scenarios') && !img.getAttribute('src').startsWith('/art/') && typeof TrpgAvatar!=='undefined' && TrpgAvatar.sceneArt){
        img.src=TrpgAvatar.sceneArt(source.alt);
      }else img.remove();
    };
    box.append(img);
    img.src=src;
  }
  function tile(root,title,description,source,action) {
    const btn=document.createElement('button');
    btn.innerHTML='<span></span><strong></strong><small></small>';
    q('strong',btn).textContent=title;
    q('small',btn).textContent=description;
    const art=q('span',btn);
    art.setAttribute('aria-hidden','true');
    if(source) image(art,source);
    btn.title=[title,description].filter(Boolean).join(" · ");
    if(root.id==='v2characters') art.dataset.initial=Array.from(title.trim())[0]||'✦';
    btn.onclick=action;
    root.append(btn);
  }
  const text=(root,sel)=>root?.querySelector(sel)?.textContent?.trim()||'';
  const otherRooms=get('.v2recent');
  function openCard(card,button){
    if(!card?.isConnected||!q('.view-room-btn:not(:disabled)',card))return jump('save');
    button.disabled=true;
    Promise.resolve(window.openRoomDetail(card.dataset.roomId)).finally(()=>button.disabled=false);
  }
  function renderRooms(){
    const active=window.currentRoom;
    const list=q('#saveList');
    const state=list?.dataset.loaded;
    let last='';
    try {last=window.TrpgCookies?.get('trpg_last_room_'+user())||''}catch{}
    const target=String(active?.id||last);
    let selected;
    const rest=[];
    for(const el of list?.getElementsByClassName('save-card')||[]){
      if(!el.dataset.roomId||q('.fa-archive',el))continue;
      if(el.dataset.roomId===target)selected=el;
      else if(rest.length<3)rest.push(el);
      if((selected||!target)&&rest.length===3)break;
    }
    const card=selected || (active ? null : rest.shift());
    const failed=!active&&!card&&state==='failed';
    const loading=!active&&!card&&!state;
    get('#v2state').textContent=active?'当前房间':selected?'上次的房间':card?'最近更新的房间':failed?'暂时无法读取房间':loading?'正在读取房间…':'开启新旅程';
    get('h2').textContent=active?.name||text(card,'.card-title')||(failed?'房间列表加载失败':loading?'正在准备跑团桌':'今夜，从一张新桌开始');
    get('p').textContent=[text(card,'.character-card-tag'),active?.scenario_title||text(card,'.card-text small:nth-of-type(2) [data-user-content]')].filter(Boolean).join('　·　')||(loading?'':failed?'可以重试，或前往全部房间。':'选择房间，或输入房间码加入朋友的冒险。');
    const presence=card&&q('[data-room-online-count]',card);
    const party=get('.v2party'), count=q('span',party);
    party.hidden=!presence;
    count.textContent=presence?.textContent||'';
    if(presence) count.dataset.roomOnlineCount=presence.dataset.roomOnlineCount;
    else delete count.dataset.roomOnlineCount;
    image(picture,card&&q('.room-card-cover',card),true);
    const enter=get('.v2primary');
    enter.textContent=active?'回到跑团桌':selected?'继续上次跑团':card?'查看房间':failed?'重新加载':loading?'全部房间':'创建或加入房间';
    enter.onclick=()=>{
      if(active)return hide();
      if(failed){
        delete list.dataset.loaded;
        return window.loadRoomsList();
      }
      openCard(card,enter);
    };
    get('[data-jump="save"]').hidden=!active&&!card&&!failed;
    otherRooms.replaceChildren();
    otherRooms.hidden=!rest.length;
    if(rest.length){
      const label=document.createElement('small');
      label.textContent='其他房间';
      otherRooms.append(label);
      for(const el of rest.slice(0,2)){
        const btn=document.createElement('button');
        btn.textContent=text(el,'.card-title')||'查看房间';
        btn.onclick=()=>openCard(el,btn);
        otherRooms.append(btn);
      }
    }
  }
  function renderCharacters(){
    const cards=get('#v2characters');
    cards.replaceChildren();
    for(const el of [...document.querySelectorAll('#characterList .character-card')].slice(0,3)){
      const role=text(el,'.character-card-subtitle').split(/\s*[·|｜]\s*/)[0];
      const meta=[text(el,'.character-card-tag'),role].filter(Boolean).join(' · ');
      tile(cards,q('h5',el)?.firstChild?.textContent||'角色',meta,q('img',el),()=>{
        jump('character');q('[data-card-action="detail"]',el)?.click();
      });
    }
    tile(cards,'＋ 新建角色卡','选择规则并开始创建',null,()=>{
      jump('character');q('#characterList [data-card-action="create"], #createCharacter')?.click();
    });
  }
  function renderScenarios(){
    const scripts=get('#v2scenarios');
    scripts.replaceChildren();
    get('[data-import]').hidden=!importEntry()||importEntry().hidden||importEntry().disabled;
    for(const el of [...document.querySelectorAll('#scenarioList .scenario-card')].slice(0,4)){
      const preview=q('.preview-scenario',el);
      const players=text(el,'.scenario-card-meta p:nth-child(3)').split(/[：:]/).pop()?.trim();
      const size=/^\d+(?:\s*[-~–至～]\s*\d+)?$/.test(players)?players+' 人':players;
      const meta=[text(el,'.character-card-tag'),size].filter(Boolean).join('　·　');
      tile(scripts,text(el,'.scenario-card-title')||'剧本',meta||'剧本详情',q('img',el),()=>{
        if(preview?.isConnected&&!preview.disabled)preview.click();else jump('scenario');
      });
    }
    if(!scripts.childElementCount)tile(scripts,'浏览剧本','打开剧本列表',null,()=>jump('scenario'));
  }
  // List updates are independent. Presence counters, typing and chat do not redraw the lobby.
  const areas={saveList:renderRooms,characterList:renderCharacters,scenarioList:renderScenarios};
  const dirty=new Set();
  let frame=0;
  const observer=new MutationObserver(records=>{
    if(lobby.hidden||!user()||!home.classList.contains('active'))return;
    for(const {target} of records)dirty.add(areas[target.id]);
    if(!frame)frame=requestAnimationFrame(()=>{
      frame=0;
      if(!lobby.hidden&&user())for(const render of dirty)render?.();
      dirty.clear();
    });
  });
  function hide(){
    observer.disconnect();
    cancelAnimationFrame(frame);frame=0;dirty.clear();
    lobby.hidden=true;home.classList.remove('v2-open');
  }
  function show(){
    if(!user())return;
    home.classList.add('v2-open');lobby.hidden=false;
    get('[data-exit]').textContent=window.currentRoom?'回到跑团桌 ↗':'打开工作台 ↗';
    get('h1').textContent='欢迎回来，'+(window.currentUser.username||'冒险者');
    for(const [id,render] of Object.entries(areas)){
      const list=document.getElementById(id);
      if(list)observer.observe(list,id==='saveList'?{childList:true,attributeFilter:['data-loaded']}:{childList:true});
      render();
    }
  }
  get('[data-exit]').onclick=hide;
  function controls(){
    for(const el of [q('#wsLayoutControl'),q('#homeRoomTitle')]){
      if(!el||el.parentElement.querySelector('.v2switch'))continue;
      const bar=document.createElement('span');
      bar.className='v2switch';
      bar.innerHTML='<button>大厅</button><button>故事</button><button>战术</button>';
      const [back,story,map]=bar.children;
      back.onclick=show;
      const change=layout=>window.TrpgWorkspace?.setLayout({layout,scope:'session'});
      story.onclick=()=>change('conversation');map.onclick=()=>change('canvas');
      el.after(bar);
    }
    document.querySelectorAll('.v2switch').forEach(bar=>{
      const [,story,map]=bar.children;
      const canvas=window.TrpgWorkspace?.isCanvas();
      story.hidden=map.hidden=!window.currentRoom;
      map.disabled=q('#wsLayoutSettings [data-ws-layout="canvas"]')?.disabled??true;
      story.setAttribute('aria-pressed',String(!canvas));map.setAttribute('aria-pressed',String(canvas));
    });
  }
  window.addEventListener('trpg:workspace-layout',controls);
  window.addEventListener('trpg:room-changed',e=>{if(e.detail?.room)hide();else show();controls()});
  window.addEventListener('trpg:user-changed',()=>{
    hide();picture.replaceChildren();delete picture.dataset.src;
    const count=get('.v2party span');
    count.textContent='';delete count.dataset.roomOnlineCount;get('.v2party').hidden=true;
    for(const sel of ['h1','h2','p','#v2state'])get(sel).textContent='';
    get('#v2characters').replaceChildren();get('#v2scenarios').replaceChildren();
    otherRooms.replaceChildren();
    get('.v2primary').onclick=null;
    get('.v2primary').disabled=false;
    requestAnimationFrame(()=>{if(user()&&!window.currentRoom)show();controls()});
  });
  window.addEventListener('trpg:tab-changed',e=>{
    if(e.detail.tabId==='home'&&window.currentRoom)hide();
    else if(e.detail.tabId==='home')show();
  });
  // 手机故事页的助手与手册共用输入框上方一行。拖动期间由原组件控制位置。
  const portal=q('#react-agent-portalroot'), composer=q('#chatComposer');
  if(portal&&composer&&window.ResizeObserver&&window.DOMMatrixReadOnly&&window.matchMedia){
    const narrow=matchMedia('(max-width:768px)');
    const adjust=()=>{
      const layer=q('.agent-ball-layer',portal);
      if(!layer||!narrow.matches||layer.classList.contains('agent-ball-layer-dragging'))return;
      const top=composer.getBoundingClientRect().top;
      // React 保存的是相对视口的坐标。只限制向下的位移，不修改个人偏好。
      const y=new DOMMatrixReadOnly(layer.style.transform||undefined).m42;
      const shift=top>0?Math.min(0,top-48-y):0;
      portal.style.setProperty('--veil-agent-offset',shift+'px');
    };
    const ballWatch=new MutationObserver(adjust);
    const boxWatch=new ResizeObserver(adjust);
    const watch=()=>{
      ballWatch.disconnect();boxWatch.disconnect();
      const layer=narrow.matches&&q('.agent-ball-layer',portal);
      if(layer){
        ballWatch.observe(layer,{attributeFilter:['style','class']});
        boxWatch.observe(composer);
      }
    };
    new MutationObserver(watch).observe(portal,{childList:true});
    narrow.addEventListener?.('change',watch);
    watch();
  }
  controls();if(user()&&!window.currentRoom)show();
})();
