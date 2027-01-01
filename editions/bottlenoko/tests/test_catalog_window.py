"""在已构建的页面和隔离账户内验证按需渲染、主动操作与启动读优先级。"""
import pytest

from test_room_list_ui import browser, page


def seed(page, n):
    page.wait_for_function("typeof scenarioController !== 'undefined' && scenarioController?.model.getScenarios().length === 1")
    page.evaluate("""async n => {
        const model = scenarioController.model;
        const scenarios = Array.from({length: n}, (_,i) => ({
            ...model.scenarios[0], id: i+1, author: '原作者', creator_username: '创建者',
            title: (i === 0 ? '长标题'.repeat(20) : '小镇') + (i+1)
        }));
        const original = window.fetch;
        window.fetch = (url, opts) => String(url).startsWith('/api/scenarios?')
            ? Promise.resolve(requests.json(scenarios)) : original(url, opts);
        await model.loadScenarios(true);
        scenarioController.renderScenarioList();
    }""", n)


def test_small_catalog_renders_without_deferral(page):
    seed(page, 24)
    assert page.locator("#scenarioList .scenario-card").count() == 24


@pytest.mark.parametrize("width", [390, 1440])
def test_lobby_library_switch_favorite_and_batch(page, width):
    page.set_viewport_size({"width": width, "height": 844})
    seed(page, 100)
    cards = page.locator("#scenarioList .scenario-card")
    assert cards.count() == 4
    page.wait_for_function("document.querySelectorAll('#v2scenarios button').length===4")
    assert page.evaluate("scenarioController.model.getScenarios().length") == 100
    page.evaluate("switchMainTab('scenario')")
    assert cards.count() == 100
    assert page.evaluate("requests.scenarios") == ["?view=summary"]
    assert cards.first.locator(".scenario-card-title").get_attribute("title").endswith("1")
    cards.last.scroll_into_view_if_needed()
    assert cards.last.locator(".play-scenario").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    assert page.evaluate("""() => {
        const list = document.getElementById('scenarioList');
        const card = list.lastElementChild;
        card.querySelector('.favorite-scenario').click();
        return card === list.lastElementChild && card.querySelector('.favorite-scenario').getAttribute('aria-pressed') === 'true';
    }""")
    page.evaluate("switchMainTab('personal-home')")
    page.evaluate("ScenarioFavorites.remove(100)")
    page.evaluate("switchMainTab('scenario')")
    assert cards.last.locator(".favorite-scenario").get_attribute("aria-pressed") == "false"
    page.evaluate("document.getElementById('scenarioBatchToggle').click()")
    page.evaluate("document.getElementById('scenarioBatchSelectAll').click()")
    assert page.locator("#scenarioList .batch-selected").count() == 100
    page.evaluate("scenarioController.model.scenarios.pop(); scenarioController.renderScenarioList()")
    assert page.evaluate("scenarioController.view.selectedScenarioIds.size") == 99
    page.evaluate("document.getElementById('scenarioBatchExit').click()")
    assert cards.count() == 99
    assert page.locator("#scenarioList .batch-selected").count() == 0
    assert not page.locator("#scenarioList .batch-mode").count()


def test_account_switch_does_not_expand_stale_catalog(page):
    seed(page, 48)
    page.evaluate("""() => {
       window.currentUser = {user_id: 2, username: 'reader', role: 'USER', access: 'PLAYER'};
       const previous = window.fetch;
       window.fetch = (url,init) => String(url).startsWith('/api/scenarios?')
         ? new Promise(resolve => { requests.finishScripts = () => resolve(requests.json(
             Array.from({length:44},(_,i)=>({id:200+i, title:'玩家版'+i, author:'新作者',
                 playerCount:4, ruleset_id:'coc7', can_read_body:false}))
         )); }) : previous(url,init);
       window.switchMainTab('scenario');
    }""")
    cards = page.locator("#scenarioList .scenario-card")
    assert cards.count() == 0
    page.evaluate("requests.finishScripts()")
    page.wait_for_function("document.querySelectorAll('#scenarioList .scenario-card').length===44")
    assert "玩家版43" in cards.last.text_content()
    assert page.locator("#scenarioList .player-intro").count() == 44
    assert not page.locator("#scenarioList :is(.play-scenario,.delete-scenario,.edit-scenario)").count()


