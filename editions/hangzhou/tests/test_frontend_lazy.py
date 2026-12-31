"""Use the built HTML + fake account/API. No remote services or persistent rooms."""
from tests.test_room_list_ui import page, browser, serve  # noqa: F401


def test_editor_on_demand_and_retry(page):
    attempts = []
    def editor(route):
        attempts.append(route.request.url)
        if len(attempts) == 1:
            return route.abort()
        return serve(route)

    page.route("**/js/boot/editor.*.js", editor)
    assert page.evaluate("!window.ScenarioNarrative && !window.ScenarioTriggers && typeof ScenarioMapEditor === 'undefined'")
    result = page.evaluate("""async () => {
        const results = await Promise.allSettled([loadNarrativeEditor(),loadNarrativeEditor()]);
        return results.map(row=>row.status);
    }""")
    assert result == ["rejected", "rejected"] and len(attempts) == 1
    page.evaluate("""() => {
        const old=window.fetch;
        window.fetch=(url,opt)=>url==='/api/scenarios/draft'?Promise.resolve(requests.json(null)):old(url,opt);
        document.querySelector('#createScenario').click();
    }""")
    page.wait_for_selector("#scenarioModal.show")
    assert page.evaluate("!!window.ScenarioTriggers && !!window.ScenarioNarrative && typeof ScenarioMapEditor === 'function'")
    page.evaluate("loadNarrativeEditor()")
    assert len(attempts) == 2
    assert page.evaluate("scenarioController.view.mapEditor.collect() != null")


def test_invite_text_and_qr_failure_recovery(page):
    attempts = []
    def qr(route):
        attempts.append(route.request.url)
        if len(attempts) == 1:
            return route.abort()
        return serve(route)

    page.route("**/js/boot/invite.*.js", qr)
    assert page.evaluate("typeof window.TrpgQr==='undefined'")
    page.evaluate("renderRoomInviteModal('http://localhost/?invite=one',false)")
    page.wait_for_function("document.querySelector('#roomQrCodeContainer').textContent.includes('可复制')")
    assert page.locator("#roomInviteLinkInput").input_value().endswith("=one")
    page.evaluate("""() => {
        renderRoomInviteModal('http://localhost/?invite=two',true);
        renderRoomInviteModal('http://localhost/?invite=three',true);
    }""")
    page.wait_for_selector("#roomQrCodeContainer svg",state="attached")
    assert page.locator("#roomInviteLinkInput").input_value().endswith("=three")
    assert len(attempts) == 2


def test_role_changes_and_manual_room(page):
    page.evaluate("""async () => {
        const old = window.fetch;
        requests.reads=0;
        window.fetch=(url,opt)=>{
            if(url!=='/api/config/roles') return old(url,opt);
            requests.reads++;
            return new Promise(resolve=>requests.roles=()=>resolve(requests.json({
                roles:[{id:"npc",name:"guide",wake_words:["@guide"]}]})));
        };
        await openRoomDetail('live');
    }""")
    assert page.evaluate("requests.reads") == 0
    page.evaluate("""() => {
        window.currentRoom.ai_kp_enabled=true;
        for(let i=0;i<3;i++)window.dispatchEvent(new CustomEvent('trpg:room-meta',{detail:{room:window.currentRoom}}));
    }""")
    assert page.evaluate("requests.reads") == 1
    page.evaluate("requests.roles()")
    page.wait_for_function("findRoleForMessage('@guide hi')?.id==='npc'")
    page.evaluate("""() => {
        window.loadAIRoles();
        window.currentUser=null;
        window.dispatchEvent(new CustomEvent("trpg:user-changed"));
        requests.roles();
    }""")
    page.wait_for_timeout(100)
    assert page.evaluate("!findRoleForMessage('@guide hi')")


def test_character_picker_loads_weapons_only_when_requested(page):
    page.evaluate("""() => {
        requests.weaponReads=0;
        const old=window.fetch;
        window.fetch=(url,opt)=>{
            if(url!=='/api/character-catalogs/weapons')return old(url,opt);
            requests.weaponReads++;
            return Promise.resolve(requests.json([{id:"test",name:"训练剑",category:"test",skill:{}}]));
        };
        window.TrpgCharacterSheetHost.createCharacterForRuleset('coc7');
    }""")
    page.wait_for_selector("#characterModal.show")
    assert page.evaluate("requests.weaponReads") == 0
    page.locator("[data-weapon-picker-trigger]").first.evaluate("el=>el.click()")
    page.wait_for_selector("#characterWeaponPickerModal.show")
    assert page.evaluate("requests.weaponReads") == 1
    assert "训练剑" in page.locator("#characterWeaponPickerModal").text_content()



def test_redrawing_cards_does_not_reload_and_writes_still_refresh(page):
    page.evaluate("""() => {
        requests.cardReads=0;
        const old=window.fetch;
        window.fetch=(url,opt)=>{
            if (url==='/api/characters') requests.cardReads++;
            return old(url,opt);
        };
        for(let i=0;i<3;i++) window.TrpgCharacterListBridge.render(false);
    }""")
    page.wait_for_timeout(320)
    assert page.evaluate("requests.cardReads") == 0
    page.evaluate("""()=>{
        for(let i=0;i<3;i++) window.TrpgCharacterListBridge.render();
    }""")
    page.wait_for_function("requests.cardReads===1")
    page.wait_for_timeout(200)
    assert page.evaluate("requests.cardReads") == 1
