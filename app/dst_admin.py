"""BubbleSharkPanel 客户端：查询饥荒服务器状态、重启实例、踢玩家。

只依赖标准库：机器人镜像是 slim，不引入额外 pip 依赖。
凭证与 token 只保存在进程内存里，异常信息与日志中不得出现密码或 token。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PLAYER_LIST_LIMIT = 10


class DstAdminError(RuntimeError):
    """面板不可达、认证失败或业务返回失败。"""


class DstPanelClient:
    """面板 API 的最小封装，只覆盖本机器人需要的 6 个端点。"""

    def __init__(
        self,
        base_url: str,
        account: str,
        password: str,
        instance_id: str,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.account = account or ""
        self.password = password or ""
        self.instance_id = instance_id or ""
        self.timeout = timeout
        self._token = ""
        self._token_at = 0.0

    # ---- 基础 ----
    def enabled(self) -> bool:
        return bool(
            self.base_url and self.account and self.password and self.instance_id
        )

    def _login(self) -> None:
        resp = self._request(
            "POST",
            "/app/account/login",
            {"account": self.account, "password": self.password},
            auth=False,
        )
        token = str(self._unwrap(resp).get("token") or "")
        if not token:
            raise DstAdminError("面板登录失败：机器人账号或密码不正确")
        self._token = token
        self._token_at = time.time()

    def _headers(self, auth: bool) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if not auth:
            return headers
        # token 有效期 900 秒，提前 300 秒刷新，避免恰好过期。
        if not self._token or time.time() - self._token_at > 600:
            self._login()
        headers["token"] = self._token
        return headers

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        auth: bool = True,
        retry: bool = True,
    ) -> dict:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(self.base_url + path, data=body, method=method)
        for key, value in self._headers(auth).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except Exception:
                raise DstAdminError(f"面板返回 HTTP {exc.code}") from exc
        except Exception as exc:
            raise DstAdminError(f"连不上面板：{exc}") from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise DstAdminError("面板返回的不是 JSON") from exc
        if auth and retry and str(data.get("code")) == "AUTH_UNAUTHORIZED":
            # token 过期或被吊销：清掉缓存，重登一次再试。
            self._token = ""
            self._token_at = 0.0
            return self._request(method, path, payload, auth=auth, retry=False)
        return data

    def _get(self, path: str) -> dict:
        return self._request("GET", path)

    def _post(self, path: str, payload: dict | None = None) -> dict:
        return self._request("POST", path, payload if payload is not None else {})

    @staticmethod
    def _unwrap(resp: dict) -> dict:
        if str(resp.get("status")) == "1":
            return resp.get("data") or {}
        raise DstAdminError(str(resp.get("error") or "面板返回失败"))

    # ---- 业务 ----
    def roster(self) -> dict:
        return self._unwrap(
            self._get(
                "/app/instance/cluster/online-players?instanceId="
                + urllib.parse.quote(self.instance_id)
            )
        )

    def status(self) -> dict:
        metrics = self._unwrap(
            self._post("/app/instance/metrics", {"instanceIds": [self.instance_id]})
        )
        system = self._unwrap(self._get("/app/system/info"))
        instances = self._unwrap(self._post("/app/instance/list", {}))
        instance = next(
            (
                item
                for item in (instances or [])
                if isinstance(item, dict) and item.get("id") == self.instance_id
            ),
            {},
        )
        return {
            "roster": self.roster(),
            "instance_metrics": (metrics.get("items") or {}).get(
                self.instance_id, {}
            ),
            "system": system,
            "instance": instance,
        }

    def restart(self) -> dict:
        return self._unwrap(
            self._post("/app/instance/restart", {"id": self.instance_id})
        )

    def kick(self, ku_id: str) -> dict:
        if not ku_id:
            raise DstAdminError("缺少玩家的 kuId，无法踢出")
        return self._unwrap(
            self._post(
                "/app/instance/players/kick",
                {"instanceId": self.instance_id, "kuId": ku_id},
            )
        )


    def mods(self) -> list[dict]:
        """当前已订阅的 Mod 列表（含名称、工坊 ID、启用状态）。"""
        payload = self._unwrap(
            self._get(
                "/app/instances/"
                + urllib.parse.quote(self.instance_id)
                + "/mods"
            )
        )
        return [
            item
            for item in (payload.get("mods") or [])
            if isinstance(item, dict)
        ]

# ---- 格式化辅助（纯函数，便于单测）----


def _number(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _one_decimal(value) -> str:
    text = f"{_number(value):.1f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def format_uptime(seconds) -> str:
    try:
        total = int(seconds or 0)
    except (TypeError, ValueError):
        total = 0
    if total <= 0:
        return "刚开始"
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days} 天 {hours} 小时"
    if hours:
        return f"{hours} 小时 {minutes} 分"
    return f"{minutes} 分"


def _uptime_seconds(metrics: dict, instance: dict) -> int:
    value = metrics.get("uptimeSeconds")
    if value is not None:
        try:
            return int(value)
        except (TypeError, ValueError):
            pass
    started = instance.get("runtimeStartedAt")
    if started:
        try:
            moment = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            return int((datetime.now(timezone.utc) - moment).total_seconds())
        except (TypeError, ValueError):
            pass
    return 0


def format_status(data: dict) -> str:
    """把 status() 的原始结果转成 QQ 友好的短消息。"""
    roster = data.get("roster") or {}
    metrics = data.get("instance_metrics") or {}
    system = data.get("system") or {}
    instance = data.get("instance") or {}

    name = str(instance.get("name") or "饥荒服务器").strip() or "饥荒服务器"
    running = bool(roster.get("running"))
    if running:
        head = f"📊 {name} · 运行中（已开 {format_uptime(_uptime_seconds(metrics, instance))}）"
    else:
        head = f"📊 {name} · 未运行"

    players = [
        str(player.get("name") or "?").strip()
        for player in (roster.get("players") or [])
        if isinstance(player, dict)
    ]
    max_players = roster.get("maxPlayers") or 0
    count = roster.get("onlinePlayerCount")
    if count is None:
        count = len(players)
    if running:
        if players:
            shown = "、".join(players[:PLAYER_LIST_LIMIT])
            suffix = f" 等 {len(players)} 人" if len(players) > PLAYER_LIST_LIMIT else ""
            line = f"👥 在线 {count}/{max_players}：{shown}{suffix}"
        else:
            line = f"👥 在线 0/{max_players}：暂无玩家"
        if roster.get("partial"):
            line += "（名单可能不完整）"
    else:
        line = "👥 在线：实例未运行"

    cpu = system.get("cpu") or {}
    memory = system.get("memory") or {}
    disk = system.get("disk") or {}
    parts: list[str] = []
    if cpu.get("usageRate") is not None:
        parts.append(f"CPU {_one_decimal(cpu.get('usageRate'))}%")
    if memory.get("totalGb") is not None and memory.get("usedGb") is not None:
        parts.append(
            f"内存 {_one_decimal(memory.get('usedGb'))}/{_one_decimal(memory.get('totalGb'))} GB"
            f"（{_one_decimal(memory.get('usageRate'))}%）"
        )
    if disk.get("totalGb") is not None and disk.get("usedGb") is not None:
        parts.append(
            f"磁盘 {_one_decimal(disk.get('usedGb'))}/{_one_decimal(disk.get('totalGb'))} GB"
        )
    lines = [head, line]
    if parts:
        lines.append("🖥 " + " ｜ ".join(parts))
    return "\n".join(lines)


def match_player(roster: dict, player_name: str) -> dict:
    """按昵称在在线名单里定位唯一玩家；找不到或重名都抛错。"""
    name = (player_name or "").strip()
    if not name:
        raise DstAdminError("请给出要踢的玩家昵称。")
    players = [
        player
        for player in (roster.get("players") or [])
        if isinstance(player, dict)
    ]
    matched = [
        player for player in players if str(player.get("name") or "").strip() == name
    ]
    if not matched:
        matched = [
            player
            for player in players
            if str(player.get("name") or "").strip().casefold() == name.casefold()
        ]
    if not matched:
        current = "、".join(
            str(player.get("name") or "?") for player in players
        ) or "暂无玩家"
        raise DstAdminError(f"在线名单里没有「{name}」。当前在线：{current}")
    if len(matched) > 1:
        raise DstAdminError(
            f"在线名单里有 {len(matched)} 个同名玩家「{name}」，无法确定踢哪一个，请换个说法或手动处理。"
        )
    return matched[0]


def format_kick_result(player: dict, result: dict) -> str:
    name = str(player.get("name") or "该玩家").strip() or "该玩家"
    if result.get("isSuccess") and result.get("verified"):
        return f"已踢出「{name}」。"
    if result.get("isSuccess"):
        detail = str(result.get("message") or "面板已下发踢出指令，但没能确认玩家已经离开。")
        return f"已向「{name}」下发踢出指令，但{detail}"
    detail = str(result.get("message") or "面板拒绝了这次操作。")
    return f"踢出「{name}」失败：{detail}"


def format_restart_result(result: dict) -> str:
    if result.get("isSuccess"):
        # 重启是异步任务，不能立刻声称已经恢复。
        return "重启指令已下发，大约 1 分钟后恢复；恢复后可以再问我一次状态。"
    detail = str(result.get("message") or "面板拒绝了这次重启。")
    raise DstAdminError(f"重启失败：{detail}")


MOD_LIST_LIMIT = 40


def format_mods(mods: list[dict]) -> str:
    """把 mods() 的结果转成 QQ 友好的清单。"""
    rows = [
        mod
        for mod in (mods or [])
        if isinstance(mod, dict) and str(mod.get("workshopId") or "").strip()
    ]
    ready = [mod for mod in rows if mod.get("installStatus") == "ready"]
    enabled = [mod for mod in ready if mod.get("enabled")]
    if not enabled:
        return "服务器当前没有启用中的 Mod。"
    lines = [f"🧩 服务器现有 {len(enabled)} 个 Mod："]
    for index, mod in enumerate(enabled[:MOD_LIST_LIMIT], 1):
        name = str(mod.get("name") or "").strip() or "未命名"
        wid = str(mod.get("workshopId") or "").strip()
        lines.append(f"{index}. {name}（{wid}）")
    if len(enabled) > MOD_LIST_LIMIT:
        lines.append(f"……其余 {len(enabled) - MOD_LIST_LIMIT} 个略。")
    return "\n".join(lines)
