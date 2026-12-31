"""Exercise the shipped UI logic in memory, with no server, build artifacts or network."""
import shutil
import subprocess
from importlib.util import find_spec
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run_ui(check):
    node = shutil.which("node")
    if not node:
        playwright = find_spec("playwright")
        if playwright and playwright.origin:
            driver = Path(playwright.origin).parent / "driver"
            node = shutil.which("node", path=str(driver))
    if not node:
        pytest.skip("Node.js is required for UI tests")
    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const fromSource = fs.existsSync("frontend/src/app/models/ScenarioModel.ts") && fs.existsSync("node_modules/typescript");
const ts = fromSource ? require("typescript") : null;
const assert = require("node:assert/strict");
global.window = global;
window.currentUser = {user_id: 1, role: "USER", access: "HOST"};
const cache = new Map();
global.localStorage = {getItem: key => cache.get(key), setItem: (k, v) => cache.set(k, v)};
for (const file of ["models/ScenarioModel", "controllers/ScenarioController", "views/ScenarioView", "auth/profile-favorites"]) {
    const code = fromSource
        ? ts.transpileModule(fs.readFileSync("frontend/src/app/" + file + ".ts", "utf8"), {
            compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None}
        }).outputText
        : fs.readFileSync("dist/public/js/" + file + ".js", "utf8");
    vm.runInThisContext(code, {filename: file + ".js"});
}
// Test the editor-ready branch without a DOM. The browser suite exercises failed loads and retries.
if (!fromSource) {
    vm.runInThisContext(fs.readFileSync("dist/public/js/lazy-features.js", "utf8"));
    Object.assign(global,{ScenarioMapEditor:class {},ScenarioNarrative:{},ScenarioTriggers:{}});
}
const summary = {id: 1, title: "Port", author: "Tester", playerCount: 3, notes: "Search me", owner_id: 1};
const complete = {...summary, modules: [{id:"s1", module_type:"scene", title:"Start", summary:"", content:"Body"}],
                  map_config: {id: 42}, scenes: [{content:"Body"}]};
