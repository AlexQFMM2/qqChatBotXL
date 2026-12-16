"""饥荒服务器管理（BubbleSharkPanel 客户端）单测。

注意：镜像里跑的是 `python -m unittest discover -s tests`，不是 pytest，
所以这里只用标准库 unittest，并 mock 掉 urllib.request.urlopen。
"""

import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from app.dst_admin import (
    DstAdminError,
    DstPanelClient,
    format_kick_result,
    format_restart_result,
    format_status,
    format_uptime,
    match_player,
)


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DstPanelClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = DstPanelClient(
            "http://panel:9527", "dstbot", "Secret#123456", "inst-1"
        )

    def test_enabled_requires_all_values(self) -> None:
        self.assertTrue(self.client.enabled())
        self.assertFalse(
            DstPanelClient("", "dstbot", "pw", "inst-1").enabled()
        )
        self.assertFalse(DstPanelClient("http://p", "", "pw", "inst-1").enabled())
        self.assertFalse(DstPanelClient("http://p", "a", "pw", "").enabled())

    def test_login_success_and_status_parse(self) -> None:
        calls = []

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            calls.append((request.get_method(), url))
            if url.endswith("/app/account/login"):
                return FakeResponse({"status": 1, "data": {"token": "atk_test"}})
            if "online-players" in url:
                return FakeResponse(
                    {
                        "status": 1,
                        "data": {
                            "running": True,
                            "onlinePlayerCount": 2,
                            "players": [
                                {"kuId": "k1", "name": "AlexQFMM"},
                                {"kuId": "k2", "name": "Kuma"},
                            ],
                            "maxPlayers": 8,
                            "partial": False,
                        },
                    }
                )
            if url.endswith("/app/instance/metrics"):
                return FakeResponse(
                    {
                        "status": 1,
                        "data": {
                            "items": {
                                "inst-1": {
                                    "cpuUsageRate": 0,
                                    "memoryMb": 1562,
                                    "uptimeSeconds": 890,
                                }
                            }
                        },
                    }
                )
            if url.endswith("/app/system/info"):
                return FakeResponse(
                    {
                        "status": 1,
                        "data": {
                            "cpu": {"cores": 4, "usageRate": 7.16},
                            "memory": {
                                "totalGb": 5.5,
                                "usedGb": 2.89,
                                "usageRate": 52.5,
                            },
                            "disk": {"totalGb": 98.31, "usedGb": 37.06},
                        },
                    }
                )
            if url.endswith("/app/instance/list"):
                return FakeResponse(
                    {
                        "status": 1,
                        "data": [
                            {
                                "id": "inst-1",
                                "name": "MyDediServer",
                                "status": "running",
                                "runtimeStartedAt": "2026-12-11T01:42:56.667Z",
                            }
                        ],
                    }
                )
            raise AssertionError(f"未预期的请求：{url}")

        with patch("app.dst_admin.urllib.request.urlopen", side_effect=fake_urlopen):
            data = self.client.status()

        self.assertEqual(self.client._token, "atk_test")
        self.assertEqual(data["roster"]["onlinePlayerCount"], 2)
        self.assertEqual(data["instance"]["name"], "MyDediServer")
        self.assertEqual(data["instance_metrics"]["uptimeSeconds"], 890)
        # 第一次请求必须先登录，且 token 通过 header 传递。
        self.assertTrue(calls[0][1].endswith("/app/account/login"))

        text = format_status(data)
        self.assertIn("运行中", text)
        self.assertIn("2/8", text)
        self.assertIn("AlexQFMM", text)
        self.assertIn("Kuma", text)
        self.assertIn("CPU 7.2%", text)
        self.assertIn("37.1/98.3 GB", text)

    def test_login_failure_raises(self) -> None:
        def fake_urlopen(request, timeout=None):
            return FakeResponse(
                {"status": 0, "error": "账号或密码错误", "data": {}}
            )

        with patch("app.dst_admin.urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(DstAdminError) as ctx:
                self.client.roster()
        self.assertIn("账号或密码错误", str(ctx.exception))

    def test_login_without_token_points_at_credentials(self) -> None:
        def fake_urlopen(request, timeout=None):
            # 面板对错误密码可能返回 status=1 但 data 里没有 token。
            return FakeResponse({"status": 1, "data": {}})

        with patch("app.dst_admin.urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(DstAdminError) as ctx:
                self.client.roster()
        self.assertIn("账号或密码", str(ctx.exception))

    def test_panel_unreachable_raises(self) -> None:
        def fake_urlopen(request, timeout=None):
            raise urllib.error.URLError("connection refused")

        with patch("app.dst_admin.urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(DstAdminError) as ctx:
                self.client.roster()
        self.assertIn("连不上面板", str(ctx.exception))

    def test_auth_unauthorized_triggers_relogin(self) -> None:
        logins = []
        payloads = [
            {"status": 0, "code": "AUTH_UNAUTHORIZED", "data": {}},
            {"status": 1, "data": {"token": "atk_new"}},
            {
                "status": 1,
                "data": {"running": True, "players": [], "maxPlayers": 8},
            },
        ]

        def fake_urlopen(request, timeout=None):
            if request.full_url.endswith("/app/account/login"):
                logins.append(1)
            return FakeResponse(payloads.pop(0))

        # 预先放一个"看起来有效"的旧 token，模拟过期。
        self.client._token = "atk_old"
        self.client._token_at = 9_999_999_999.0

        with patch("app.dst_admin.urllib.request.urlopen", side_effect=fake_urlopen):
            data = self.client.roster()

        self.assertEqual(len(logins), 1)  # 旧 token 失效后只重登一次
        self.assertEqual(self.client._token, "atk_new")
        self.assertTrue(data["running"])

    def test_kick_unverified_passes_message_through(self) -> None:
        roster = {
            "running": True,
            "players": [{"kuId": "k1", "name": "AlexQFMM"}],
        }
        player = match_player(roster, "AlexQFMM")
        result = {
            "isSuccess": True,
            "verified": False,
            "message": "没能确认玩家已离开，请刷新在线列表。",
        }
        text = format_kick_result(player, result)
        self.assertIn("没能确认玩家已离开", text)
        self.assertNotIn("已踢出", text)

    def test_kick_verified_reports_success(self) -> None:
        player = {"kuId": "k1", "name": "Kuma"}
        text = format_kick_result(
            player, {"isSuccess": True, "verified": True, "message": ""}
        )
        self.assertEqual(text, "已踢出「Kuma」。")

    def test_kick_rejected_reports_failure(self) -> None:
        player = {"kuId": "k1", "name": "Kuma"}
        text = format_kick_result(
            player, {"isSuccess": False, "message": "玩家不存在"}
        )
        self.assertIn("失败", text)
        self.assertIn("玩家不存在", text)

    def test_restart_result(self) -> None:
        self.assertIn(
            "1 分钟", format_restart_result({"isSuccess": True, "taskId": "t1"})
        )
        with self.assertRaises(DstAdminError):
            format_restart_result({"isSuccess": False, "message": "实例未运行"})


class MatchPlayerTests(unittest.TestCase):
    def test_exact_match(self) -> None:
        roster = {"players": [{"kuId": "k1", "name": "AlexQFMM"}]}
        self.assertEqual(match_player(roster, "AlexQFMM")["kuId"], "k1")

    def test_case_insensitive_match(self) -> None:
        roster = {"players": [{"kuId": "k1", "name": "Kuma"}]}
        self.assertEqual(match_player(roster, "kuma")["kuId"], "k1")

    def test_missing_player_lists_current(self) -> None:
        roster = {"players": [{"kuId": "k1", "name": "Kuma"}]}
        with self.assertRaises(DstAdminError) as ctx:
            match_player(roster, "Nobody")
        self.assertIn("在线名单里没有", str(ctx.exception))
        self.assertIn("Kuma", str(ctx.exception))

    def test_duplicate_names_rejected(self) -> None:
        roster = {
            "players": [
                {"kuId": "k1", "name": "Alex"},
                {"kuId": "k2", "name": "Alex"},
            ]
        }
        with self.assertRaises(DstAdminError) as ctx:
            match_player(roster, "Alex")
        self.assertIn("同名", str(ctx.exception))

    def test_empty_name_rejected(self) -> None:
        with self.assertRaises(DstAdminError):
            match_player({"players": []}, "   ")


class FormattingTests(unittest.TestCase):
    def test_uptime(self) -> None:
        self.assertEqual(format_uptime(0), "刚开始")
        self.assertEqual(format_uptime(59), "0 分")
        self.assertEqual(format_uptime(890), "14 分")
        self.assertEqual(format_uptime(3 * 3600 + 12 * 60), "3 小时 12 分")
        self.assertEqual(format_uptime(2 * 86400 + 5 * 3600), "2 天 5 小时")

    def test_status_when_not_running(self) -> None:
        data = {
            "roster": {"running": False, "players": [], "maxPlayers": 8},
            "instance_metrics": {},
            "system": {},
            "instance": {"name": "MyDediServer"},
        }
        text = format_status(data)
        self.assertIn("未运行", text)
        self.assertIn("实例未运行", text)

    def test_status_truncates_long_player_list(self) -> None:
        players = [{"kuId": f"k{i}", "name": f"玩家{i}"} for i in range(13)]
        data = {
            "roster": {
                "running": True,
                "onlinePlayerCount": 13,
                "players": players,
                "maxPlayers": 20,
            },
            "instance_metrics": {"uptimeSeconds": 60},
            "system": {},
            "instance": {"name": "Server"},
        }
        text = format_status(data)
        self.assertIn("玩家0", text)
        self.assertNotIn("玩家12", text)
        self.assertIn("等 13 人", text)


if __name__ == "__main__":
    unittest.main()
