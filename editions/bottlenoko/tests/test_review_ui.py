"""Browser review workflow in the assembled application. All data synthetic."""
import pytest
from tests.test_room_list_ui import browser,page  # noqa: F401

PANEL=".veil-import-audit"
PUBLISH='[data-review-action="publish"]'


def open_scripts(p,width=1280,height=820):
    p.set_viewport_size(dict(width=width,height=height))
    p.evaluate("""() => {
      requests.live[0].finish("live");
      requests.old[0].finish("archived");
      window.switchMainTab('scenario');
    }""")
    p.wait_for_function("typeof window.ScenarioView === 'function'")


@pytest.mark.parametrize("archive", [False, True])
def test_image_recognition_is_per_import(page, archive):
    open_scripts(page)
    for allow in (False, True, False):
        page.evaluate("""archive => {
            const view = window.ScenarioView.prototype;
            window.pick = archive
                ? view.showArchiveSupplementPicker([{path:"map.png",role:"image",size:2}])
                : view.showSupplementPicker({name:"script.pdf"});
        }""", archive)
        modal = page.locator(".scenario-import-step")
        if not archive:
            modal.locator("[data-supplement-input]").set_input_files(
                dict(name="map.png", mimeType="image/png", buffer=b"xx"))
        option = modal.locator("[data-archive-vision-on], [data-supplement-vision-on]")
        assert not option.is_checked()
        assert "默认不把补充图片发给视觉模型" in modal.inner_text()
        if allow:
            option.check()
        modal.locator('[data-archive-file-action="confirm"], [data-supplement-action="start"]').click()
        assert page.evaluate("pick.then(result => result.vision)") is allow
        modal.wait_for(state="detached")


def start_review(p,width=1280,height=820):
    open_scripts(p,width,height)
    p.evaluate("""() => {
      const fetch=window.fetch;
      const notes = [{title:"门厅",start:1,end:1},{title:"纸条 <img src=x onerror=alert(1)>",start:2,end:2,category:"人物关系"},
                     {title:"结局一",start:3,end:3,category:"结局"}];
      const data = {text:"门厅\\n纸条\\n结局一",issues:notes.slice(0,2),sections:notes.slice(2),
         connections:{revision:"test",nodes:notes.map((n,i)=>({...n,id:"n"+i,module:"m"+i,ending:i===2})),links:[]},
         references:[{title:"提到",start:1,src:"m0",dst:"m1"}]};
      window.received=[];
      window.fetch=(url,init)=>{
        if(url==="/api/scripts/import/test/audit"){
           received.push(init.cache);
           return Promise.resolve(requests.json(data));
        }
        return fetch(url,init);
      };
      const job={id:"test",status:"done",source_filename:"灯塔.pdf",source_summary:{images:0,issues:2,pages:0}};
      window.edit=window.ScenarioView.prototype.showImportReview.call({}, {title:"灯塔",playerCount:3,modules:[]},job);
    }""")
    p.wait_for_selector(PANEL)
    assert not p.evaluate("received.length")
    p.click(PANEL+">summary")
    p.wait_for_selector(PANEL+" textarea")
    assert p.evaluate("received")==["no-store"]


@pytest.mark.parametrize("w,h",[(1280,820),(390,844),(320,580),(844,390)])
def test_search_note_and_restore_routes(page,w,h):
    start_review(page,w,h)
    page.click("button[aria-label=下一项]")
    assert page.evaluate("""() => {
      let t=document.querySelector('.veil-compare textarea');
      return t.value.substring(t.selectionStart,t.selectionEnd);
    }""")=="纸条"
    assert not page.locator('.veil-current img').count()
    page.fill(PANEL+" input","结局")
    page.wait_for_function("document.querySelector('.veil-current').textContent.includes('结局一')")
    page.click(".veil-route-review summary")
    page.click(".veil-route-fields button")
    assert "新增 1 条" in page.inner_text(".veil-route-note")
    page.click(".veil-route-fields button")
    assert "已有" in page.inner_text(".veil-route-review [role=status]")
    page.click(".veil-route-list button")
    assert not page.inner_text(".veil-route-note")
    page.select_option('.veil-route-fields [aria-label=终点]',"n2")
    assert page.locator('.veil-route-fields option[value=adjacent]').is_disabled()
    page.click(".veil-route-fields button")
    bad=page.evaluate("""() => [...document.querySelectorAll('.scenario-import-review .modal-content,.scenario-import-review .modal-body,.veil-import-audit,.veil-route-fields,.veil-audit-nav,.veil-compare,.veil-audit-actions')]
      .filter(x=>x.scrollWidth>x.clientWidth+2).map(x=>[x.className,x.scrollWidth,x.clientWidth])""")
    assert not bad,bad
    page.click(PUBLISH)
    edited=page.evaluate("edit")
    page.wait_for_selector("#cookieConsentBanner")
    assert edited["routeEdits"]==dict(revision="test",remove=[],add=[["n0","n2","leads_to"]])
    assert edited["title"]=="灯塔"


def test_revision_does_not_publish_or_call_a_model(page):
    start_review(page)
    page.fill(PANEL+" textarea","新的校订内容")
    assert page.is_disabled(PUBLISH)
    page.once("dialog",lambda d:d.accept())
    page.get_by_role("button",name="用校订稿重新导入").click()
    assert page.evaluate("edit.then(async d=>[d.revisedFile.name,await d.revisedFile.text()])")==["灯塔-校订.txt","新的校订内容"]
    assert page.evaluate("received.length")==1


def test_privacy_setting_present_in_real_assembly(page):
    p=page
    assert p.locator("#roomCacheSwitch").get_attribute("aria-pressed")=="false"
    assert p.evaluate("typeof window.VeilRoomCache?.get")== "function"
    assert not p.is_disabled("#roomCacheSwitch")
    p.evaluate("() => document.getElementById('roomCacheSwitch').click()")
    p.wait_for_function("document.getElementById('roomCacheSwitch').getAttribute('aria-pressed')==='true'")
    p.evaluate("() => document.getElementById('roomCacheSwitch').click()")
    p.wait_for_function("document.getElementById('roomCacheSwitch').getAttribute('aria-pressed')==='false'")


@pytest.mark.parametrize("account", [1, 2, None])
def test_language_before_auth_keeps_only_the_same_account_opt_in(page, account):
    page.evaluate("document.getElementById('roomCacheSwitch').click()")
    page.wait_for_function("document.querySelector('#roomCacheSwitch').getAttribute('aria-pressed')==='true'")
    page.add_init_script("window.deferLogin=true")
    page.reload()
    page.wait_for_function("typeof requests.identify === 'function' && !!window.VeilRoomCache")
    page.evaluate("""() => {
        window.sawUser = [];
        window.addEventListener('trpg:user-changed', () => sawUser.push(window.currentUser?.user_id ?? null));
        window.dispatchEvent(new CustomEvent('trpg:locale-changed', { detail: 'zh_cn' }));
    }""")
    assert not page.evaluate("sawUser")
    assert page.evaluate("!!localStorage.getItem('veil-room-return-v1')")
    page.evaluate("id => requests.identify(id && {user_id:id, username:'test', role:'OWNER'})", account)
    page.wait_for_function("() => sawUser.length > 0")
    page.wait_for_function("""on => document.querySelector('#roomCacheSwitch').getAttribute('aria-pressed')
                            === String(on) && !!localStorage.getItem('veil-room-return-v1') === on""",
                           arg=account == 1)
    assert page.evaluate("sawUser[0]") == account
