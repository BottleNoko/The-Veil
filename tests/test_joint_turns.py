"""Local HTTP regression tests for room-scoped public action collection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_chat_turn_pipeline import _app, _login, _write_room
from trpg_server import room_rules
from trpg_server.room_ops import joint_turns
from trpg_server.security import USER_ROOM_MEMBERSHIP_KEY


class JointActions(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)
        _write_room(path)
        directory = path / "rooms" / "r-1"
        info = room_rules.load_room_info(directory)
        info["members"][0]["character_card"] = {"name": "韩"}
        for uid, name in [(2, "李"), (3, "陈"), (4, "")]:
            info["members"].append(dict(user_id=uid, username=f"user{uid}", is_active=True,
                                        character_card=dict(name=name)))
        for member in info["members"]:
            member["avatar"] = ""
        room_rules.save_room_info(directory, info)
        self.app = _app(path)
        self.app.config["ACTIVE_SOCKET_SESSIONS"] = {str(i): True for i in range(1, 5)}
        self.app.config[USER_ROOM_MEMBERSHIP_KEY] = {k: {"r-1"} for k in ("1", "2", "4")}
        self.clients = {}
        for uid in range(1, 5):
            client = self.app.test_client()
            _login(client, uid, f"user{uid}", "USER")
            client.environ_base["HTTP_X_CSRF_TOKEN"] = "csrf"
            self.clients[uid] = client

    def send(self, uid, text, **meta):
        res = self.clients[uid].post("/api/rooms/r-1/messages", json=dict(
            type="player", content=text, collect_actions=True, sender_name="spoof",
            metadata={"chat_target": "kp", **meta}))
        self.assertEqual(res.status_code, 201, res.json)
        return res.json["data"]

    def check(self, uid, msg, advance=False, status=200):
        url = f"/api/rooms/r-1/joint-turns/{msg['joint_window']['id']}/{msg['id']}"
        res = self.clients[uid].post(url, json=dict(advance=advance))
        self.assertEqual(res.status_code, status, res.json)
        return res.json.get("data")

    def test_group_and_authorization(self):
        self.app.config[USER_ROOM_MEMBERSHIP_KEY]["3"] = {"r-1"}
        one = self.send(1, "我准备去仓库调查")
        self.check(2, one, True, 404)
        two = self.send(2, "我跟韩一起去")
        self.assertGreater(self.check(1, one)["ms"], 0)
        three = self.send(3, "我也去，顺便带上手电筒")
        result = self.check(2, two)["actions"]
        self.assertEqual([a["sender"] for a in result], ["tester", "user2", "user3"])
        self.assertEqual(self.check(1, one)["actions"], [])
        self.assertEqual(self.check(3, three)["actions"], [])

    def test_split_and_advance(self):
        one = self.send(1, "我去仓库")
        two = self.send(2, "我去教堂")
        self.assertEqual(len(self.check(1, one)["actions"]), 1)
        self.assertEqual(len(self.check(2, two)["actions"]), 1)
        msg = self.send(1, "我去仓库")
        self.assertEqual(len(self.check(1, msg, True)["actions"]), 1)

    def test_exclusions(self):
        for text in ("我单独去仓库", "我偷偷去仓库", "/check 侦查", "我不去仓库", "几点了"):
            self.assertNotIn("joint_window", self.send(1, text))
        self.assertNotIn("joint_window", self.send(1, "去仓库", chat_target="players"))
        self.assertNotIn("joint_window", self.send(1, "去仓库", target_role="其他"))
        self.assertNotIn("joint_window", self.send(4, "我去仓库"))
        self.app.config[USER_ROOM_MEMBERSHIP_KEY]["2"] = {"other"}
        self.assertNotIn("joint_window", self.send(1, "我去仓库"))

    def test_timeout(self):
        with patch.object(joint_turns, "monotonic", return_value=10) as clock:
            one = self.send(1, "我去仓库")
            self.assertEqual(self.check(1, one)["ms"], 8000)
            clock.return_value = 18
            self.assertEqual(len(self.check(1, one)["actions"]), 1)
            two = self.send(2, "我去仓库")
            self.assertNotEqual(one["joint_window"]["id"], two["joint_window"]["id"])

    def test_matching(self):
        for text in ("我去仓库", "我去仓库调查", "我也前往仓库搜查", "我走进仓库看看", "我在仓库检查箱子", "我在仓库里望风"):
            self.assertEqual(joint_turns.classify(text), "place:仓库")
        self.assertNotEqual(joint_turns.classify("我在教堂搜索"), joint_turns.classify("我在仓库搜索"))

    def test_follow_by_name_and_supplement(self):
        self.app.config[USER_ROOM_MEMBERSHIP_KEY]["3"] = {"r-1"}
        one = self.send(1, "我去仓库")
        extra = self.send(1, "我去仓库检查箱子")
        two = self.send(2, "我去教堂")
        three = self.send(3, "我跟韩一起去")
        self.assertEqual([a["uid"] for a in self.check(3, three)["actions"]], ["1", "1", "3"])
        self.assertEqual(len(self.check(2, two)["actions"]), 1)
        self.assertEqual(self.check(1, one)["actions"], [])
        self.assertEqual(self.check(1, extra)["actions"], [])
