"""Exercise the compiled browser module against real filtered Flask room responses."""
import json
import shutil
from threading import Thread

import pytest
from flask import request
from werkzeug.serving import make_server

from test_private_return import engine, prepare, session, PUBLIC  # noqa: F401

HELPERS = """
window.currentUser={user_id:2, role:'USER'};
window.load = async (id=1) => {
 const room = "r-"+id;
 const response = await VeilRoomCache.get(room,"/api/rooms/"+room+"?message_limit=50");
 if(response.cancelled || !response.success) return false;
 const data=response.data;
 if(data._return || data.messages.length!==50 || !data.messages[49].content || data.messages.some(m=>m.id==="sealed")
    || data.members[1].character_card.name!=="灯匠" || data.members[1].character_card.notes!=="私人笔记")
    throw Error("room mismatch");
 return true;
};
window.records=async(action="check")=>new Promise((ok,fail)=>{
 const open=indexedDB.open("veil-room-return-v1");
 open.onerror=fail;
 open.onsuccess=()=>{
    const db=open.result, tx=db.transaction("rooms","readwrite"), store=tx.objectStore("rooms"), req=store.getAll();
    tx.oncomplete=()=>{ db.close();ok(req.result.length); };
    tx.onabort=fail;
    req.onsuccess=()=>{
      for(const row of req.result) {
       if(Object.keys(row).sort().join()!=="box,expires,id,iv,tag,tail,touched" || !row.box?.byteLength) { tx.abort();return; }
       if(action==="corrupt"){ new Uint8Array(row.box)[0]^=1; store.put(row); }
       if(action==="expire"){ row.expires=Date.now()-1000; store.put(row); }
      }
    };
 };
});
window.switchTo=(user)=>{ window.currentUser=user;window.dispatchEvent(new CustomEvent("trpg:user-changed",{detail:user})); };
"""
SWITCH = "#roomCacheSwitch"


@pytest.fixture
def site(session, tmp_path):
    root = prepare(session,tmp_path)
    for n in range(2,5):
        dest = root.parent / f"r-{n}"
        shutil.copytree(root,dest)
        info = json.loads((dest/"info.json").read_bytes())
        info["id"] = dest.name
        (dest/"info.json").write_text(json.dumps(info))
    app = session.application
    seen = []

    @app.get("/test-return")
    def test_page():
        return """<!doctype html><meta charset="utf-8"><p id="roomCacheStatus"></p>
        <button id="roomCacheSwitch">缓存</button>"""

    @app.after_request
    def record(r):
        if request.path.startswith("/api/rooms/"):
            seen.append((request.headers.get("X-Veil-Return"),r.status_code,r.content_length))
        return r
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield url, dict(name="session",value=session.get_cookie("session").value,url=url),seen,root
    finally:
        server.shutdown()
        thread.join(3)
        server.server_close()


def open_page(context, site):
    url,cookie,*_ = site
    context.add_cookies([cookie])
    page=context.new_page()
    page.set_default_timeout(5000)
    page.route("**/*",lambda route: route.continue_() if route.request.url.startswith(url+"/") else route.abort())
    page.goto(url+"/test-return")
    page.add_script_tag(content=HELPERS)
    for file in ["api-client.js","room-return-cache.js"]:
        page.add_script_tag(path=PUBLIC/"js"/file)
    return page


def enable(page):
    page.click(SWITCH)
    page.wait_for_selector(SWITCH+"[aria-pressed=true]")


def cached(page, n=1):
    page.wait_for_function("n=>records().then(length=>length===n)",arg=n)


@pytest.fixture
def browser(engine,site):
    context=engine[0].new_context(service_workers="block")
    try:
        yield open_page(context,site)
    finally:
        context.close()


def test_default_reopen_disabled_storage_and_corruption(browser,site):
    p=browser
    seen=site[2]
    assert p.evaluate("load()") and seen[-1][0] is None
    assert not p.evaluate("indexedDB.databases().then(ds=>ds.length)")
    enable(p)
    assert p.evaluate("load()")
    cached(p)
    assert seen[-1][0]=="new"
    assert p.evaluate("load()") and len(seen[-1][0])==54
    assert seen[-1][2] < seen[-2][2]
    p.evaluate("records('corrupt')")
    assert p.evaluate("load()") and seen[-1][0] is None
    cached(p,0)
    assert p.evaluate("load()")
    cached(p)
    p.evaluate("records('expire')")
    assert p.evaluate("load()") and seen[-1][0]=="new"
    cached(p)
    p.click(SWITCH)
    p.wait_for_selector(SWITCH+"[aria-pressed=false]")
    cached(p,0)
    p.evaluate("Object.defineProperty(window,'localStorage',{get:()=>{throw Error('disabled')}})")
    assert p.evaluate("load()") and seen[-1][0] is None


