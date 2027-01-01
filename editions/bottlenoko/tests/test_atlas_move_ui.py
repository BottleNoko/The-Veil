"""Browser integration via local Flask client; no external origins."""
from test_atlas_cache import PAGE, PLUGIN, engine
from test_atlas_move import table, game
from test_chat_turn_pipeline import _login


def test_keeper_browser(table, engine, tmp_path):
    posts, errors, dialogs = [], [], []
    def serve(route):
        req = route.request
        path = req.url.split("local.test",1)[-1]
        if path=="/":
            return route.fulfill(content_type="text/html",body=PAGE.replace("user_id:1","user_id:3,csrf_token:'csrf'").replace("room1","r-1"))
        if path in ["/atlas.js","/atlas.css"]:
            return route.fulfill(path=str(PLUGIN/"ui"/path[1:]))
        if path.startswith("/api/plugins/veil-atlas/"):
            _login(table.client,3,"user3","USER")
            headers={k:v for k,v in req.headers.items() if k.startswith(("x-","if-","content-type"))}
            res=table.client.open(path,method=req.method,headers=headers,data=req.post_data)
            if req.method=="POST":posts.append((req.post_data_json,res.status_code))
            return route.fulfill(status=res.status_code,body=res.data,headers={"Content-Type":"application/json","ETag":res.headers.get("ETag","")})
        route.abort()
    pg=engine[0].new_page(viewport={"width":1110,"height":700})
    pg.set_default_timeout(3100)
    pg.on("pageerror",lambda e:errors.append(str(e)))
    pg.route("**/*",serve)
    pg.goto("http://local.test/")
    user=pg.locator(".iva-traveller",has_text="调查员4")
    cell=pg.locator(".iva-graph button",has_text="地下室").first
    try:
        user.wait_for()
        pg.screenshot(path=str(tmp_path/"keeper.png"))
        def confirm(d):
            dialogs.append(d.message)
            if len(dialogs)==1:d.dismiss()
            else:d.accept()
        pg.on("dialog",confirm)
        user.drag_to(cell)
        assert dialogs and not posts
        user.drag_to(cell)
        user.locator("small",has_text="地下室").wait_for()
        assert len(posts)==1 and posts[0][1]==200 and posts[0][0]["users"]==["4"]
        pg.locator(".iva-graph button",has_text="地下室").first.click()
        pg.locator(".iva-traveller",has_text="调查员1").click()
        pg.locator(".iva-traveller",has_text="调查员2").click()
        pg.locator(".iva-move .iva-action").click()
        pg.locator(".iva-traveller",has_text="调查员2").locator("small",has_text="地下室").wait_for()
        assert len(posts)==2 and set(posts[1][0]["users"])=={"1","2"}
        pg.set_viewport_size({"width":360,"height":740})
        pg.locator(".iva-graph button",has_text="门厅").first.click()
        pg.locator(".iva-move .iva-link").click()
        pg.screenshot(path=str(tmp_path/"mobile.png"))
        pg.locator(".iva-move .iva-action").click()
        pg.wait_for_function("window.notice?.includes('全队')")
        assert posts[-1][0]["team"] and len(posts)==3 and table.api(2)["location"]=="room_hall"
        assert not errors,errors
    finally:
        print("ui",tmp_path,"posts",len(posts),"errors",errors)
        pg.close()
