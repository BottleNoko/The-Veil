"""构建后验证房间列表并发与旧响应隔离，浏览器只读本地构建文件和合成数据。"""
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "dist/public"
VENDOR = ROOT / "data/assets/vendor"
ORIGIN = "http://127.0.0.1:19087"

# 故意让请求在 abort 后仍可交付，验证渲染层不会接纳失效的结果。
MOCK = """
const realFetch = window.fetch;
window.requests = {live: [], old: [], scenarios: [], detail: [], nodes: [], previews: [], nodeWrites: []};
const user = {user_id: 1, username: 'host', role: 'OWNER'};
const json = data => new Response(JSON.stringify({success: true, data}), {
  headers: {'Content-Type': 'application/json'}
});
function room(id) {
  return {id, name: id, creator_id: 1, room_mode: 'manual', ai_kp_enabled: false,
          scenario_id: 7, ruleset_id: 'coc7', pulp_level: 'medium', messages: [],
          members: [{user_id: 1, username: 'host', status: 'active'}]};
}
Object.assign(requests, {room, json});
window.fetch = (input, options = {}) => {
  const {pathname, search} = new URL(input.url || input, location.href);
  if (!pathname.startsWith('/api/')) return realFetch(input, options);
  if (pathname === '/api/auth/status' && window.deferLogin) {
    return new Promise(resolve => requests.identify = account => resolve(json(account)));
  }
  if (pathname === '/api/rooms' || pathname === '/api/room-archives') {
    const queue = pathname === '/api/rooms' ? requests.live : requests.old;
    return new Promise((resolve, reject) => queue.push({
      signal: options.signal,
      finish: (...ids) => resolve(json(ids.map(room))),
      fail: () => reject(new Error('test failure'))
    }));
  }
  if (pathname === '/api/scenarios') {
    requests.scenarios.push(search);
    return Promise.resolve(json([
      ...[1, 2, 3].map(id => ({id, title: '剧本' + id, playerCount: 3, ruleset_id: 'coc7'})),
      {id: 7, title: '大湖', author: '甲', playerCount: 3, ruleset_id: 'coc7'}]));
  }
  if (pathname.includes('/nodes')) {
    // 节点测试只有合成数据。拦截所有写操作，仅统计意外发起的调用。
    if ((options.method || 'GET') !== 'GET') {
      requests.nodeWrites.push(pathname);
      return Promise.resolve(json(null));
    }
    if (!requests.pauseNodes) return Promise.resolve(json({nodes: []}));
    return new Promise(resolve => {
      if (pathname.endsWith('/nodes')) requests.nodes.push({
        pathname, finish: (...names) => resolve(json({nodes: names.map(filename => ({filename}))}))
      });
      else requests.previews.push({
        pathname, finish: content => resolve(json({messages: [{sender: 'test', content}]}))
      });
    });
  }
  if (pathname === '/api/rooms/live') {
    requests.detail.push(search);
    return Promise.resolve(json(room('live')));
  }
  if (pathname === '/api/rooms/late') {
    return new Promise(resolve => { requests.finishDetail = () => resolve(json(room('late'))); });
  }
  if (pathname === '/api/rooms/legacy') return Promise.resolve(json(null));
  if (pathname === '/api/room-archives/legacy') return Promise.resolve(json(room('legacy')));
  if (pathname.endsWith('/console/log')) return Promise.resolve(json({entries: []}));
  const data = {
    '/api/setup/status': {setup_required: false, owner_exists: true},
    '/api/auth/status': user,
    '/api/agent/status': {enabled:false,tools:[],room_tools:[],role:"OWNER",limits:{max_message_chars:4000}},
    '/api/config/general': {config: {}}
  };
  return Promise.resolve(json(data[pathname] || []));
};
"""

SOCKET = """
window.io = () => {
  const listeners = {};
  return {connected: true, emit() {}, disconnect() {},
    on(name, fn) { (listeners[name] ||= []).push(fn); return this; },
    receive(name, data) { for (const fn of listeners[name] || []) fn(data); }
  };
};
"""