@pytest.mark.parametrize("reason", ["read", "error", "navigation", "click", "key", "timeout", "user", "role", "access", "impersonation", "abort"])
def test_startup_background_reads_release_and_do_not_replay_writes(page, reason):
    result = page.evaluate("""async reason => {
        const calls = [], ctrl = new AbortController();
        let ok,fail;
        const original = window.fetch;
        window.fetch = async (url,init) => {
            // 启动后的用户刷新还会触发这三项正常读取，交给页面本身的模拟端点。
            if(init.method === "GET" && ["/api/plugins/ui","/api/users","/api/characters"].includes(url))
                return original(url,init);
            if(url !== "/api/room-archives" || init.signal === ctrl.signal)
                calls.push([url,init.method]);
            return requests.json([]);
        };
        const read = new Promise((res,rej)=>{ok=res;fail=rej;});
        TrpgApi.prioritizeRoom(read);
        // 应用语言配置会重绘同一身份，不应抢占回房流量。之后真正切号仍须放行。
        window.dispatchEvent(new CustomEvent("trpg:user-changed", {detail:window.currentUser}));
        await Promise.resolve();
        const start=performance.now();
        const queued = TrpgApi.get('/api/room-archives',{signal:ctrl.signal}).then(()=>true,e=>e.name);
        await TrpgApi.post('/api/rooms', {});
        await TrpgApi.get('/api/rooms/abc?message_limit=50');
        const early = calls.length;
        const change = {user:{user_id:82}, role:{role:"new-role"}, access:{access:{newScope:true}},
            impersonation:{impersonated_by:82}}[reason];
        if(change) {
            window.currentUser = {...currentUser, ...change};
            window.dispatchEvent(new CustomEvent('trpg:user-changed',{detail:currentUser}));
        }
        if(reason==='abort'){ctrl.abort();ok();}
        if(reason==='navigation')window.dispatchEvent(new CustomEvent('trpg:tab-changed',{detail:{tabId:'scenario'}}));
        if(reason==='click')window.dispatchEvent(new Event('pointerdown'));
        if(reason==='key')window.dispatchEvent(new Event('keydown'));
        if(reason==='read')ok();
        if(reason==='error')fail(new Error("offline"));
        const result=await queued;
        window.fetch=original;
        return {early,result,calls,delay:performance.now()-start};
    }""", reason)
    assert result["early"] == 2, result["calls"]
    calls = result["calls"]
    assert calls[:2] == [["/api/rooms", "POST"], ["/api/rooms/abc?message_limit=50", "GET"]]
    assert calls.count(["/api/rooms", "POST"]) == 1
    if reason in ("abort", "user", "role", "access", "impersonation"):
        assert result["result"] == "AbortError" and not any(path == "/api/room-archives" for path, _ in calls)
    else:
        assert result["result"] is True
        assert sum(path == "/api/room-archives" for path, _ in calls) == 1
    assert (700 <= result["delay"] < 2500 if reason == "timeout" else result["delay"] < 700)


