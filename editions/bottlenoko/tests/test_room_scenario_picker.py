"""建房列表不传整本剧情，也不能破坏后续剧本库读取。"""
from test_scenario_summary_loading import app, login, write


def test_room_picker_fields_and_full_list(app):
    summary = dict(id=13, title="渔港", public_id="C00013", author="A", creator_username="guest",
                   playerCount=4, ruleset_id="coc7", notes="海边调查")
    body = "x" * 100000
    full = dict(summary, modules=[dict(id="port", module_type="scene", title="海岸", content=body)],
                preset_characters=[{"secret": "hidden"}])
    legacy = dict(id=14, title="旧本", playerCount=2)
    write(app, "a/scenario.json", **full)
    write(app, "15.json", id=15, archived=True)
    write(app, "14.json", **legacy)
    client = app.test_client()
    url = "/api/scenarios?view=room-picker"
    assert client.get(url).status_code == 401
    login(client, role="ADMIN")
    compact = client.get(url)
    complete = client.get("/api/scenarios")
    summaries = {row["id"]: row for row in compact.get_json()["data"]}
    records = {row["id"]: row for row in complete.get_json()["data"]}
    assert set(summaries) == set(records) == {13, 14}
    for item in (summary, legacy):
        brief = summaries[item["id"]]
        assert all(brief[k] == v for k, v in item.items())
        assert all(records[item["id"]][k] == v for k, v in brief.items())
        assert not {"modules", "preset_characters", "scenes"}.intersection(brief)
    assert records[13]["modules"][0]["content"] == body
    assert len(compact.data) < len(complete.data) / 100