def serve(route):
    url = urlsplit(route.request.url)
    if url.netloc != urlsplit(ORIGIN).netloc:
        return route.abort()
    if url.path == "/":
        html = (PUBLIC / "index.html").read_text(encoding="utf-8")
        html = re.sub(r'<link[^>]+href="https?://[^>]+>', '', html)
        return route.fulfill(body=html, content_type="text/html")
    if url.path == "/assets/vendor/socket.io/socket.io.min.js":
        return route.fulfill(body=SOCKET, content_type="application/javascript")
    vendor = url.path.startswith("/assets/vendor/")
    base = VENDOR if vendor else PUBLIC
    path = (base / url.path.removeprefix("/assets/vendor/" if vendor else "/")).resolve()
    if path.is_relative_to(base) and path.is_file():
        return route.fulfill(path=str(path))
    return route.abort()


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    if not (PUBLIC / "js/boot").is_dir():
        pytest.skip("请先构建前端")
    with pw.sync_playwright() as playwright:
        executable = next((path for path in (
            Path(playwright.chromium.executable_path),
            Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
            Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        ) if path.is_file()), None)
        if not executable:
            pytest.skip("需要 Chromium")
        instance = playwright.chromium.launch(executable_path=str(executable))
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page(service_workers="block")
    errors = []
    tab.on("pageerror", lambda error: errors.append(error.stack))
    tab.set_default_timeout(5000)
    tab.route("**/*", serve)
    tab.add_init_script(MOCK)
    tab.goto(ORIGIN)
    tab.wait_for_function("requests.live.length === 1 && requests.old.length === 1")
    yield tab
    tab.close()
    assert not errors, "\n".join(errors)


def cards(page):
    return page.locator("#saveList [data-room-id]").evaluate_all("els => els.map(el => el.dataset.roomId)")


def test_live_rooms_ready_while_archive_pending(page):
    page.evaluate("""() => {
      window.switchMainTab('save');
      window.loadRoomsList();
      window.TrpgSocket.receive('room_presence_changed', {room_id: 'live', online_count: 1, member_count: 2});
      requests.live[0].finish('live');
    }""")
    page.wait_for_selector('#saveList [data-room-id="live"]')
    assert page.evaluate("[requests.live.length, requests.old.length]") == [1, 1]
    live = page.locator('#saveList [data-room-id="live"]')
    assert "1/2" in live.inner_text() and "中通俗" in live.inner_text()
    live.evaluate("el => window.firstCard = el")
    live.locator(".view-room-btn").click()
    page.wait_for_function("window.currentRoom?.id === 'live'")
    assert "?message_limit=50" in page.evaluate("requests.detail")
    page.evaluate("window.TrpgSocket.receive('room_members_changed', {room_id: 'live'})")
    assert "?message_limit=0" in page.evaluate("requests.detail")
    page.evaluate("requests.old[0].finish('live', 'legacy')")
    page.wait_for_function("document.querySelectorAll('#saveList [data-room-id]').length === 2")
    assert cards(page) == ["live", "legacy"]
    assert live.evaluate("el => el === window.firstCard")
    page.locator("#switchScenario").evaluate("button => button.click()")
    page.wait_for_selector("#roomSwitchScenarioSelect")
    assert "大湖" in page.locator("#roomSwitchScenarioSelect").text_content()
    assert page.evaluate("requests.scenarios") == ["?view=summary"]