def test_import_progress_actions_and_no_idle_rerender(page):
    seed(page, 25)
    values = page.evaluate("""async () => {
        const c = scenarioController;
        clearInterval(c.importRefreshTimer);
        c.model.isAuthenticated = true;
        const jobs = ["done","needs_main","failed","pending","cancelled"].map((status,i) => ({
            id:String(i), source_filename:"团"+i, status, progress: 33,
            metadata:{mode:"package"}, stage_meta:{processedChunks:1,totalChunks:3},
            current_stage:"embedding"
        }));
        const paths = [], calls = [];
        const prev = fetch;
        window.fetch = async (url, options) => {
            if (!String(url).includes("/api/scripts/import/")) return prev(url, options);
            paths.push(String(url));
            return requests.json(url.includes("/jobs") ? jobs : {...jobs[0],preview:{title:"档案"}});
        };
        await c.refreshImportJobs();
        const container = document.getElementById("scenarioImportJobs");
        const node = container.firstElementChild;
        await c.refreshImportJobs();
        const stable = node === container.firstElementChild;
        const actions = Array.from(container.children, row =>
            Array.from(row.querySelectorAll("[data-import-job-action]"), b => b.dataset.importJobAction));
        c.model.retryImportJob = async (...args) => calls.push(["retry",...args]);
        c.model.deleteImportJob = async id => calls.push(["delete",id]);
        c.model.abandonImportJob = async id => calls.push(["discard",id]);
        window.TrpgDialog = {confirm:async () => true};
        c.view.showMessage = () => {};
        c.resumeArchiveImport = async j => calls.push(["main",j.id]);
        c.view.showImportReview = async preview => { calls.push(["review",preview.title]); return null; };
        await c.onImportJobOpen(jobs[0]);
        await c.onImportJobOpen(jobs[1]);
        await c.onImportJobRetry(jobs[2]);
        await c.onImportJobAbandon(jobs[4]);
        await c.onImportJobAbandon(jobs[0]);
        await c.onImportJobAbandon(jobs[1]);
        const result = await c.model.waitForImportJob("3");
        jobs[3].progress = 45;
        await c.refreshImportJobs();
        return {actions,stable,calls,paths,changed:node !== container.firstElementChild,
            title:result.preview.title, text:container.textContent};
    }""")
    assert values["stable"] and values["changed"] and "45%" in values["text"]
    assert values["actions"] == [["open","abandon"], ["open","abandon"], ["retry","abandon"],
                                  ["open"], ["retry","abandon"]]
    assert values["calls"] == [["review","档案"], ["main","1"], ["retry","2","embedding"],
                               ["discard","4"], ["delete","0"], ["delete","1"]]
    assert values["title"] == "档案"
    assert "/api/scripts/import/jobs?view=progress" in values["paths"]
    assert "/api/scripts/import/3?view=watch" in values["paths"]


@pytest.mark.parametrize("stage", ["poll", "fetch", "modal", "edit", "save"])
def test_import_cannot_cross_account(page, stage):
    seed(page, 30)
    result = page.evaluate("""async stage => {
        const c = scenarioController;
        clearInterval(c.importRefreshTimer);
        c.model.isAuthenticated = true;
        const job = {id:"old",status:"done",source_filename:"旧号资料",script_id:15};
        const full = {...job,preview:{title:"旧号资料", playerCount:3, modules:[]}};
        const edited = {title:"旧号校订"};
        const events = [];
        let release, ready;
        const paused = new Promise(r => release = r);
        const pending = new Promise(r => ready = r);
        const stop = async () => { ready(); await paused; };
        c.model.listImportJobs = async () => {
            if (window.currentUser.user_id === 2) return [];
            if (stage === "poll") await stop();
            return [job];
        };
        c.model.getImportJob = async () => { if (stage === "fetch") await stop(); return full; };
        if (stage !== "modal") c.view.showImportReview = async () => {
            events.push("edit");
            if (stage === "edit") await stop();
            return edited;
        };
        c.model.saveImportPreview = async () => { events.push("save"); if (stage === "save") await stop(); };
        c.model.publishImport = async () => { events.push("publish"); return full.preview; };
        const op = stage === "poll" ? c.refreshImportJobs() : c.reviewImportJob(job);
        const modal = () => document.querySelector(".scenario-import-review");
        if (stage !== "modal") await pending;
        else {
            await new Promise(r => setTimeout(r,80));
            if (!modal()) throw Error("review not open");
        }
        window.currentUser = {user_id:2,username:"reader",role:"USER"};
        window.dispatchEvent(new CustomEvent("trpg:user-changed", {detail:window.currentUser}));
        release();
        if (stage === "modal") await new Promise(r => setTimeout(r,125));
        const leaked = !!modal();
        modal()?.querySelector("[data-review-close]").click();
        await op;
        return {events, leaked, rows:c.view.currentImportJobs.length};
    }""", stage)
    assert not result["leaked"] and result["rows"] == 0
    assert result["events"] == {"save": ["edit", "save"], "edit": ["edit"]}.get(stage, [])


