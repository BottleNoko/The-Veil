"""Exercise the room host using built local assets and synthetic responses only."""
from tests.test_room_list_ui import page, browser, serve  # noqa: F401


def test_rules_projection(tmp_path, monkeypatch):
    from tests.test_plugin_ui_host import _app, _login
    from trpg_server.ruleset import descriptors
    app, _ = _app(tmp_path)
    client = app.test_client()
    url = "/api/rulesets?view=play"
    assert client.get(url).status_code == 401
    _login(client)
    full = client.get("/api/rulesets")
    rows = full.json["data"]
    expected = [{k: row[k] for k in ("id", "workspace", "dice")} for row in rows if "workspace" in row]
    assert expected and any("schema" in row for row in rows)
    assert client.get("/api/rulesets?view=unknown").json["data"] == rows
    def unexpected(*_args):
        raise AssertionError("gameplay should not render character editor schemas")
    monkeypatch.setattr(descriptors, "descriptor_of", unexpected)
    compact = client.get(url)
    assert compact.json["data"] == expected
    assert len(compact.data) < len(full.data)


def test_edition_credit_and_language(page):
    for lang, author, edition in (("zh_cn", "原作者", "改版与维护"),
                                  ("en_us", "Original author", "Modified and maintained by")):
        page.evaluate("lang => TrpgI18n.setLocale(lang)", lang)
        hero = page.locator("#about-settings-content .about-hero")
        for word in (author, edition, "Nobook1121", "NobookStudio", "BottleNoko", "Apache-2.0"):
            assert word in hero.text_content()
        for who in ("Nobook1121", "BottleNoko"):
            assert hero.locator(f'a[href="https://github.com/{who}/The-Veil"]').count() == 1


SETUP = """(workspace) => {
    const old = window.fetch;
    window.uiReads = [];
    window.rulesReads = 0;
    window.mounts = [];
    window.fetch = (path, options) => {
        if(path==='/api/rulesets?view=play') {
            rulesReads++;
            return Promise.resolve(requests.json([{id:'coc7', workspace}]));
        }
        if(/^\\/api\\/rooms\\/[^/]+\\/ui$/.test(path)){
            return new Promise(resolve => uiReads.push({path,
                finish:slots=>resolve(requests.json({slots,ruleset_id:'coc7'}))}));
        }
        if(String(path).startsWith('/api/agent/status'))
            return Promise.resolve(requests.json({role:'OWNER',tools:[],room_tools:[]}));
        return old(path, options);
    };
    window.TrpgStagePlugins = {probe:{
        primary:(node,ctx)=>mounts.push('stage:'+ctx.room.id),
        sidebar:(node,ctx)=>mounts.push('rail:'+ctx.room.id)
    }};
    window.slots = [
        {slot:'room.stage.primary',plugin_id:'probe',mount:'primary'},
        {slot:'room.rail.right',plugin_id:'probe',mount:'sidebar'}
    ];
    window.openProbe = id => {
        window.currentRoom = {...requests.room(id),scenario_id:null,ui_layout:'canvas'};
        dispatchEvent(new CustomEvent('trpg:room-changed',{detail:{room:window.currentRoom}}));
    };
    openProbe('one');
}"""


def setup_room(page):
    from trpg_server.ruleset import builtin_registry
    workspace = next(r["workspace"] for r in builtin_registry().describe_play() if r["id"] == "coc7")
    page.evaluate(SETUP, {**workspace, "primary": "canvas", "rulesets": []})


def test_manifest_shared_for_this_mount_only(page):
    setup_room(page)
    page.wait_for_function("uiReads.length===1")
    page.evaluate("openProbe('two')")
    page.wait_for_function("uiReads.length===2")
    page.evaluate("uiReads[1].finish(slots)")
    page.wait_for_function("mounts.length===2")
    page.evaluate("uiReads[0].finish(slots)")
    assert sorted(page.evaluate("mounts")) == ["rail:two", "stage:two"]
    assert page.evaluate("uiReads.map(r=>r.path)") == ["/api/rooms/one/ui","/api/rooms/two/ui"]
    assert page.evaluate("rulesReads") == 2


def test_distinct_assets_and_retry(page):
    loaded = []
    def asset(route):
        name = route.request.url.split("/")[-1]
        loaded.append(name)
        if name == "rail.js" and loaded.count(name) == 1:
            return route.abort()
        return route.fulfill(body="window.executions.push(" + repr(name) + ")",content_type="application/javascript")
    page.route("**/api/plugins/probe/assets/*.js", asset)
    setup_room(page)
    page.wait_for_function("uiReads.length===1")
    page.evaluate("""() => {
      window.executions=[];
      const script = name=>({type:'script',url:'/api/plugins/probe/assets/'+name+'.js'});
      slots[0].assets=[script('common'),script('stage')];
      slots[1].assets=[script('common'),script('rail')];
      uiReads[0].finish(slots);
    }""")
    page.wait_for_function("mounts.length===1 && !document.querySelector('[src$=\"/rail.js\"]')")
    assert page.evaluate("mounts") == ["stage:one"]
    page.evaluate("openProbe('two')")
    page.wait_for_function("uiReads.length===2")
    page.evaluate("uiReads[1].finish(slots)")
    page.wait_for_function("mounts.length===3")
    assert page.evaluate("executions") == ["common.js","stage.js","rail.js"]
    assert sorted(loaded)==["common.js","rail.js","rail.js","stage.js"]