def test_first_connection_reconnect_and_failed_archive(page):
    page.evaluate("requests.live[0].finish('first'); requests.old[0].fail()")
    page.wait_for_function("document.querySelector('#saveList [data-room-id]')")
    page.evaluate("window.TrpgSocket.receive('connect')")
    page.locator('#sidebar [data-tab="save"]').evaluate("el => el.click()")
    assert page.evaluate("[requests.live.length, requests.old.length]") == [1, 1]
    page.evaluate("""() => {
      window.loadRoomsList();
      window.TrpgSocket.receive('connect');
      requests.old[2].finish('new', 'legacy');
      requests.live[2].finish('new');
    }""")
    assert page.evaluate("requests.live[1].signal.aborted && requests.old[1].signal.aborted")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=legacy]')")
    page.evaluate("requests.live[1].finish('stale'); requests.old[1].finish('stale')")
    assert cards(page) == ["new", "legacy"]


@pytest.mark.parametrize("trigger", ["early-connect", "late-connect", "sidebar-only"])
def test_initial_room_failure_can_recover_without_duplicate_reads(page, trigger):
    sidebar = page.locator('#sidebar [data-tab="save"]')
    if trigger == "early-connect":
        page.evaluate("window.TrpgSocket.receive('connect')")
        sidebar.evaluate("el => el.click()")
    # 获取同一轮请求作为同步点，不依赖模拟慢网时的固定延时。
    page.evaluate("""() => {
      const initial = window.loadRoomsList();
      requests.live[0].fail();
      return initial;
    }""")
    if trigger == "late-connect":
        page.evaluate("window.TrpgSocket.receive('connect')")
    elif trigger == "sidebar-only":
        sidebar.evaluate("el => el.click()")
    assert page.evaluate("requests.live.length") == 2

    # 补拉本身失败不能循环重试。下次进入房间页仍能恢复，成功后再切页不额外发请求。
    page.evaluate("""() => {
      const retry = window.loadRoomsList();
      requests.live[1].fail();
      return retry;
    }""")
    assert page.evaluate("requests.live.length") == 2
    sidebar.evaluate("el => el.click()")
    page.evaluate("requests.live[2].finish('restored'); requests.old[0].finish('legacy')")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=legacy]')")
    sidebar.evaluate("el => el.click()")
    assert cards(page) == ["restored", "legacy"]
    assert page.evaluate("[requests.live.length, requests.old.length]") == [3, 1]


def test_eviction_replaces_an_inflight_list_and_stale_responses_cannot_restore_it(page):
    page.evaluate("requests.live[0].finish('live')")
    page.locator("#saveList [data-room-id=live] .view-room-btn").evaluate("el => el.click()")
    page.wait_for_function("window.currentRoom?.id === 'live'")
    page.evaluate("""() => {
      window.loadRoomsList();
      window.TrpgSocket.receive('room_evicted', {room_id: 'live'});
      requests.live[2].finish('remaining');
      requests.old[1].finish();
    }""")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=remaining]')")
    page.evaluate("requests.live[1].finish('live'); requests.old[0].finish('stale')")
    assert page.evaluate("window.currentRoom === null")
    assert cards(page) == ["remaining"]


def test_account_change_clears_results_even_if_old_archive_arrives_late(page):
    page.evaluate("requests.live[0].finish('late')")
    page.locator("#saveList [data-room-id=late] .view-room-btn").evaluate("el => el.click()")
    page.evaluate("""() => {
      window.currentUser = {...window.currentUser, user_id: 2};
      window.dispatchEvent(new CustomEvent('trpg:user-changed', {detail: window.currentUser}));
      requests.old[0].finish('hidden');
      requests.finishDetail();
    }""")
    assert cards(page) == []
    page.evaluate("requests.live[1].finish(); requests.old[1].finish('other')")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=other]')")
    assert cards(page) == ["other"]
    assert page.evaluate("window.currentRoom === null")
    page.evaluate("window.TrpgSocket.receive('session_expired')")
    assert cards(page) == []
    assert page.locator("#auth-modal").is_visible()