def test_already_saved_trigger_is_not_reposted(page):
    result = page.evaluate("""async () => {
        window.currentRoom = requests.room("live");
        const writes = [];
        TrpgApi.post = async (url,body) => {
            writes.push([url,body.content]);
            return {success:true,data:{...body,id:"saved"}};
        };
        const msg = {type:"trigger",content:"线索",id:"a",persisted_room_id:"live"};
        const once = await persistDirectRoomMessage(msg);
        const wrongRoom = await persistDirectRoomMessage({...msg,persisted_room_id:"other"});
        const classic = await persistDirectRoomMessage({type:"trigger",content:"附件"});
        window.currentRoom.invisible_view = true;
        const hidden = await persistDirectRoomMessage(msg);
        return [once?.id,wrongRoom,classic?.id,hidden,writes];
    }""")
    assert result == ["a", None, "saved", None, [["/api/rooms/live/messages", "附件"]]]


@pytest.mark.parametrize("action", ["background", "cancel", "early-cancel", "error", "success", "switch"])
def test_import_watch_leaves_background_alone(page, action):
    seed(page, 32)
    state = page.evaluate("""async action => {
        const c = scenarioController;
        clearInterval(c.importRefreshTimer);
        let reads = 0;
        const writes = [], notes = [], reviews = [];
        c.view.showMessage = (m) => notes.push(m);
        c.model.isAuthenticated = true;
        c.model.listImportJobs = async () => [];
        c.model.cancelImportJob = async id => { writes.push(id); if (action === "error") throw Error("未取消"); };
        c.reviewImportJob = async j => reviews.push(j.id);
        const task = c.bindImportProgress(c.importGuard());
        const controls = c.view.importProgressHandlers;
        let release;
        c.model.getImportJob = async id => {
            ++reads;
            return new Promise(r => release = () => r({id,status:"done",progress:100}));
        };
        if (action === "early-cancel") await controls.onCancel();
        const op = c.followImport(task,"a","长团","剧本");
        let other;
        if (action === "background") {
            controls.onBackground();
            other = c.bindImportProgress(c.importGuard());
        }
        if (action === "switch") {
            window.currentUser = {user_id:2, role:"USER"};
            window.dispatchEvent(new CustomEvent("trpg:user-changed", {detail:window.currentUser}));
        }
        if (action === "cancel" || action === "error") await controls.onCancel();
        if (release) release();
        await op;
        return {reads,writes,notes,reviews,handlers:!!c.view.importProgressHandlers};
    }""", action)
    assert state["writes"] == (["a"] if action in {"cancel","error","early-cancel"} else [])
    assert state["reviews"] == (["a"] if action == "success" else [])
    assert state["reads"] == (0 if action == "early-cancel" else 1)
    assert state["handlers"] == (action == "background")
    if action == "error":
        assert len(state["notes"]) == 1 and "未取消" in state["notes"][0]


