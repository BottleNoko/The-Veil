"""Exercise the actual bookmark in an exact-size, network-free Chromium viewport."""
import html
from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
ASSETS = "data/plugins/investigator-book/ui"
PREVIEW = "tests/tools/human_kp_p4_preview.html"


def _browser():
    candidates = [shutil.which(name) for name in ("chromium", "chromium-browser", "google-chrome", "msedge")]
    candidates.extend(["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                       "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"])
    for browser in candidates:
        if browser and Path(browser).is_file():
            return browser
    pytest.skip("A Chromium browser is required to render the keeper bookmark")


def _render(tmp_path, width, case):
    for asset in ("book.js", "book.css"):
        target = tmp_path / ASSETS / asset
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / ASSETS / asset, target)
    inner = tmp_path / PREVIEW
    inner.parent.mkdir(parents=True)
    source = (ROOT / PREVIEW).read_text(encoding="utf-8") if case == "preview" else _FIXTURE
    script = _SCRIPT.replace("TEST_WIDTH", str(width)).replace("TEST_CASE", case)
    inner.write_text(source.replace("</body>", '<script nonce="ivPreview">'+script+"</script></body>"), encoding="utf-8")
    # Chromium's macOS shell clamps a 390px window to 492px and subtracts its
    # toolbar from the requested height. Test the actual viewport in a child frame.
    shell = tmp_path / "shell.html"
    shell.write_text(f"""<!doctype html><meta charset="utf-8"><style>body{{margin:0}}iframe{{border:0}}</style>
      <output id="result">pending</output><script>
      addEventListener('message',e=>{{
        if(e.source===document.querySelector('iframe').contentWindow)
          document.querySelector('#result').textContent=e.data
      }})</script><iframe width="{width}" height="940" src="{PREVIEW}"></iframe>""", encoding="utf-8")
    result = subprocess.run([
        _browser(), "--headless", "--no-first-run", "--no-default-browser-check",
        "--disable-background-networking", "--disable-component-update", "--disable-sync",
        "--disable-extensions", "--host-resolver-rules=MAP * ~NOTFOUND",
        f"--user-data-dir={tmp_path / 'profile'}", f"--window-size={max(width+80, 650)},1130",
        *(["--force-prefers-reduced-motion"] if case == "reduce" else []),
        "--virtual-time-budget=7500", "--dump-dom", shell.as_uri(),
    ], cwd=tmp_path, text=True, capture_output=True, timeout=35)
    assert result.returncode == 0, result.stderr[-1200:]
    match = re.search(r'<output id="result">(.*?)</output>', result.stdout, re.S)
    assert match, result.stderr[-1200:]
    assert html.unescape(match[1]) == "PASS", html.unescape(match[1])


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("case", ["timeline", "pending", "drawer", "cancel", "reduce", "storage", "preview"])
def test_keeper_bookmark(tmp_path, width, case):
    _render(tmp_path, width, case)


_FIXTURE = """
<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self' file: 'nonce-ivPreview'; style-src 'self' file: 'unsafe-inline'; connect-src 'none'">
<link rel="stylesheet" href="../../data/plugins/investigator-book/ui/book.css">
<style>
 body{margin:0}#home:not(.active){display:none}
 #chatComposer{position:fixed;right:24px;bottom:24px;height:56px;width:80vw}
 .modal.show{position:fixed;z-index:1050;inset:0}
</style>
<body><main id="mainContent"><div id="home" class="tab-content active">
 <div id="homeChatBody" data-room-layout="conversation" data-room-panel="chat">
  <div id="chatHistory"></div><div id="chatComposer"><textarea id="chatInput"></textarea></div>
 </div></div></main>
<script src="../../data/plugins/investigator-book/ui/book.js"></script>
</body>
"""

_SCRIPT = r"""
(async()=>{
 const mode='TEST_CASE',errors=[];
 const check=(ok,name)=>{if(!ok)throw Error(name)};
 const $=s=>document.querySelector(s),root=()=>$('#ivbook'),tab=()=>$('#ivbook .iv-tab');
 const fx=()=>$('#iv-keeper-morph'),title=()=>$('.iv-inscription')?.textContent;
 const has=name=>root()?.classList.contains(name);
 const timer=window.setTimeout.bind(window),wait=ms=>new Promise(resolve=>timer(resolve,ms));
 window.addEventListener('error',e=>errors.push(e.message));
 window.addEventListener('unhandledrejection',e=>errors.push(String(e.reason)));
 document.addEventListener('securitypolicyviolation',e=>errors.push(e.violatedDirective));
 const bounds=()=>{
  check(innerWidth===TEST_WIDTH&&innerHeight===940,'viewport '+innerWidth+'x'+innerHeight);
  check(document.documentElement.scrollWidth===innerWidth,'horizontal overflow');
  const rect=tab().getBoundingClientRect();
  check(rect.left>=0&&rect.right<=innerWidth&&rect.top>=0&&rect.bottom<=innerHeight,'tab outside viewport');
  if(innerWidth===390)check(rect.height===39,'touch target '+rect.height);
  if(!fx())return;
  const frame=$('.iv-morph-frame').getBoundingClientRect();
  check(Math.abs(frame.x-rect.x)<1&&Math.abs(frame.y-rect.y)<1&&Math.abs(frame.width-rect.width)<1,'alignment');
  check(frame.left>=0&&frame.right<=innerWidth,'effect outside viewport');
  check(tab().contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)),'effect blocks button');
 };
 if(mode==='preview'){
  const play=key=>$('[data-demo="'+key+'"]').click();
  check(tab().textContent==='调查员手册','preview not mounted');bounds();
  play('first');await wait(540);check(fx()&&$('.iv-encoded'),'preview ceremony');bounds();
  play('again');await wait(160);check(!fx()&&has('iv-keeper-settle'),'preview glint');
  play('reduce');await wait(160);check(has('iv-quiet')&&!fx(),'preview quiet');
  play('revoke');await wait(240);check(fx(),'preview revocation did not start');
  await wait(620);check(!fx()&&!has('iv-keeper')&&tab().textContent==='调查员手册','preview revoke');
  play('skip');await wait(900);check(has('iv-open')&&!fx(),'preview skip');
  $('#reset').click();check(!has('iv-open')&&!has('iv-keeper'),'preview reset');
  check(!errors.length,errors.join(', '));return
 }
 const timers=new Set(),frames=new Set();
 const cancel=window.clearTimeout.bind(window),raf=window.requestAnimationFrame.bind(window),caf=window.cancelAnimationFrame.bind(window);
 window.setTimeout=(fn,ms,...args)=>{
  const id=timer(()=>{timers.delete(id);fn(...args)},ms);timers.add(id);return id
 };
 window.clearTimeout=id=>{timers.delete(id);cancel(id)};
 window.requestAnimationFrame=fn=>{
  const id=raf(t=>{frames.delete(id);fn(t)});frames.add(id);return id
 };
 window.cancelAnimationFrame=id=>{frames.delete(id);caf(id)};
 const clean=()=>{
  check(!fx()&&!$('.iv-morph-frame')&&!$('.iv-encoded')&&!has('iv-morphing')&&!has('iv-quiet')&&!has('iv-keeper-settle'),'effect left behind');
  check(!timers.size&&!frames.size,'dangling callbacks '+timers.size+'/'+frames.size)
 };
 const keeperLabel=()=>check(tab().getAttribute('aria-label')==='守密人手册 · 含剧透'&&tab().textContent==='守密人手册','unstable accessible name');
 const secret='只有守密人知道的密道',roomName='雾港密约',requests=[];
 const mark=(room='cove',uid=2)=>'veil.kp.morph.v1:'+uid+':'+room;
 const event=(key,detail)=>window.dispatchEvent(new CustomEvent('trpg:'+key,{detail}));
 const membership=()=>event('room-members-rendered',{room:window.currentRoom});
 let book,denial,complete,blocked=0;
 const room=(id='cove',seat='primary',uid=2)=>{
  window.currentUser={user_id:uid};
  window.currentRoom={id,name:roomName,dialogue_epoch:1,kp_revision:1,kp_control:'human_assisted',
    members:[{user_id:uid,is_active:true,kp_seat:seat}]}
 };
 const mount=()=>{book=window.TrpgAppPlugins['investigator-book'].mountBook()};
 const response=status=>({ok:status===200,status,json:async()=>({message:'暂不可见'})});
 window.fetch=async(url,opts)=>{
  requests.push(url);
  check(opts.headers['X-Book-User']===String(currentUser.user_id)&&opts.cache==='no-store','book auth');
  if(denial&&url.includes('/keeper/'))return new Promise(resolve=>complete=()=>resolve(response(denial)));
  const data=url.includes('/keeper/')?{world:{graph:true,nodes:[],clocks:{},flags:{}},
   npcs:[{id:'npc',title:'私密身份',kp_notes:secret}],players:[],assets:{props:[],clues:[],objects:[],materials:[]},
   extensions:{whispers:[{seen_by_kp:0}],notes:[],advisor:[]}}:{doc:{notes:[],clues:[],drafts:{}},shared:[],rev:0};
  return {ok:true,status:200,json:async()=>data}
 };
 const noKeeper=()=>{
  clean();
  check(!has('iv-keeper')&&!$('.iv-signet')&&!root()?.textContent.includes(secret),'private UI remains');
  if(root())check(!root().textContent.includes('守密人')&&tab().textContent==='调查员手册'&&
   tab().getAttribute('aria-label').startsWith('调查员手册')&&!tab().hasAttribute('aria-description'),'player label not restored')
 };
 const full=()=>{
  check(fx()&&has('iv-morphing')&&!root().hidden,'missing ceremony');
  check(fx().parentElement===document.body&&fx().getAttribute('aria-hidden')==='true','unsafe mount point');
  check(getComputedStyle(fx()).pointerEvents==='none'&&getComputedStyle(fx()).position==='fixed','effect must be passive');
  check(fx().querySelectorAll('.iv-flame').length>=3&&fx().querySelectorAll('.iv-ember').length===8&&
   $('.iv-trace path')&&$('.iv-astrolabe')&&$('.iv-signet .iv-secret-seal'),'missing flame, runes or seal');
  check($('.iv-fire').getBoundingClientRect().top<tab().getBoundingClientRect().top-65,'flames clipped');
  bounds();keeperLabel()
 };
 const storage=expected=>{
  const keys=Object.keys(localStorage).sort();
  check(JSON.stringify(keys)===JSON.stringify(expected.sort()),'unexpected storage '+keys.join(','));
  check(keys.every(k=>localStorage.getItem(k)==='1')&&![secret,roomName].some(x=>JSON.stringify(localStorage).includes(x)),'private cache')
 };

 if(mode==='timeline'){
  room('cove',null);currentRoom.kp_control='ai';mount();await wait(18);noKeeper();storage([]);
  currentRoom.kp_control='human_assisted';
  const actor=currentRoom.members[0];actor.kp_seat='primary';membership();
  full();storage([mark()]);
  check(title()==='调查员手册'&&getComputedStyle(tab(),'::before').backgroundColor==='rgb(87, 56, 42)','warm paper start');
  const layer=fx();await wait(405);
  const cipher=title();
  check(/[ᚠ-ᛟ]/u.test(cipher)&&$('.iv-encoded svg path').getAttribute('d'),'cipher not inscribed');
  check(tab().getAttribute('aria-description')?.includes('未读'),'pending badge description');
  event('kp_changed',{room_id:'cove',active_kp_ids:['2','3'],kp_revision:2});
  actor.kp_seat='assistant';membership();
  check(fx()===layer,'a seat refresh restarted the effect');
  $('#chatComposer').style.right='63px';window.dispatchEvent(new Event('resize'));bounds();
  await wait(146);check(title()!==cipher&&$('.iv-encoded'),'cipher not changing');keeperLabel();
  await wait(213);check(title().startsWith('守密')&&title()!=='守密人手册','left-to-right decode '+title());full();
  await wait(310);check(title()==='守密人手册'&&fx(),'missing final glint');keeperLabel();
  await wait(460);clean();keeperLabel();storage([mark()]);bounds();
  const final=getComputedStyle(tab());
  check(final.backgroundImage.includes('64, 48, 80')&&final.color==='rgb(242, 217, 163)','obsidian finish');
  check(requests.filter(url=>url.includes('/keeper/')).length===1,'animation caused additional API calls');
  book.unmount();room();mount();
  check(has('iv-keeper-settle')&&!fx()&&!has('iv-quiet'),'repeat did not use short glint');
  await wait(300);clean();keeperLabel();storage([mark()]);
  room('other');event('room-changed',{room:currentRoom});full();
  const old=fx();room('other','primary',3);event('user-changed');full();
  check(!old.isConnected&&document.querySelectorAll('#iv-keeper-morph').length===1,'two simultaneous effects');
  storage([mark(),mark('other'),mark('other',3)]);
  $('#home').classList.remove('active');event('tab-changed',{tabId:'settings'});clean();
  $('#home').classList.add('active');event('tab-changed',{tabId:'home'});clean();keeperLabel();
  book.unmount();noKeeper()
 }else if(mode==='pending'){
  const home=$('#home'),composer=$('#chatComposer');
  home.classList.remove('active');composer.remove();room('unseen');mount();await wait(20);
  check(root().hidden&&!fx()&&requests.length===1,'visibility must not delay authenticated fetch');storage([]);
  event('kp_changed',{room_id:'unseen',kp_revision:2,active_kp_ids:[]});noKeeper();
  room();event('room-changed',{room:currentRoom});home.classList.add('active');
  event('tab-changed',{tabId:'home'});await wait(20);
  check(root().hidden&&!fx(),'missing composer');storage([]);
  const modal=document.createElement('div');modal.className='modal show';document.body.append(modal);
  $('#homeChatBody').append(composer);await wait(40);
  check(!root().hidden&&!fx(),'started behind modal');storage([]);
  const panel=$('#homeChatBody');
  panel.dataset.roomLayout='canvas';panel.dataset.roomPanel='map';modal.remove();
  await wait(32);check(!fx(),'wrong workspace panel');storage([]);
  let hidden=true;
  Object.defineProperty(document,'hidden',{get:()=>hidden});
  panel.dataset.roomPanel='chat';await wait(32);check(!fx(),'hidden document');storage([]);
  hidden=false;document.dispatchEvent(new Event('visibilitychange'));full();storage([mark()]);
  await wait(360);tab().click();clean();keeperLabel();
  check(has('iv-open')&&tab().getAttribute('aria-expanded')==='true'&&!$('#ivbook .iv-pane').inert,'skip did not open keeper');
  await wait(1560);clean();check(has('iv-open'),'cleanup closed the book');book.unmount()
 }else if(mode==='drawer'){
  // A member can be approved while taking notes. Finish the CSS transition
  // explicitly because dump-dom advances timers independently of the compositor.
  room('cove',null);mount();await wait(25);tab().click();
  const leaf=$('.iv-leaf');
  const settle=()=>leaf.getAnimations().forEach(a=>a.finish());
  settle();check(has('iv-open')&&tab().getBoundingClientRect().top<400,'player drawer failed to open');
  currentRoom.members[0].kp_seat='assistant';membership();
  check(!has('iv-open')&&!fx(),'must wait for the drawer to close');storage([]);
  settle();leaf.dispatchEvent(new TransitionEvent('transitionend',{bubbles:true,propertyName:'transform'}));
  full();storage([mark()]);
  tab().dispatchEvent(new PointerEvent('pointerenter',{pointerType:'mouse'}));
  await wait(350);
  full();check(!has('iv-open'),'stationary pointer interrupted reveal');
  const scene=fx();event('room-meta');check(fx()===scene,'metadata restarted ceremony');
  tab().click();denial=403;
  const submit=[...root().querySelectorAll('button')].find(b=>b.textContent==='保存 NPC');
  check(submit,'keeper action missing');submit.click();complete();await wait(16);
  check(root().hidden,'denied write did not clear the view');noKeeper();book.unmount()
 }else if(mode==='cancel'){
  for(const reason of ['revoke','room','user','unmount',401,403]){
   denial=typeof reason==='number'?reason:null;
   room('x'+reason,'assistant');mount();await wait(398);full();
   if(!denial)check(root().textContent.includes(secret),'keeper data not loaded');
   if(reason==='revoke'){
    event('kp_changed',{room_id:'different',kp_revision:3,active_kp_ids:[]});full();
    event('kp_changed',{room_id:'xrevoke',kp_revision:2,active_kp_ids:['4']});
    check(root().hidden,'revoke must hide immediately');noKeeper();membership()
   }else if(reason==='room'){
    room('player',null);event('room-changed',{room:currentRoom})
   }else if(reason==='user'){
    window.currentUser={user_id:9};event('user-changed')
   }else if(reason==='unmount'){
    book.unmount();check(!root(),'plugin still mounted')
   }else{
    complete();await wait(12);check(root().hidden,'auth denial must hide immediately '+reason)
   }
   noKeeper();if(root())book.unmount();noKeeper()
  }
  denial=403;room('late');mount();full();const late=complete;
  denial=null;room('live');event('room-changed');const live=fx();late();await wait(12);
  check(fx()===live&&has('iv-keeper'),'old denial cleared a different keeper');book.unmount();
  await wait(1520);noKeeper()
 }else if(mode==='reduce'){
  check(matchMedia('(prefers-reduced-motion: reduce)').matches,'browser reduced motion flag');
  room();mount();keeperLabel();storage([mark()]);bounds();
  check(has('iv-quiet')&&has('iv-keeper-settle')&&!fx()&&!$('.iv-ember'),'motion was not reduced');
  check(getComputedStyle(tab(),'::before').animationDuration==='0.25s','quiet duration');
  await wait(265);clean();keeperLabel();book.unmount()
 }else if(mode==='storage'){
  Object.defineProperty(window,'localStorage',{get(){blocked++;throw new DOMException('blocked','SecurityError')}});
  room('restricted',null);mount();await wait(25);
  event('kp_changed',{room_id:'restricted',kp_revision:2,active_kp_ids:['2']});
  check(!fx()&&!has('iv-keeper'),'event alone must not grant a seat');
  const before=blocked;
  currentRoom.members[0].kp_seat='assistant';currentRoom.kp_revision=2;membership();full();
  check(blocked>before,'storage denial not exercised');tab().click();clean();book.unmount();
  mount();check(has('iv-keeper-settle')&&!fx(),'storage fallback lost on remount');
  await wait(300);clean();keeperLabel();book.unmount()
 }
 check(!errors.length,errors.join(', '));
 check(requests.every(url=>url.startsWith('/api/plugins/investigator-book/')),'unrelated request')
})().then(()=>parent.postMessage('PASS','*')).catch(e=>parent.postMessage(String(e.stack||e),'*'));
"""