def test_fresh_read_reuses_pending_archive_and_legacy_detail_still_opens(page):
    page.evaluate("requests.live[0].finish('first')")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=first]')")
    page.evaluate("""() => {
      window.loadRoomsList();
      window.loadRoomsList();
      requests.live[1].finish('second');
      requests.old[0].finish('second', 'legacy');
    }""")
    page.wait_for_function("document.querySelector('#saveList [data-room-id=legacy]')")
    assert page.evaluate("[requests.live.length, requests.old.length]") == [2, 1]
    assert cards(page) == ["second", "legacy"]
    page.locator("#saveList [data-room-id=legacy] .view-room-btn").evaluate("el => el.click()")
    page.wait_for_function("window.currentRoom?.id === 'legacy'")
    assert page.evaluate("window.currentRoom.archived && window.currentRoom.invisible_view")


def test_create_picker_uses_shared_catalog_and_one_navigation(page):
    page.evaluate("requests.live[0].finish(); requests.old[0].finish()")
    page.wait_for_function("document.querySelector('#saveList > *')")
    page.evaluate("""async () => {
      window.visits = 0;
      window.addEventListener('trpg:tab-changed', e => {if (e.detail.tabId === 'save') window.visits++});
      await window.openCreateRoomWithScenario(7);
    }""")
    assert page.evaluate("window.visits") == 1
    assert page.evaluate("requests.scenarios") == ["?view=summary"]
    assert "大湖" in page.locator("#roomScenarioSelected").text_content()
    assert not page.locator("#roomPulpLevel").is_disabled()


def test_picker_reuses_options_and_tracks_empty_search(page):
    page.evaluate("""async () => {
      requests.live[0].finish();
      requests.old[0].finish();
      await window.openCreateRoomWithScenario(1);
    }""")
    field = page.locator("#roomScenarioSearch")
    field.fill("剧本")
    options = page.locator("#roomScenarioList .room-scenario-option")
    assert options.count() == 3
    assert page.locator("#roomScenarioEmpty").evaluate("el => el.hidden")
    first = options.first.element_handle()
    field.press("ArrowDown")
    field.press("ArrowDown")
    assert first.evaluate("el => el === el.parentNode?.firstElementChild")
    assert options.nth(2).evaluate("el => el.classList.contains('is-active')")
    field.press("Enter")
    assert "剧本3" in page.locator("#roomScenarioSelected").text_content()
    field.fill("无匹配")
    assert options.count() == 0
    assert page.locator("#roomScenarioEmpty").is_visible()


def open_room_with_delayed_nodes(page):
    page.evaluate("requests.pauseNodes = true; requests.live[0].finish('live', 'late'); requests.old[0].finish()")
    page.locator("#saveList [data-room-id=live] .view-room-btn").evaluate("el => el.click()")
    page.wait_for_function("requests.nodes.length === 1")


def switch_to_second_room(page):
    page.locator("#backToSaveList").evaluate("el => el.click()")
    page.locator("#saveList [data-room-id=late] .view-room-btn").evaluate("el => el.click()")
    page.evaluate("requests.finishDetail()")
    page.wait_for_function("window.currentRoom?.id === 'late' && requests.nodes.length === 2")
    assert page.locator("#saveNodeList [data-node-filename]").count() == 0
    assert not page.locator("#saveNodePreviewContent").text_content()


def test_late_nodes_cannot_replace_a_different_room_or_newer_list(page):
    open_room_with_delayed_nodes(page)
    switch_to_second_room(page)
    assert page.evaluate("requests.nodes.map(n => n.pathname)") == ["/api/rooms/live/nodes", "/api/rooms/late/nodes"]
    page.evaluate("requests.nodes[1].finish('late.json'); requests.nodes[0].finish('live.json')")
    node = page.locator("#saveNodeList .preview-node-btn")
    assert node.get_attribute("data-node-filename") == "late.json"
    page.evaluate("""() => {
      window.refreshRoomNodes();
      window.refreshRoomNodes();
      requests.nodes[3].finish('new.json');
      requests.nodes[2].finish('stale.json');
    }""")
    assert node.get_attribute("data-node-filename") == "new.json"