const url = "/api/scenarios?view=summary";
const model = new ScenarioModel();
const calls = [];
const ok = data => ({response: {ok: true}, data: {success: true, data}});
const failed = {response: {ok: false, status: 403}, data: {success: false, message: "Denied"}};
function deferred() {
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    return {resolve, promise};
}
let respond = () => ok([summary]);
global.TrpgApi = {requestWithResponse: async (path, options) => {
    calls.push([path, options?.method || "GET"]);
    return respond(path, options);
}};
(async () => {
""" + check + """
    console.log("passed");
})().catch(error => {console.error(error); process.exitCode = 1;});
"""
    result = subprocess.run([node, "--unhandled-rejections=strict", "-"], input=script, encoding="utf-8",
                            capture_output=True, cwd=ROOT, timeout=30)
    assert result.returncode == 0 and result.stdout.strip().endswith("passed"), result.stderr or result.stdout


def test_share_summaries_but_separate_accounts_and_discard_old_responses():
    _run_ui(r"""
    let now = 100;
    Date.now = () => now;
    const old = deferred();
    respond = () => old.promise;
    const init = model.init();
    const picker = loadScenarioSummaries();
    assert.equal(calls.length, 1);
    old.resolve(ok([complete, {...summary, id:"legacy"}]));
    assert.deepEqual((await picker).map(item => item.id), [1, "legacy"]);
    assert.deepEqual((await init).map(item => item.id), [1]);
    assert.equal(model.getScenario(1).notes, "Search me");
    assert.ok(!("modules" in model.getScenario(1)));
    assert.ok(!cache.get("trpg_scenarios").includes("Body"));
    await loadScenarioSummaries();
    assert.deepEqual(calls, [[url, "GET"]]);

    now += 60_000;
    const late = deferred();
    respond = () => late.promise;
    const stale = model.loadScenarios();
    assert.equal(calls.length, 2);
    respond = () => ok([{...summary, title:"Fresh"}]);
    localStorage.setItem = () => { throw new Error("QuotaExceeded"); };
    await model.loadScenarios(true);
    late.resolve(ok([summary]));
    await stale;
    assert.equal(model.getScenario(1).title, "Fresh");
    respond = () => failed;
    await model.loadScenarios(true);
    assert.equal(model.getScenario(1).title, "Fresh");
    assert.equal((await new ScenarioModel().init())[0].title, "Port");
    window.currentUser.user_id = 2;
    assert.deepEqual(await model.loadScenarios(), []);
    respond = () => ok([{...summary, id:2}]);
    assert.equal((await loadScenarioSummaries())[0].id, 2);
    window.currentUser.user_id = 3;
    respond = () => ok([{...summary, id:3}]);
    assert.equal((await loadScenarioSummaries())[0].id, 3);
    """)


def test_picker_follows_superseding_refresh_same_account_only():
    _run_ui(r"""
    const late = deferred();
    respond = () => late.promise;
    const old = loadScenarioSummaries();
    respond = () => ok([{...summary, title:"Fresh"}]);
    await model.loadScenarios(true);
    late.resolve(ok([{...summary, title:"Out of date"}]));
    assert.equal((await old)[0].title, "Fresh");
    assert.equal(calls.length, 2);
    const other = deferred();
    respond = () => other.promise;
    const stale = loadScenarioSummaries(true);
    window.currentUser.user_id = 2;
    respond = () => ok([{...summary, title:"Other account"}]);
    await model.loadScenarios(true);
    other.resolve(ok([summary]));
    await assert.rejects(stale);
    """)


def test_initial_write_reconciles_instead_of_caching_an_incomplete_catalog():
    _run_ui(r"""
    const initial = deferred();
    respond = () => initial.promise;
    const firstLoad = model.init();
    const added = {...complete, id:2, title:"Added"};
    respond = (path, options) => options?.method === "POST" ? ok(added) : ok([added, complete]);
    await model.createScenario(added);
    initial.resolve(ok([summary]));
    await firstLoad;
    assert.deepEqual(model.getScenarios().map(s=>s.id), [2, 1]);
    assert.deepEqual(JSON.parse(cache.get("trpg_scenarios")).rows.map(s=>s.id), [2, 1]);
    assert.equal(calls.filter(([path])=>path===url).length, 2);
    respond = () => ok([summary, {...summary, id:null}, null]);
    assert.deepEqual((await model.loadScenarios(true)).map(s=>s.id), [1]);
    assert.equal(scenarioCatalog.complete, false);
    assert.deepEqual(JSON.parse(cache.get("trpg_scenarios")).rows.map(s=>s.id), [2, 1]);
    """)


def test_writes_invalidate_catalog_and_only_store_metadata():
    _run_ui(r"""
    await model.init();
    for (const [method, change] of [
        ["POST", () => model.createScenario(summary)],
        ["PUT", () => model.updateScenario(1, complete)],
        ["DELETE", () => model.deleteScenario(1)],
        ["POST", () => model.publishImport(1, "job")],
    ]) {
        const count = calls.length;
        respond = () => ok(method === "DELETE" ? {} : complete);
        await change();
        assert.equal(calls[count][1], method);
        assert.equal(Boolean(model.getScenario(1)), method !== "DELETE");
        assert.ok(!cache.get("trpg_scenarios").includes("Body"));
        respond = () => ok([summary]);
        await loadScenarioSummaries();
        assert.deepEqual(calls[count + 1], [url, "GET"]);
    }
    """)


def test_only_full_matching_details_open_editor_and_preview_does_not_wait_for_stats():
    _run_ui(r"""
    await model.init();
    const errors = [], editors = [], previews = [];
    const controller = Object.create(ScenarioController.prototype);
    Object.assign(controller, {
        model, openScenarioEditor: scenario => editors.push(scenario),
        view: {showMessage: message => errors.push(message),
               previewScenario: (row, stats) => previews.push({row, stats})},
    });
    for (const response of [failed, ok(summary), ok({...complete, id:2}), ok({...complete, modules:[{}]})]) {
        respond = () => response;
        await controller.openScenarioDetail(1, "edit");
        assert.deepEqual(calls.at(-1), ["/api/scenarios/1?purpose=edit", "GET"]);
    }
    assert.equal(errors.length, 4);
    assert.equal(editors.length, 0);

    const pending = deferred();
    respond = () => pending.promise;
    const lateEdit = controller.openScenarioDetail(1, "edit");
    const stats = deferred();
    respond = path => path.endsWith("/knowledge") ? stats.promise : ok(complete);
    await controller.openScenarioDetail(1, "preview");
    assert.deepEqual(calls.slice(-2).map(c => c[0]), ["/api/scenarios/1", "/api/scenarios/1/knowledge"]);
    assert.equal(previews[0].row.modules[0].content, "Body");
    pending.resolve(ok(complete));
    await lateEdit;
    assert.equal(editors.length, 0);
    stats.resolve(failed);
    assert.equal(await previews[0].stats, null);

    await controller.openScenarioDetail(1, "edit");
    assert.equal(editors[0].map_config.id, 42);
    assert.ok(!("modules" in model.getScenario(1)));
    """)


def test_favorites_survive_failed_load_and_play_delegates_navigation_once():
    _run_ui(r"""
    let prunes = 0, clicks = 0;
    global.ScenarioFavorites = {list: () => [1], prune: () => ++prunes};
    const list = {dataset: {}, replaceChildren(){}, childElementCount: 0, contains: () => true,
                  addEventListener: (kind, handler) => {list.click = handler;}};
    const nodes = {"personal-home": {classList:{contains: () => true}},
                   profileFavoriteList: list, profileFavoriteEmpty: {}};
    global.document = {getElementById: id => nodes[id]};
    for (const response of [failed, ok(null), ok([null])]) {
        respond = () => response;
        await AuthModule.renderProfileFavorites();
    }
    assert.equal(prunes, 0);
    assert.equal(calls.length, 3);
    window.addEventListener = () => {};
    window.switchMainTab = () => assert.fail("duplicate navigation");
    window.openCreateRoomWithScenario = id => { assert.equal(id, 1); ++clicks; };
    AuthModule.bindProfileFavorites();
    list.click({target: {closest: () => ({dataset: {favoritePlay:"1"}})}});
    ScenarioController.prototype.onPlayScenario(1);
    assert.equal(clicks, 2);
    """)


def test_spoiler_confirmation_precedes_both_detail_actions():
    _run_ui(r"""
    let confirm = false;
    const opened = [];
    global.confirmScenarioSpoilerAccess = async id => confirm;
    const view = Object.create(ScenarioView.prototype);
    view.scenarioList = {addEventListener: (event, action) => {view.click = action;}};
    view.setEventHandlers({
        onPreviewScenario: id => opened.push(["preview", id]),
        onEditScenario: id => opened.push(["edit", id]),
    });
    view.bindScenarioActions();
    for (const kind of ["preview", "edit"]) {
        const button = {classList:{contains: key => key === kind + "-scenario"}, getAttribute: () => "1",
                        setAttribute(){}, removeAttribute(){}};
        const event = {target: {closest: () => button}};
        confirm = false;
        const before = opened.length;
        await view.click(event);
        assert.equal(opened.length, before);
        confirm = true;
        await view.click(event);
        assert.deepEqual(opened.at(-1), [kind, 1]);
        assert.equal(button.disabled, false);
    }
    """)


def test_slow_knowledge_response_can_only_patch_its_own_open_preview():
    _run_ui(r"""
    const modals = [];
    global.normalizeScenarioModules = () => [];
    global.renderPreviewModules = () => "";
    global.TrpgTemplates = {render: () => ""};
    global.bootstrap = {Modal: class {show(){}}};
    global.document = {
        body: {appendChild: modal => modals.push(modal)},
        createElement: () => ({
            nodes: {"[data-vector-count]": {}, "[data-vector-backend]": {}},
            isConnected: true, addEventListener(){},
            querySelector(key) {return this.nodes[key];},
        }),
    };
    const first = deferred(), second = deferred();
    ScenarioView.prototype.previewScenario(complete, first.promise);
    modals[0].isConnected = false;
    ScenarioView.prototype.previewScenario({...complete, id:2}, second.promise);
    second.resolve({scenario_id:2, vector_count:19, backend:"local"});
    first.resolve({scenario_id:1, vector_count:18, backend:"old"});
    await Promise.all([first.promise, second.promise]);
    assert.equal(modals[0].nodes["[data-vector-count]"].textContent, undefined);
    assert.equal(modals[1].nodes["[data-vector-count]"].textContent, "19");
    assert.match(modals[1].nodes["[data-vector-backend]"].textContent, /local/);
    """)