@pytest.mark.parametrize(("tone","width"), [("day",390), ("night",1440), ("night",320)])
def test_notice_contrast_and_controls(page, tone, width):
    page.set_viewport_size(dict(width=width,height=800))
    page.emulate_media(reduced_motion="reduce")
    results = page.evaluate("""tone => {
        const id = "pattern_tome";
        ThemeRegistry.setSiteConfig([id], {});
        ThemeRegistry.savePersonal(id, {[id]:{tomeTone:tone}});
        ThemeRegistry.activate(id);
        const container = document.querySelector(".notification-container");
        container.replaceChildren();
        showNotification("站点已关闭实时沉浸配乐。","warning");
        scenarioController.view.showMessage("导入成功");
        scenarioController.view.showMessage("资料读取失败 <b>请重试</b>",true);
        const luminance = text => text.match(/[0-9.]+/g).slice(0,3)
            .map(x => x/255).map(x => x <= 0.04045 ? x/12.92 : ((x+0.055)/1.055)**2.4)
            .reduce((sum,v,i) => sum+v*[.2126,.7152,.0722][i],0);
        const positions = [...container.children].map(e => {
            const r=e.getBoundingClientRect(), styles=getComputedStyle(e);
            const b=luminance(styles.backgroundColor)+.05, c=luminance(styles.color)+.05;
            return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,ratio:Math.max(b/c,c/b),
                clear:styles.pointerEvents === "none" && styles.animationName === "none"};
        });
        return {positions,safe:!container.querySelector("b") && container.textContent.includes("<b>"),
          live:container.getAttribute("role"), expanded:document.documentElement.scrollWidth > innerWidth};
    }""", tone)
    assert results["live"] == "status" and results["safe"] and not results["expanded"]
    assert len(results["positions"]) == 3
    previous = 52
    for pos in results["positions"]:
        assert pos["clear"] and pos["ratio"] >= 4.5, pos
        assert 0 <= pos["left"] < pos["right"] <= width and pos["top"] >= previous
        previous = pos["bottom"]


@pytest.mark.parametrize("mode", ["success", "account", "guest"])
def test_room_prefetch_waits_for_auth_and_guards_slow_settings(browser, mode):
    from test_room_list_ui import MOCK, ORIGIN, serve

    tab = browser.new_page(service_workers="block")
    tab.set_default_timeout(4500)
    tab.route("**/*", serve)
    tab.context.add_cookies([dict(name="trpg_last_room_1", value="live", url=ORIGIN)])
    tab.add_init_script(MOCK + """
        const earlier = window.fetch;
        window.fetch = (url, init) => {
            if (url === "/api/config/general") return new Promise(r => {
                requests.continue = () => r(requests.json({config:{}}));
            });
            if (url === "/api/auth/status") return new Promise(r => {
                requests.login = signed => r(requests.json(signed ? user : null));
            });
            return earlier(url, init);
        };
    """)
    try:
        tab.goto(ORIGIN)
        tab.wait_for_function("() => Boolean(requests.login && requests.continue)")
        assert tab.evaluate("requests.detail.length === 0 && !window.currentRoom")
        tab.evaluate("ok => requests.login(ok)", mode != "guest")
        if mode != "guest":
            tab.wait_for_function("requests.detail.length === 1")
            assert tab.evaluate("!window.currentRoom && !requests.live.length")
            if mode == "account":
                tab.evaluate("""() => {
                    window.currentUser = {...window.currentUser, user_id:2};
                    dispatchEvent(new CustomEvent("trpg:user-changed", {detail:window.currentUser}));
                }""")
        tab.evaluate("requests.continue()")
        if mode == "guest":
            tab.wait_for_selector("#loginButton", state="visible")
            assert tab.evaluate("requests.detail.length === 0 && !window.currentRoom")
        else:
            tab.wait_for_function("requests.live.length > 0")
            assert tab.evaluate("requests.detail.length === 1")
            if mode == "success":
                tab.wait_for_function("window.currentRoom?.id === 'live'")
            else:
                assert tab.evaluate("!window.currentRoom")
    finally:
        tab.close()