def test_preview_and_pending_confirmation_cannot_target_a_new_room(page):
    open_room_with_delayed_nodes(page)
    page.evaluate("requests.nodes[0].finish('same.json', 'other.json')")
    page.locator("#saveNodeList .preview-node-btn").first.evaluate("el => el.click()")
    page.locator("#saveNodeList .preview-node-btn").last.evaluate("el => el.click()")
    page.evaluate("requests.previews[1].finish('最新预览'); requests.previews[0].finish('过期预览')")
    page.wait_for_selector("#saveNodePreviewModal.show")
    preview = page.locator("#saveNodePreviewContent")
    assert "最新预览" in preview.text_content() and "过期预览" not in preview.text_content()
    page.evaluate("""() => {
      window.TrpgDialog = {confirm: () => new Promise(ok => {requests.decide = () => ok(true)})};
      window.detachedButton = document.querySelector('#saveNodeList .load-node-btn');
      document.querySelector('#saveNodeList .delete-node-btn').click();
    }""")
    switch_to_second_room(page)
    page.evaluate("requests.nodes[1].finish('same.json', 'other.json')")
    page.wait_for_function("document.querySelector('#saveNodeList .load-node-btn')")
    page.evaluate("""() => {
      requests.decide();
      detachedButton.click();
      document.querySelector('#loadNodeFromPreviewBtn').click();
    }""")
    assert page.evaluate("requests.nodeWrites") == []


def test_mock_restore_response_cannot_replace_the_next_rooms_chat(page):
    open_room_with_delayed_nodes(page)
    page.evaluate("requests.nodes[0].finish('same.json')")
    # 仅模拟确认过的恢复回执，在 API 客户端方法边界替换，不提交 HTTP 写请求。
    page.evaluate("""() => {
      window.TrpgApi.post = (path) => new Promise(ok => {
        requests.target = path;
        requests.finishRestore = () => ok({success: true, data: {messages: [{content: '旧消息'}]}});
      });
    }""")
    page.locator("#saveNodeList .load-node-btn").evaluate("el => el.click()")
    assert page.evaluate("requests.target") == "/api/rooms/live/nodes/same.json/restore"
    switch_to_second_room(page)
    page.evaluate("""() => {
      requests.rendered = [];
      window.renderChatMessages = messages => requests.rendered.push(messages);
      requests.finishRestore();
    }""")
    assert page.evaluate("[requests.rendered, requests.nodes.length, requests.nodeWrites]") == [[], 2, []]


@pytest.mark.parametrize("change", ["room", "account"])
def test_pending_preview_does_not_reopen_after_switch(page, change):
    open_room_with_delayed_nodes(page)
    page.evaluate("requests.nodes[0].finish('same.json')")
    page.locator("#saveNodeList .preview-node-btn").evaluate("el => el.click()")
    if change == "room":
        switch_to_second_room(page)
        page.evaluate("requests.nodes[1].finish('same.json')")
    else:
        page.evaluate("""() => {
          window.currentUser = {...window.currentUser, user_id: 2};
          window.dispatchEvent(new CustomEvent('trpg:user-changed', {detail: window.currentUser}));
        }""")
        assert page.locator("#saveNodeList [data-node-filename]").count() == 0
    page.evaluate("requests.previews[0].finish('旧预览')")
    assert not page.locator("#saveNodePreviewContent").text_content()
    assert not page.locator("#saveNodePreviewModal.show").count()