def test_reopen_after_busy_frame_uses_authorized_history(browser,site):
    enable(browser)
    assert browser.evaluate("load()")
    cached(browser)
    # Simulate a long startup render at database open. Ready storage callbacks
    # must get a chance to run when the browser returns to its event loop.
    browser.evaluate("""() => {
      const open = indexedDB.open.bind(indexedDB);
      indexedDB.open = (...args) => {
        indexedDB.open = open;
        const req = open(...args);
        req.addEventListener('success', () => {
          const end = performance.now() + 250;
          while (performance.now() < end) {}
        });
        return req;
      };
    }""")
    assert browser.evaluate("load()")
    assert len(site[2][-1][0] or "") == 54


def test_unresponsive_storage_still_joins_online(browser,site):
    enable(browser)
    assert browser.evaluate("""() => {
      indexedDB.open = () => ({});
      return Promise.race([load(), new Promise(ok => setTimeout(() => ok(false), 1200))]);
    }""")
    assert site[2][-1][:2] == (None,200)


def test_new_messages_reuse_old_authorized_text(browser,site):
    import random
    p=browser
    path=site[3]/"messages.json"
    rows=json.loads(path.read_bytes())
    # The shared permission fixture is one short phrase repeated 2,500 times. Use
    # deterministic distinct lines to measure transfer after HTTP compression.
    rng=random.Random(41)
    for row in rows[:-1]:
        row["content"]="".join(chr(rng.randrange(0x4e00,0x5a00)) for _ in range(125))
    path.write_text(json.dumps(rows))
    enable(p)
    assert p.evaluate("load()")
    cached(p)
    rows.extend(dict(id=f"new{i}",type="player",content=f"新增 {i}") for i in range(4))
    path.write_text(json.dumps(rows))
    check="""async () => {
      const url="/api/rooms/r-1?message_limit=50";
      const data=(await VeilRoomCache.get("r-1",url)).data;
      const ref=(await TrpgApi.get(url)).data;
      return data.messages.map(m=>m.content).join("|")===ref.messages.map(m=>m.content).join("|")
       && data.messages.at(-1).content==="新增 3";
    }"""
    assert p.evaluate(check) and site[2][-2][2]<site[2][-1][2]*0.5
    cached(p)
    assert p.evaluate(check) and site[2][-2][2]<site[2][-1][2]*0.5


def test_storage_denied_and_locale(browser,site):
    p=browser
    p.evaluate("""() => {
        window.TrpgI18n={getLocale:()=>"en_us"};
        window.dispatchEvent(new Event("trpg:locale-changed"));
    }""")
    assert p.inner_text(SWITCH)=="Enable on this device"
    enable(p)
    assert p.evaluate("load()")
    cached(p)
    p.evaluate("""() => Object.defineProperty(window,"indexedDB",{get(){throw Error("denied")}}) && true""")
    assert p.evaluate("load()") and site[2][-1][0] is None


def test_three_rooms_and_cross_tab_clear(browser,site):
    p=browser
    enable(p)
    for n in (1,2,3):
        assert p.evaluate(f"load({n})")
        cached(p,n)
    assert p.evaluate("load(1)")
    assert p.evaluate("load(4)")
    p.wait_for_function("async()=>await records()===3")
    assert p.evaluate("load(2)") and site[2][-1][0]=="new"
    cached(p,3)
    other=open_page(p.context,site)
    other.click(SWITCH)
    p.wait_for_selector(SWITCH+"[aria-pressed=false]")
    cached(p,0)
    assert p.evaluate("load()") and site[2][-1][0] is None


def test_switch_offline_revocation_and_delayed_reply(browser,site):
    p=browser
    enable(p)
    assert p.evaluate("load()")
    cached(p)
    p.context.set_offline(True)
    assert not p.evaluate("load().catch(()=>false)")
    p.context.set_offline(False)
    assert p.evaluate("load()")
    p.evaluate("""async () => {
       const orig=TrpgApi.get;
       let started;
       const ready=new Promise(resolve=>started=resolve);
       TrpgApi.get=async(...args)=>{
         const response=await orig(...args);
         const pending=new Promise(resolve=>window.deliver=resolve);
         started();
         await pending;
         return response;
       };
       window.waiting=load();
       await Promise.race([ready,window.waiting.then(()=>{throw Error("response escaped")})]);
    }""")
    p.evaluate("switchTo({user_id:3, role:'USER'});deliver()")
    assert not p.evaluate("waiting")
    cached(p,0)
    p=open_page(p.context,site)
    enable(p)
    assert p.evaluate("load()")
    cached(p)
    path=site[3]/"info.json"
    info=json.loads(path.read_bytes())
    info["members"].pop()
    path.write_text(json.dumps(info))
    assert not p.evaluate("load()") and site[2][-1][1]==403
    cached(p,0)


def test_relaunch_and_logout(engine,site,tmp_path):
    _,chromium,exe=engine
    for launch in range(2):
        ctx=chromium.launch_persistent_context(str(tmp_path/"profile"),executable_path=exe,
            service_workers="block",args=["--no-proxy-server","--disable-background-networking"])
        try:
            p=open_page(ctx,site)
            if not launch:
                enable(p)
            assert p.evaluate("load()")
            cached(p)
            if launch:
                assert len(site[2][-1][0])==54
                p.evaluate("switchTo(null)")
                cached(p,0)
        finally:
            ctx.close()
