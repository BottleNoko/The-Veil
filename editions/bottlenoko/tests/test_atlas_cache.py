"""Temporary CoC rooms only. Check both authorization gates using the real plugin and asset routes."""
import base64
import json
from pathlib import Path
from threading import Thread

from flask import request
import pytest
from werkzeug.serving import make_server

from test_investigation_atlas import PLUGIN, URL, stage, party, town, sheet, _login, store
from trpg_server.routes.assets import bp as assets

IMAGE = "/assets/scenarios/module/assets/a.png"


@pytest.fixture
def atlas(stage):
    client, rd = stage
    folder = rd.parent.parent / "scenarios/module"
    scenario = json.loads((folder / "scenario.json").read_text())
    mark = dict(x=15, y=5, w=4, h=4, location_id="street", visibility="public", confirmed=True)
    scenario.update(cover=IMAGE, map_config={"street": sheet(folder, [mark])})
    store(folder / "scenario.json", scenario)
    store(folder / "versions/1.0.0.json", scenario)
    client.application.register_blueprint(assets)
    return client, rd, folder


def test_cache_scope_and_image_gate(atlas):
    c, rd, folder = atlas
    def view(uid, opt=True):
        _login(c, uid)
        headers = {"X-Atlas-User": str(uid)}
        if opt:
            headers["X-Atlas-Cache"] = "1"
        result = c.get(URL, headers=headers)
        assert "no-store" in result.cache_control
        return result.json["data"]["sheets"]
    assert "cacheKey" not in view(1, False)[0]
    first = view(1)[0]
    assert len(base64.b64decode(first["cacheKey"])) == 32
    assert first == view(1)[0]
    other = view(2)[0]
    assert first["id"] == other["id"] and first["cacheKey"] != other["cacheKey"]
    r = c.get(IMAGE, headers={"X-Atlas-User":"2"})
    assert r.status_code == 200 and r.cache_control.no_store
    headers = {"X-Atlas-User":"2", "If-None-Match":r.headers["ETag"]}
    assert c.get(IMAGE, headers=headers).status_code == 304
    assert c.get(IMAGE, headers={**headers, "X-Atlas-User":"1"}).status_code == 403
    file = folder / "scenario.json"
    store(file, {**json.loads(file.read_text()), "cover":""})
    assert c.get(IMAGE, headers=headers).status_code == 403
    info = rd / "info.json"
    store(info, {**json.loads(info.read_text()), "dialogue_epoch":"rewind"})
    current = view(1)[0]
    assert current["cacheKey"] != first["cacheKey"]
    (folder / "assets/a.png").write_bytes((folder / "assets/a.png").read_bytes() + b"new")
    assert current["cacheKey"] != view(1)[0]["cacheKey"]
    store(info, {**json.loads(info.read_text()), "archived":True})
    assert c.get(URL, headers={"X-Atlas-User":"1","X-Atlas-Cache":"1"}).status_code == 403


PAGE = """<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/atlas.css"><main id="host"></main><script src="/atlas.js"></script>
<script>
const subscribers={};
window.currentUser={user_id:1};window.currentRoom={id:'room1'};
window.TrpgSocket={on:(n,f)=>subscribers[n]=f,off:n=>delete subscribers[n]};
window.mount=()=>{
 window.atlas?.destroy();
 window.atlas=TrpgStagePlugins["veil-atlas"].mountAtlas(document.querySelector("main"),{
  user:{id:currentUser.user_id}, room:currentRoom, events:{on:()=>()=>{}},
  notify:msg=>window.notice=msg
 });
};
window.dbCheck=async (action='read')=>new Promise((ok,bad)=>{
 const req=indexedDB.open("veil-atlas-v1");
 req.onerror=bad;
 req.onsuccess=()=>{
  const db=req.result;
  if(!db.objectStoreNames.contains("images")) {db.close();bad();return;}
  const tx=db.transaction("images","readwrite"),store=tx.objectStore("images"),index=store.get("index");
  let summary;
  index.onsuccess=()=>{
   const rows=index.result||[];
   summary={count: rows.length, rows};
   if(rows.length){
    const key=rows[0].key,get=store.get(key);
    get.onsuccess=()=>{
     const row=get.result;
     summary.fields=Object.keys(row).sort();
     summary.bytes=row.body.byteLength;
     if(action==="damage"){ new Uint8Array(row.body)[0]^=1; store.put(row,key); }
     if(action==="age"){rows[0].at=Date.now()-8*86400000; store.put(rows,"index");}
    };
   }
  };
  tx.oncomplete=()=>{db.close();ok(summary)};
 };
});
mount();
</script>"""