@pytest.mark.parametrize("mode", ["card", "cardless", "preset", "member", "cancel", "stale", "spectator"])
def test_room_detail_entry_order(page, mode):
    steps = page.evaluate("""async mode => {
      const events = [];
      const {room, json} = requests;
      const target = {...room('live'), room_code: 'TEST', members: mode === 'member' ? room('live').members : []};
      window.currentUser.role = 'USER';
      const fetch = window.fetch;
      window.fetch = (url, options = {}) => {
        const path = new URL(url, location.href).pathname;
        if (path === '/api/rooms/live') return Promise.resolve(json(target));
        if (path !== '/api/rooms/join') return fetch(url, options);
        events.push(JSON.parse(options.body));
        if (mode === 'stale') ++roomDetailVersion;
        return Promise.resolve(json(target));
      };
      window.promptRoomEntryCharacterSelection = async () => mode === 'cancel' ? null : {
        characterCard: mode === 'card' ? {id:'card'} : null,
        spectator: mode === 'spectator', presetCardId: mode === 'preset' ? 'preset' : null
      };
      window.enterRoom = async r => events.push(r.id);
      window.offerPresetCardAfterEntry = async () => events.push('offer');
      window.bindSelfPresetCard = async (_, id) => {events.push(id); return true;};
      await openRoomDetail('live');
      return events;
    }""", mode)
    join = {"room_code": "TEST"}
    assert steps == {
        "card": [{**join, "character_card": {"id": "card"}}, "live"],
        "cardless": [join, "live", "offer"],
        "preset": [join, "live", "preset"],
        "spectator": [{**join,"participation":"spectator"}, "live"],
        "member": ["live"],
        "cancel": [],
        "stale": [join],
    }[mode]


def test_get_sharing_is_scoped_and_retryable(browser):
    tab = browser.new_page(service_workers="block")
    try:
        tab.add_script_tag(path=str(PUBLIC / "js/api-client.js"))
        tab.evaluate("""async () => {
          let count = 0, time = 0, fail = false;
          performance.now = () => time;
          window.currentUser = {user_id: 1, role: 'USER'};
          window.fetch = async () => {
            const id = ++count;
            if (fail) throw new Error('offline');
            return new Response(JSON.stringify({success: true, data: [{id}]}));
          };
          const url = '/api/character-catalogs/skills';
          const get = () => TrpgApi.get(url);
          const check = ok => { if (!ok) throw new Error('request count ' + count); };
          const [a,b] = await Promise.all([get(),get()]);
          a.data[0].id = 99;
          check(b.data[0].id === 1 && (await get()).data[0].id === 1 && count === 1);
          check(performance.getEntriesByName('veil:catalog:shared').length === 1);
          check(performance.getEntriesByName('veil:catalog:cached').length === 1);
          time += 5001;
          await get();
          check(count === 2);
          window.currentUser.role = 'ADMIN';
          await get();
          window.currentUser.user_id = 2;
          await get();
          check(count === 4);
          await TrpgApi.get(url, {signal:new AbortController().signal});
          await TrpgApi.post('/api/example', {});
          await get();
          check(count === 7);
          window.dispatchEvent(new Event('trpg:user-changed'));
          fail = true;
          const failed = await Promise.allSettled([get(),get()]);
          check(failed.every(x => x.status === 'rejected') && count === 8);
          fail = false;
          await get();
          check(count === 9);
          for (const path of ['/api/characters', '/api/users']) {
            const read = () => TrpgApi.get(path);
            const start = count;
            await Promise.all([read(),read()]);
            await read();
            check(count === start + 2);
          }
          await Promise.all([TrpgApi.get('/api/rooms'),TrpgApi.get('/api/rooms')]);
          check(count === 15);
          check(performance.getEntriesByName('veil:rooms').length === 1);
        }""")
    finally:
        tab.close()


@pytest.mark.parametrize("url", ["/?invite=test", "/?join=TEST", "/?join=TEST#signup=demo"])
def test_invite_never_prefetches_previous_room(page, url):
    result = page.evaluate("""async url => {
        TrpgCookies.get = () => 'live';
        history.replaceState({}, '', url);
        const next = prepareRoomRestore();
        await Promise.resolve();
        return [typeof next, requests.detail.length, !!window.currentRoom];
    }""", url)
    assert result == ["function", 0, False]


