import importlib.util
import json
from pathlib import Path
from flask import Flask
from test_chat_turn_pipeline import _write_room, _login


def test_own_sheet(tmp_path):
    _write_room(tmp_path)
    directory = tmp_path/"rooms/r-1"
    info = json.loads((directory/"info.json").read_text())
    member = info["members"][0]
    member["character_card"] = dict(id="hero",name="林",equipment=[dict(name="手套")])
    member["character_state"] = dict(current_hp=0,dying=True,secret="secret",
                                     injury_records=[dict(value=5, reason="左臂", hidden="secret")])
    (directory/"info.json").write_text(json.dumps(info))
    (directory/"state.json").write_text(json.dumps(dict(
        combat=dict(active=True,combatants={"other":dict(is_player=True,user_id=2,poisoned=True)}),
        poison_queue=[dict(target="林",damage="secret")])))
    app = Flask(__name__)
    app.config.update(TESTING=True,SECRET_KEY="test",ROOMS_DIR=tmp_path/"rooms",
                      CHARACTERS_DIR=tmp_path/"cards",HISTORY_DIR=tmp_path/"history",CONFIG_DIR=tmp_path/"config")
    path = Path(__file__).resolve().parents[1]/"data/plugins/investigator-book/entry.py"
    spec = importlib.util.spec_from_file_location("book_test",path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    app.register_blueprint(mod.bp)
    client=app.test_client()
    _login(client)
    (tmp_path/"cards").mkdir()
    stored=tmp_path/"cards/hero.json"
    stored.write_text(json.dumps(dict(id="hero",age=29,playerId=1,currentHp=10)))
    (tmp_path/"history").mkdir()
    wear={"1":dict(card="hero",items={"手套":True}),"2":dict(card="other",items={"面具":True})}
    (tmp_path/"history/room-r-1-kp.json").write_text(json.dumps([dict(role="assistant",wear_state=wear)]))
    def get(card="hero",user="1"):
        return client.get("/api/plugins/investigator-book/book/r-1?card="+card,headers={"X-Book-User":user})
    assert get(user="2").status_code==403
    assert get("other").json["personal"] is None
    result=get()
    assert "secret" not in result.text
    data=result.json["personal"]
    assert data["profile"]=={"age":29}
    assert data["worn"]==["手套"]
    assert data["state"]==dict(current_hp=0,dying=True)
    assert data["injuries"]==[dict(value=5,reason="左臂")]
    stored.write_text(json.dumps(dict(id="hero",age=30,playerId=2)))
    (directory/"state.json").write_text(json.dumps(dict(combat=dict(active=True,combatants={
        "p":dict(is_player=True,user_id=1,poisoned=True,poison={"potency":90})}))))
    data=get().json["personal"]
    assert not data["profile"] and data["state"]["poisoned"] and "poison" not in data["state"]
    # A combat row from a previous character must not overwrite this card.
    actor = dict(is_player=True, user_id=1, name="林", character_card_id="old", poisoned=True, hp=4)
    def battle():
        (directory/"state.json").write_text(json.dumps(dict(combat=dict(active=True,combatants={"p":actor}))))
        return get().json["personal"]["state"]
    assert battle() == dict(current_hp=0, dying=True)
    actor.update(character_card_id="hero",name="以前的人物")
    assert battle() == dict(current_hp=0, dying=True)
    actor.update(name="林",dying=False)
    assert battle() == dict(current_hp=4,dying=False, poisoned=True)