@pytest.mark.parametrize("width,height", [(320, 568), (390, 844), (704, 380), (768, 980)])
def test_late_agent_does_not_cover_the_last_message_or_push_the_scroll_position(page, width, height):
    page.set_viewport_size(dict(width=width, height=height))
    page.evaluate("requests.live[0].finish('live')")
    page.locator('#saveList [data-room-id=live] .view-room-btn').evaluate("el => el.click()")
    page.wait_for_function("window.currentRoom?.id === 'live'")
    page.wait_for_selector("#home.active:not(.v2-open) #homeChatBody[data-room-layout=conversation] #chatHistory")
    result = page.evaluate("""async () => {
        const $=s=>document.querySelector(s);
        const tick=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
        const list=$('#chatHistory'), box=$('#chatComposer');
        const msg=document.createElement('div');
        msg.textContent='测试文字'.repeat(1000);
        list.replaceChildren(msg);
        list.scrollTop=list.scrollHeight;
        const layer=document.createElement('div');
        layer.className='agent-ball-layer';
        layer.innerHTML='<button class="agent-ball">AI</button>';
        layer.style.transform='translate3d('+(innerWidth-80)+'px,'+(innerHeight-80)+'px,0px)';
        $('#react-agent-portalroot').appendChild(layer);
        await tick();
        const bounds=()=>layer.querySelector('button').getBoundingClientRect();
        const before=bounds(), limit=box.getBoundingClientRect().top;
        const gap=list.scrollHeight-list.scrollTop-list.clientHeight;
        const end=msg.getBoundingClientRect().bottom;
        box.style.setProperty('min-height',(box.offsetHeight+30)+'px','important');
        await tick();
        const until=performance.now()+1000;
        while(bounds().bottom>box.getBoundingClientRect().top && performance.now()<until) await tick();
        const bottom2=bounds().bottom, limit2=box.getBoundingClientRect().top;
        layer.style.transform="translate3d(8px,106px,0px)";
        await tick();
        const moved=bounds().top;
        layer.remove();
        return {gap, end, limit, y:before.y, bottom:before.bottom, moved, bottom2, limit2};
    }""")
    assert abs(result["gap"]) <= 1
    assert result["end"] <= result["y"] < result["bottom"] <= result["limit"], result
    assert result["bottom2"] <= result["limit2"] < result["limit"], result
    assert result["moved"] == 106


def test_real_agent_window_closes_above_mobile_room_controls(browser):
    from test_room_list_ui import MOCK, ORIGIN, serve

    tab = browser.new_page(viewport=dict(width=390, height=844), service_workers="block")
    tab.route("**/*", serve)
    tab.add_init_script(MOCK + """
        const mock = window.fetch;
        window.fetch = (url, init) => {
            if (url === "/api/agent/status")
                return Promise.resolve(requests.json({
                    enabled:true, can_use:true, role:"OWNER", permissions:[], tools:[], room_tools:[],
                    usage_today:{}, turns_last_hour:0, limits:{max_tool_rounds:2, max_message_chars:1024,
                        max_turns_per_hour:60, daily_token_budget:1000}
                }));
            return mock(url, init);
        };
    """)
    try:
        tab.goto(ORIGIN)
        tab.wait_for_function("requests.live.length === 1")
        tab.locator("#declineCookieConsent").click()
        tab.evaluate("requests.live[0].finish('live')")
        tab.locator('#saveList [data-room-id=live] .view-room-btn').evaluate("el => el.click()")
        tab.wait_for_function("window.currentRoom?.id === 'live'")
        # 本地模拟套接字不连接服务器，补发实际进房后收到的成员变更通知。
        tab.evaluate("window.TrpgSocket.receive('room_members_changed', {room_id:'live'})")
        tab.set_default_timeout(7500)
        tab.locator("#roomArrival").wait_for(state="hidden")
        for width, height in [(390, 844), (320, 568), (704, 380)]:
            tab.set_viewport_size(dict(width=width, height=height))
            tab.locator(".agent-ball").click()
            dialog = tab.locator(".agent-window")
            dialog.wait_for(state="visible")
            box = dialog.bounding_box()
            assert box["width"] <= width + 1 and box["height"] <= height + 1
            dialog.locator('button[title="关闭窗口"]').click()
            dialog.wait_for(state="hidden")
            assert tab.evaluate("!document.body.classList.contains('mobile-members-open')")
    finally:
        tab.close()