@pytest.mark.parametrize("mode", ["login", "changed", "pending", "anonymous"])
def test_authenticated_restore_uses_one_read_or_discards_it(page, mode):
    result = page.evaluate("""async mode => {
        TrpgCookies.get = () => 'live';
        if (mode === 'pending') {
            sessionStorage.setItem('trpg_resume_room:1', 'late');
            sessionStorage.setItem('trpg_ai_thinking:1:late', JSON.stringify({roomId:'late', startedAt:Date.now()}));
        }
        if (mode === 'anonymous') window.currentUser = null;
        if (mode === 'login') await window.autoLoadLastRoom();
        else {
            const resume = prepareRoomRestore();
            if (mode === 'changed') window.currentUser = {...window.currentUser,user_id:2};
            if (mode === 'pending') requests.finishDetail();
            if (resume) await resume();
        }
        return [requests.detail.length, window.currentRoom?.id || null];
    }""", mode)
    assert result == {"login": [1, "live"], "changed": [1, None],
                      "pending": [0, "late"], "anonymous": [0, None]}[mode]


@pytest.mark.parametrize("variant", ["same", "failed", "switch", "slow", "changed", "unavailable"])
def test_restore_uses_startup_cards_once(browser, variant):
    """Start from a signed-in reload. Return the room after the card request, or vice versa."""
    tab = browser.new_page(service_workers="block")
    errors = []
    tab.on("pageerror", lambda e: errors.append(e.stack))
    tab.set_default_timeout(5000)
    tab.route("**/*", serve)
    tab.context.add_cookies([{"name": "trpg_last_room_1", "value": "late", "url": ORIGIN}])
    tab.add_init_script(MOCK + f"\nconst variant = '{variant}';" + """
      const baseFetch = window.fetch;
      requests.cards = requests.users = 0;
      window.fetch = (url, options) => {
        if (url === '/api/characters') {
          const n = ++requests.cards;
          if (n === 1 && variant === 'failed') return Promise.reject(new Error('offline'));
          const reply = () => requests.json([{id: 'c' + n, name: 'Card' + n, skills: [], attributes: {}, rulesetId: 'coc7'}]);
          if (n === 1 && variant === 'slow')
            return new Promise(resolve => { requests.finishCards = () => resolve(reply()); });
          return Promise.resolve(reply());
        }
        if (url === '/api/users' && ++requests.users === 1 && variant === 'unavailable')
          return Promise.reject(new Error('directory unavailable'));
        if (variant === 'switch' && url.startsWith('/api/rooms/late?'))
          return new Promise(resolve => {
            requests.finishDetail = () => resolve(requests.json({...requests.room('late'), ruleset_id:'other'}));
          });
        return baseFetch(url, options);
      };
    """)
    try:
        tab.goto(ORIGIN)
        tab.wait_for_function("requests.finishDetail && requests.cards > 0")
        if variant == "switch":
            tab.evaluate("""() => {
                const old = TrpgCharacterSheetRegistry.forRuleset('coc7');
                TrpgCharacterSheetRegistry.register('other', {...old, id: 'other', initCharacterSheet() { requests.switched = true; }});
            }""")
        if variant == "changed":
            tab.evaluate("""() => {
                window.currentUser = {...window.currentUser, user_id:2};
                window.dispatchEvent(new CustomEvent('trpg:user-changed', {detail: window.currentUser}));
            }""")
        tab.evaluate("requests.finishDetail()")
        if variant == "changed":
            tab.wait_for_function("document.querySelector('#characterList').innerText.includes('Card2')")
            assert tab.evaluate("!window.currentRoom && !document.querySelector('#characterList').innerText.includes('Card1')")
            return
        tab.wait_for_function("window.currentRoom?.id === 'late'")
        if variant == "slow":
            tab.evaluate("requests.finishCards()")
        if variant == "switch":
            assert tab.evaluate("requests.switched")
        count = 2 if variant in ("failed", "switch", "unavailable") else 1
        tab.wait_for_function("document.querySelector('#characterList .character-card')")
        assert tab.evaluate("n => document.querySelector('#characterList').innerText.includes('Card' + n)", count)
        assert tab.evaluate("requests.cards") == count
        if variant != "switch":
            assert tab.evaluate("requests.users") == count
        # Manual room entry and explicit refresh still fetch the current revision.
        tab.evaluate("openRoomDetail('live')")
        tab.wait_for_function("n => requests.cards === n", arg=count + 1)
        tab.evaluate("TrpgCharacterListBridge.refresh()")
        assert tab.evaluate("requests.cards") == count + 2
    finally:
        tab.close()
        assert not errors, '\n'.join(errors)