def test_streaming_message_toggle_is_idle_after_mutations(page):
    setup_room(page)
    page.wait_for_function("uiReads.length===1")
    page.evaluate("uiReads[0].finish([])")
    result = page.evaluate(r"""async () => {
        const frame = ()=>new Promise(r=>requestAnimationFrame(r)), settle=async()=>{await frame();await frame();};
        const history=document.querySelector('#chatHistory');
        const box=document.createElement('section');
        box.innerHTML='<div class="message thinking"><div class="message-content-container"><div class="message-content">a</div></div></div>';
        history.append(box);await settle();
        const button=()=>box.querySelector('button.ws-message-toggle');
        const first=button()?.textContent;
        button().click();await settle();
        const cs=window.getComputedStyle;
        let reads=0;
        window.getComputedStyle=function(node,...rest){
            if(node.classList?.contains('message-content')) reads++;
            return cs.call(this,node,...rest);
        };
        const row=box.firstChild, text=row.querySelector('.message-content');
        row.classList.remove('thinking');
        Object.defineProperty(text,'scrollHeight',{get(){return text.textContent.length > 1?900:20}});
        for(let i=0;i<20;i++) {text.firstChild.appendData('x');await Promise.resolve()}
        await settle();
        const expanded=button()?.textContent, count=reads;
        await settle();await settle();
        const idle=reads-count;
        text.textContent='a';await settle();
        window.getComputedStyle=cs;
        return [first,expanded,count,idle,!button(),!text.classList.contains('is-expanded')];
    }""")
    assert result == ["展开思考","收起全文",1,0,True,True]

def test_background_loaded_once_and_pan_coalesced(page):
    downloads = []
    def serve_image(route):
        name = route.request.url.split("/")[-1]
        downloads.append(name)
        if name == "missing.png":
            return route.abort()
        return route.fulfill(body='<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"/>', content_type="image/svg+xml")

    page.route("**/stage-probe/*", serve_image)
    setup_room(page)
    page.wait_for_function("uiReads.length===1")
    page.evaluate("""() => {
      TrpgStagePlugins.probe.primary=(_,ctx)=>{window.stageProbe=ctx};
      uiReads[0].finish(slots);
    }""")
    page.wait_for_function("!!window.stageProbe")
    page.evaluate("stageProbe.setBaseStage({background:'/stage-probe/a.svg'})")
    page.wait_for_function("performance.getEntriesByType('resource').some(r=>r.name.endsWith('a.svg'))")
    assert page.evaluate("""async () => {
      stageProbe.setBaseStage({gridSize:91,gridOffset:{x:1,y:2}});
      const start=stageProbe.getCamera(), events=[];
      stageProbe.events.on('camera',c=>events.push(c));
      for(let n=0;n<20;n++) stageProbe.panBy(1,2);
      await new Promise(r=>requestAnimationFrame(r));
      return [events.length,events[0].x-start.x,events[0].y-start.y];
    }""")==[1,20,40]
    page.evaluate("stageProbe.setBaseStage({background:'/stage-probe/missing.png'})")
    page.wait_for_timeout(175)
    page.evaluate("stageProbe.setBaseStage({background:'/stage-probe/b.svg'})")
    page.wait_for_function("performance.getEntriesByType('resource').some(r=>r.name.endsWith('b.svg'))")
    assert downloads == ["a.svg","missing.png","b.svg"]


def test_account_change_during_mount(page):
    setup_room(page)
    page.wait_for_function("uiReads.length===1")
    page.evaluate("""async () => {
        window.currentUser = null;
        dispatchEvent(new CustomEvent('trpg:user-changed'));
        uiReads[0].finish(slots);
        await new Promise(r=>requestAnimationFrame(r));
    }""")
    assert page.evaluate("mounts") == []
    assert page.locator(".ws-plugin-stage,.ws-plugin-rail,.ws-stage-canvas").count() == 0

def test_public_setup_only_before_login(browser):
    from tests.test_room_list_ui import MOCK, ORIGIN
    tab = browser.new_page(service_workers="block")
    try:
        tab.route("**/*", serve)
        tab.add_init_script(MOCK + """
            window.checks = [];
            const mockRequest = window.fetch;
            window.fetch = (path, options) => {
                if (typeof path==='string' && path.startsWith('/api/')) checks.push(path);
                if (path==='/api/setup/status') {
                    if(location.search==='?new')
                        return Promise.resolve(requests.json({setup_required:true,owner_exists:false}));
                    if(checks.filter(p=>p===path).length===1)
                        return Promise.reject(new Error('transient network error'));
                }
                return mockRequest(path, options);
            };
        """)
        tab.goto(ORIGIN + "/?new")
        tab.wait_for_selector("#setupWizard:not([hidden])", state="attached", timeout=5000)
        paths = tab.evaluate("checks")
        assert paths.count("/api/setup/status") == 1
        assert "/api/auth/status" not in paths
        assert not any(path.startswith("/api/rooms") for path in paths)
        tab.goto(ORIGIN + "/?retry")
        tab.wait_for_function("requests.live.length===1", timeout=5000)
        paths = tab.evaluate("checks")
        assert paths.count("/api/setup/status") == 2
        assert paths.index("/api/auth/status") > paths.index("/api/setup/status",paths.index("/api/setup/status")+1)
    finally:
        tab.close()