@pytest.fixture(scope="module")
def engine():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        exe = next((str(p) for p in [Path(pw.chromium.executable_path),
                    Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
                    Path("C:/Program Files/Google/Chrome/Application/chrome.exe")] if p.is_file()), None)
        if not exe:
            pytest.skip("需要 Chromium")
        b = pw.chromium.launch(executable_path=exe, args=["--disable-background-networking","--no-proxy-server"])
        yield b, pw.chromium, exe
        b.close()


@pytest.fixture
def web(atlas,engine):
    c, rd, folder = atlas
    app = c.application
    logs = []
    @app.get("/")
    def index():
        return PAGE
    @app.get("/atlas.css")
    def styles():
        return (PLUGIN/"ui/atlas.css").read_bytes(), 200, {"Content-Type":"text/css"}
    @app.get("/atlas.js")
    def script():
        return (PLUGIN/"ui/atlas.js").read_bytes(), 200, {"Content-Type":"text/javascript"}
    @app.after_request
    def observe(r):
        if request.path == IMAGE:
            logs.append((r.status_code, r.content_length if r.status_code == 200 else 0))
        return r
    _login(c, 1)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    context = engine[0].new_context(service_workers="block", viewport={"width":1250,"height":745})
    page = context.new_page()
    page.set_default_timeout(4100)
    errors = []
    page.on("pageerror",lambda err:errors.append(str(err)))
    page.on("dialog",lambda d:d.accept())
    url = "http://127.0.0.1:"+str(server.server_port)
    context.add_cookies([dict(name="session",value=c.get_cookie("session").value,url=url)])
    page.route("**/*",lambda route: route.continue_() if route.request.url.startswith((url+"/","blob:")) else route.abort())
    try:
        page.goto(url)
        ready(page)
        yield page,logs,rd,folder
        assert not errors, errors
    finally:
        context.close()
        server.shutdown()
        thread.join(3)
        server.server_close()


def ready(p):
    p.wait_for_function("document.querySelector('.iva-photo')?.naturalWidth===80 && !!document.querySelector('.iva-dot')")


def enable(p):
    p.get_by_role("button", name="在本机缓存底图").click()
    p.get_by_role("button", name="关闭并清除底图缓存").wait_for()
    p.wait_for_function("async()=> (await indexedDB.databases()).length && (await dbCheck()).count===1")


def test_same_sheet_and_warm_open(web):
    p,logs,_,_ = web
    assert not p.evaluate("indexedDB.databases().then(x=>x.length)")
    p.evaluate("window.original=document.querySelector('.iva-photo')")
    for _ in range(4):
        p.locator(".iva-dot").first.click()
        p.locator(".iva-chip").first.click()
        p.locator(".iva-chip").first.click()
        ready(p)
    assert p.evaluate("original===document.querySelector('.iva-photo')")
    assert p.locator(".iva-dot").count()==1
    assert [status for status,_ in logs]==[200]
    p.evaluate("mount()")
    ready(p)
    assert [status for status,_ in logs]==[200,304]
    p.reload()
    ready(p)
    assert [status for status,_ in logs]==[200,304,200]


def test_opt_in_reload_and_clear(web):
    p,logs,_,folder=web
    enable(p)
    state = p.evaluate("dbCheck()")
    assert state["fields"]==["at","body","etag","iv","type"]
    assert state["bytes"]==(folder/"assets/a.png").stat().st_size+16
    assert "cacheKey" not in json.dumps(state)
    p.reload()
    ready(p)
    assert [s for s,_ in logs]==[200,304]
    p.get_by_role("button",name="关闭并清除底图缓存").click()
    p.get_by_role("button",name="在本机缓存底图").wait_for()
    assert p.evaluate("dbCheck().then(x=>x.count)") == 0
    p.reload()
    ready(p)
    assert [s for s,_ in logs]==[200,304,200]


@pytest.mark.parametrize("change",["damage","age","asset-denied","archived","hidden","offline","replaced"])
def test_new_sheet_or_denied_reopen(web,change):
    p,logs,rd,folder=web
    enable(p)
    if change in ("damage","age"):
        p.evaluate("a=>dbCheck(a)",change)
    elif change=="asset-denied":
        file=folder/"scenario.json"
        store(file,{**json.loads(file.read_text()),"cover":""})
    elif change=="archived":
        file=rd/"info.json"
        store(file,{**json.loads(file.read_text()),"archived":True})
    elif change=="hidden":
        file=folder/"versions/1.0.0.json"
        store(file,{**json.loads(file.read_text()),"map_config":{}})
    elif change=="offline":
        p.route("**/api/plugins/veil-atlas/**",lambda r:r.abort())
    else:
        file=folder/"assets/a.png"
        file.write_bytes(file.read_bytes()+b"changed map")
    p.reload()
    if change in ("damage","age","replaced"):
        ready(p)
        assert logs[-1][0]==200 and len(logs)==(3 if change=="damage" else 2)
    else:
        p.wait_for_function("!!document.querySelector('.iva-empty [aria-label=重新载入],.iva-graph')")
        assert not p.locator('.iva-photo').count()
        assert [s for s,_ in logs]==([200,403] if change=="asset-denied" else [200])


