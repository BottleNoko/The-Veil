import json
import time
from trpg_server import invitations
from trpg_server.app_factory import create_app
from trpg_server.users.manager import UserManager

def hosted(tmp_path):
    manager = UserManager(tmp_path/"accounts.db", tmp_path/"legacy.json", tmp_path/"ip")
    app = create_app({"TESTING": True, "USER_MANAGER": manager, **{
        kind.upper()+"_DIR": tmp_path/kind for kind in
        ["config","rooms","scenarios","characters","room_archives","history","logs"]}})
    invitations.install(app)
    ok, msg, owner = manager.register("organizer", "Trip1234!", "owner@example.org", True)
    assert ok, msg
    manager.update_user_role(owner["id"], "OWNER")
    return app

def login(client, name, password="Trip1234!"):
    r=client.post("/api/auth/login",json=dict(identifier=name,password=password))
    assert r.status_code==200,r.json
    client.environ_base["HTTP_X_CSRF_TOKEN"]=r.json["data"]["csrf_token"]
    return r.json["data"]["user_id"]

def signup(c, name, token=None):
    if token:
        c.get("/", query_string={"invite":token})
    return c.post("/api/auth/register",json=dict(username=name,nickname="小鱼",password="Trip1234!",
        confirm_password="Trip1234!",terms_accepted=True))

def test_hosted(tmp_path):
    app=hosted(tmp_path)
    admin=app.test_client()
    login(admin,"organizer")
    r=admin.post("/api/rooms",json=dict(name="雨夜",room_mode="manual"))
    assert r.status_code==201,r.json
    room=r.json["data"]["id"]
    url=f"/api/rooms/{room}/invite-token"
    old=admin.get(url).json["data"]["invite_token"]
    token=admin.post(url,json=dict(days=1,limit=1)).json["data"]["invite_token"]
    a,b=app.test_client(),app.test_client()
    assert signup(a,"testone").status_code==403
    assert signup(a,"testone",old).status_code==403
    r=signup(a,"testone",token)
    assert r.status_code==201,r.json
    assert signup(b,"testtwo",token).status_code==403
    uid=login(a,"testone")
    assert a.get("/api/auth/status").json["data"]["nickname"]=="小鱼"
    assert a.get(f"/api/rooms/{room}").status_code==200
    assert a.post("/api/rooms/join",json={"invite_token":token}).status_code==200
    assert admin.get(url).json["data"]["policy"]["used"]==1
    assert a.get(url).status_code==403
    assert a.post("/api/rooms",json={}).status_code==403
    assert a.post("/api/chat",json={"room_id":"not-joined"}).status_code==403
    login(b,"testone")
    socket=app.extensions["socketio"]
    sa=socket.test_client(app,flask_test_client=a)
    sb=socket.test_client(app,flask_test_client=b)
    assert sa.is_connected() and sb.is_connected()
    assert all(event["name"]!="session_expired" for event in sa.get_received())
    sa.disconnect()
    sb.disconnect()
    assert b.post("/api/auth/logout",json={}).status_code==200
    assert a.get("/api/auth/status").status_code==200
    base=f"/api/users/{uid}/"
    assert a.put(base+"access",json={"access":"HOST"}).status_code==403
    assert admin.put(base+"access",json={"access":"HOST"}).status_code==200
    assert a.post("/api/rooms",json=dict(name="新房间",room_mode="manual")).status_code==201
    assert a.get(url).status_code==403
    assert admin.put(base+"access",json={"access":"SPECTATOR"}).status_code==200
    assert a.post("/api/chat",json={"room_id":room}).status_code==403
    assert a.post("/api/rooms/join",json={"invite_token":token,"character_card":{"id":1}}).status_code==403
    assert a.get(f"/api/rooms/{room}").status_code==200
    assert admin.get("/api/users").status_code==200
    login(b,"testone")
    r=admin.post(base+"reset-password",json={})
    assert r.status_code==200,r.json
    assert all(c.get("/api/auth/status").status_code==401 for c in (a,b))
    temporary = r.json["data"]["temporary_password"]
    login(a,"testone",temporary)
    assert a.get("/api/rooms").status_code==403
    assert a.post("/api/auth/password/change",json={"current_password":temporary,"new_password":"Safe12345!"}).status_code==200
    assert a.get("/api/rooms").status_code==200
    assert admin.put(base+"status",json={"status":"inactive"}).status_code==200
    assert a.get("/api/auth/status").status_code==401
    token=admin.post(url,json=dict(days=1,limit=2)).json["data"]["invite_token"]
    assert signup(b,"testtwo",token).status_code==201
    file=tmp_path/"rooms"/room/"info.json"
    info=json.loads(file.read_text())
    info["invitation"]["expires"]=int(time.time())-1
    file.write_text(json.dumps(info))
    assert signup(app.test_client(),"testthree",token).status_code==403