@pytest.mark.parametrize("width,height,answer", [(1440, 900, "decline"), (390, 844, "accept"), (375, 582, "decline"), (844, 390, "accept")])
def test_cookie_consent_while_login_is_open(browser, width, height, answer):
    tab = browser.new_page(viewport={"width": width, "height": height}, service_workers="block")
    tab.set_default_timeout(2700)
    tab.route("**/*", serve)
    tab.add_init_script(MOCK + """
      const signedOutFetch = window.fetch;
      window.fetch = (url, options) => url === '/api/auth/status'
        ? Promise.resolve(new Response('{"success":false}', {status:401}))
        : signedOutFetch(url, options);
    """)
    try:
        tab.goto(ORIGIN)
        tab.locator("#auth-modal").wait_for(state="visible")
        tab.locator("#close-auth-modal").click(trial=True)
        tab.locator("#loginButton").click(trial=True)
        tab.locator("#show-register-view").click()
        tab.locator("#registerButton").click(trial=True)
        tab.locator("#show-login-view").click()
        tab.locator("#close-auth-modal").click(trial=True)
        tab.locator(f"#{answer}CookieConsent").click()
        assert tab.locator("#auth-modal").is_visible()
        assert not tab.locator("#cookieConsentBanner").count()
        assert tab.evaluate("TrpgCookies.get('trpg_cookie_consent')") == ("accepted" if answer == "accept" else "declined")
        assert tab.evaluate("TrpgCookies.hasConsent()") == (answer == "accept")
        assert tab.evaluate("!requests.live.length && !requests.scenarios.length")
    finally:
        tab.close()


def test_tome_tone_respects_personal_values_and_site_locks(page):
    assert page.evaluate("""() => {
      const registry = ThemeRegistry;
      const id = 'pattern_tome';
      const night = () => document.body.classList.contains('theme-tome-night');
      const select = values => {
        registry.savePersonal(id, {[id]: values});
        registry.activate(id);
        return night();
      };
      registry.setSiteConfig([id], {});
      const defaults = select({});
      const day = select({tomeTone: 'day', accentPrimary: '#127654'});
      const color = getComputedStyle(document.body).getPropertyValue('--theme-accent-primary').trim();
      registry.setSiteConfig([id], {[id]: {tomeTone:'day', __locked:['tomeTone']}});
      const locked = select({tomeTone:'night'});
      registry.setSiteConfig([id], {});
      registry.activate(id);
      const restored = night();
      registry.activate('light');
      return [defaults, day, color, locked, restored, night()];
    }""") == [True, False, "#127654", False, True, False]


def test_scenario_cover_keeps_upload_or_fits_escaped_title(page):
    result = page.evaluate("""() => {
      const upload = '/assets/scenario_covers/a.webp';
      const uri = safeScenarioCover('雾港 <A> & "夜"');
      const doc = new DOMParser().parseFromString(decodeURIComponent(uri.split(',')[1]), 'image/svg+xml');
      return [safeScenarioCover('标题', upload), doc.querySelector('text').textContent,
              Number(doc.querySelector('text').getAttribute('font-size'))];
    }""")
    assert result[:2] == ["/assets/scenario_covers/a.webp", '雾港 <A> & "夜"']
    assert 0 < result[2] <= 26