def test_repeat_notification_revalidates_and_revoked_map_disappears(web):
    p,logs,_,folder=web
    def notify(expected):
        with p.expect_response(lambda r:r.url.endswith(URL)) as response:
            p.evaluate("subscribers.new_message({room_id:'room1'})")
        assert response.value.status==expected
    notify(304)
    ready(p)
    assert len(logs)==1
    file=folder/"versions/1.0.0.json"
    store(file,{**json.loads(file.read_text()),"map_config":{}})
    notify(200)
    p.locator(".iva-graph").wait_for()
    assert not p.locator(".iva-photo").count()


def test_three_rooms_recent_first(web):
    import shutil
    p,logs,rd,_=web
    enable(p)
    for other in ["room2","room3","room1","room4"]:
        directory=rd.parent/other
        if not directory.exists():
            shutil.copytree(rd,directory)
            info=directory/"info.json"
            store(info,{**json.loads(info.read_text()),"id":other})
        p.evaluate("r=>{currentRoom.id=r;mount()}",other)
        ready(p)
        p.wait_for_function("async r=> (await dbCheck()).rows[0]?.room===r",arg=other)
    assert [row['room'] for row in p.evaluate("dbCheck().then(s=>s.rows)")]==["room4","room1","room3"]
    assert [code for code,_ in logs]==[200,200,200,304,200]


def test_empty_storage_and_no_local_copy_when_blocked(web):
    p,logs,_,_=web
    p.add_init_script("""Object.defineProperty(window,'indexedDB',{get(){throw new Error('blocked')}})""")
    p.reload()
    ready(p)
    p.get_by_role("button",name="在本机缓存底图").click()
    p.wait_for_function("window.notice?.includes('存储不可用')")
    assert not p.evaluate("localStorage.getItem('veil:atlas:device:1')")
    ready(p)


def test_no_image_during_pending_authorization_or_after_logout(web):
    p,logs,_,_=web
    enable(p)
    routes=[]
    p.route("**/api/plugins/veil-atlas/**",lambda r:routes.append(r))
    with p.expect_request("**/api/plugins/veil-atlas/**"):
        p.evaluate("mount()")
    assert not p.locator('.iva-photo').count()
    p.evaluate("currentUser=null;window.dispatchEvent(new Event('trpg:user-changed'))")
    if routes:
        routes[0].abort()
    assert not p.locator('.iva-photo').count()
    assert len(logs)==1


def test_small_screen_clear_and_enable_again(web):
    p,logs,_,_=web
    p.set_viewport_size({"width":390,"height":682})
    ready(p)
    enable(p)
    p.get_by_role("button",name="关闭并清除底图缓存").click()
    p.get_by_role("button",name="在本机缓存底图").wait_for()
    assert p.evaluate("dbCheck().then(x=>x.count)") == 0
    enable(p)
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert len(logs)==1


def test_different_actor_no_early_display(web,atlas):
    p,logs,_,_=web
    c=atlas[0]
    enable(p)
    _login(c,2)
    p.context.add_cookies([dict(name="session",value=c.get_cookie("session").value,url=p.url)])
    p.reload()
    p.locator(".iva-empty [aria-label=重新载入]").wait_for()
    assert not p.locator(".iva-photo").count()
    p.evaluate("currentUser.user_id=2;mount()")
    ready(p)
    assert p.get_by_role("button",name="在本机缓存底图").count()==1
    assert [s for s,_ in logs]==[200,200]


def test_browser_restart_with_fresh_session(web,engine,tmp_path):
    original,logs,_,_=web
    _, chromium, exe=engine
    for launch in range(2):
        context=chromium.launch_persistent_context(str(tmp_path/"browser"),executable_path=exe,
                     service_workers="block",args=["--disable-background-networking","--no-proxy-server"])
        try:
            context.clear_cookies()
            context.add_cookies(original.context.cookies())
            p=context.pages[0]
            p.set_default_timeout(5000)
            p.on("dialog",lambda d:d.accept())
            p.goto(original.url)
            ready(p)
            if not launch:
                enable(p)
                p.reload()
                ready(p)
                assert logs[-1]==(304,0)
            else:
                assert p.get_by_role("button",name="关闭并清除底图缓存").is_visible()
                assert logs[-1]==(304,0)
        finally:
            context.close()
    assert [s for s,_ in logs]==[200,200,304,304]
