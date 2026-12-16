# 短篇互动小说技能（store-game）接入

- 日期：2026-12-16（Asia/Shanghai）
- 目标：让 QQ（后续含微信）的夏莉在用户明确请求时，直接用内置提示词主持短篇互动小说。
- 基线：线上 `qqchat:dst-mods-20261212`（已同步回仓库基线 `7b2852c`）。
- 代码提交：`25f0e228743584bef75ff9841f07e33e3788f65a`，已推送 `origin/main`。

## 方案与决策

- qqChat 没有 Codex/DSh 式 `SKILL.md` 自动加载器，因此采用现有 `app/prompts/` 先例：新增 `app/prompts/store_game.md` 与 `app/store_game.py`，在 `bot.py` 中条件注入系统提示。技能源文本来自 `skills/store-game`（`SKILL.md` + 5 份 references），合并为自包含提示词，无脚本、网络或工具权限。
- 只在用户明确要求开局/重开（如“来一局文字游戏”“互动小说”“左右二选一”“重开”），或最近机器人消息仍有 store-game 待选牌时注入；结局牌出现后停止注入。判断依赖待选牌 `**左**`/`**右**` 行与 `**结局` 行，提示词要求模型保留这些格式。
- 对局进行中临时读取 `STORE_GAME_CONTEXT_MESSAGES`（默认 60）条历史，普通聊天仍用 `CONTEXT_MESSAGES`；不修改现有群聊上下文配置。
- `STORE_GAME_ENABLED` 默认开启，可设为 false 关闭；不新增数据库表、工具或外部服务。QQ 群上下文仍是全群共用，多人插话不保证按玩家隔离。
- 微信 `wxchat-bot` 仍在旧镜像且本次未重建，待后续单独发布才会带该提示词。

## 验证

- 本地完整回归：`410 tests` OK，`skipped=1`（本机无 pilk 的既有 SILK 检查）。新增 `tests/test_store_game.py` 7 项，覆盖提示词完整性、触发/结局判断、配置开关、条件注入与对局历史扩展。
- 服务器构建阶段镜像内测试通过：`410 tests` OK，`skipped=2`（应用镜像不含 FFmpeg/pilk 的既有检查）。
- 镜像：`qqchat:store-game-25f0e22`，`sha256:1043f6326384c1f383a826a9a4b39588265bcf7936bc045f5ca3fc0674e4d579`。
- 容器内真实模型合成预检（平台发送未调用）：首牌返回 397 字符，包含四维、`**左**`/`**右**`，状态识别为 `active`；第二回合“左”结算后 323 字符，状态仍 `active`。第二轮首次触达输出上限后按既有压缩重答恢复为完整牌面；正式请求另有回复长度预算提示。
- 线上状态：`qqchat-bot` 使用新镜像，`healthy`，Webhook ready，任务/记忆队列 0；健康接口正常。启动日志无错误。

## 发布与回滚

- 服务器 `/home/ubuntu/qqChat/releases/store-game-25f0e22/qqchat` 存放来自提交 `25f0e22` 的归档源码（161 个文件，归档 SHA-256 `42e17a770a4bad137ec45c14471cdfb6f53ebb0d519f5744724fcd6ac9cde21f`）和 `Dockerfile.release`。
- 仅修改 `.release.env` 的 `QQCHAT_IMAGE` 与 `QQCHAT_BUILD_CONTEXT`，随后 `docker compose --env-file .release.env up -d --no-build qqchat-bot`；其他服务与容器未动。
- 回滚：`deploy-backups/store-game-25f0e22/release.env.previous` 保存修改前的发布配置；恢复后重建 `qqchat-bot` 即回到 `qqchat:dst-mods-20261212`。不改数据库、人格、模型、权限、数据卷。
- 待办：用户在 QQ 群 @ 夏莉发送“来一局文字游戏”做真实群聊验收；微信接入待单独发布。

## 变更记录

- 2026-12-16：完成提示词接入、测试、候选镜像构建、线上发布与合成模型预检。


## 触发词修复（2026-12-16 16:20）

- 用户实测 `@夏莉 来一场故事冒险，背景你随机吧` 时没有加载 store-game 规则，回复为普通三分支冒险。原因是开局匹配未覆盖“来一场……故事/冒险”。
- 提交 `8a2f75e81216608ad8f86ff004676c9477e2f1b9` 扩展触发：支持“来/玩/开始/开 + 一/无 场 + 故事/冒险/文字/互动/剧情”及“故事冒险/互动冒险”，补充回归用例；完整回归 410 项通过。
- 镜像 `qqchat:store-game-8a2f75e`，ID `sha256:641d42ae2762e08864d85d14b7c625fce39c816943f51ddb571a24b35dd805e7`；容器内真实模型用原句预检，返回 410 字符完整首牌（四维面板 + **左**/**右**，状态 active），`qqchat-bot` healthy。
- 回滚保留 `qqchat:store-game-25f0e22` 与 `qqchat:dst-mods-20261212`；本版回滚配置在 `deploy-backups/store-game-8a2f75e/release.env.previous`。


## 技能规则刷新（2026-12-16 16:45）

- 依据 `skills/store-game` 最新改动（SKILL.md 与五份 references，工作区更新时间 16:35–16:41）重新生成 `app/prompts/store_game.md`：新增首牌标题下“你是……”角色介绍、暂停/重开/复盘、玩家追问时的复盘方法，并更新四维、结算、牌面与结局规则。
- 同步扩展 `app/store_game.py` 与 `app/bot.py`：结局后用户询问“没看懂/人物关系/思路/设定/角色/数值/结局”等复盘问题时仍注入规则，并保留最多 60 条对局历史；天气等无关闲聊不注入，重开另起一局时按普通窗口处理。
- 提交 `e6a6b230b395b05ffbc5215ce9ae2fd42063d192` 已推送 main；本地与镜像内测试 **411 项通过**（跳过既有音频环境检查）。
- 镜像 `qqchat:store-game-e6a6b23`，ID `sha256:de5cdaade67665dc49e5e246c8aff5521dde53a343f137c8e05600f122abb358`；容器内真实模型按线上回复预算做首牌预检，返回“你是**《南巷画报》的末任编辑**”、四维面板与 `**左**`/`**右**`，状态 active；`qqchat-bot` healthy。
- 回滚保留 `qqchat:store-game-8a2f75e`、`qqchat:store-game-25f0e22`、`qqchat:dst-mods-20261212`；本版回滚配置在 `deploy-backups/store-game-e6a6b23/release.env.previous`。


## 技能规则再次刷新（2026-12-16 17:10）

- 依据 `skills/store-game` 最新改动（SKILL.md 与五份 references，工作区更新时间 16:59–17:01）重新生成 `app/prompts/store_game.md`：随机开局改为自选具体玩法与身份，取消悬疑/查案/解谜主线，首牌改为“你是……”加一小段通俗剧情，强化四五维目标、结算和复盘示例。
- 触发词补充“随机开局/随机来一局/随机故事”等（`app/store_game.py`）；完整回归 **411 项通过**。
- 提交 `abcf29b447fd8ebe76ad572ac10ab983bf888318` 已推送 main；镜像 `qqchat:store-game-abcf29b`，ID `sha256:5e82ddfecb3299ee92381fd09c307e5d8073a7ade8b6f04c4485d48ba24d0329`。容器内真实模型按线上回复预算预检，返回《带外星团游地球》374 字符首牌，含“你是**地球观光社唯一的导游**”、四维面板与左右选项。
- 回滚保留 `qqchat:store-game-e6a6b23` / `8a2f75e` / `25f0e22` / `dst-mods-20261212`；本版回滚配置在 `deploy-backups/store-game-abcf29b/release.env.previous`。


## 技能规则刷新：支持自拟行动（2026-12-16 19:15）

- 依据 `skills/store-game` 最新改动重新生成 `app/prompts/store_game.md`：明确玩家选左/选右/补充做法/自拟行动都按同一标准结算；新增“先听完玩家的打算”“选项加做法”“带条件的决定”“另出主意”“指出矛盾”，调整四维为“恰好四个能反复影响决定的变量”，并同步写作/结局/示例。
- 群聊执行约定同步说明玩家可自拟行动；完整回归 **411 项通过**。
- 提交 `2df8b8bfe52980b4e221b47239c5e8fe1b1e4ec8` 已推送 main；镜像 `qqchat:store-game-2df8b8b`，ID `sha256:9adad8eaf35106de686eeab5319203f0c41b8fca9a22ce5becadbc4e9317ee89`。容器内真实模型预检返回《同人展第一天》339 字符首牌，状态 active；`qqchat-bot` healthy。
- 回滚保留 `qqchat:store-game-abcf29b` / `e6a6b23` / `8a2f75e` / `25f0e22` / `dst-mods-20261212`；本版回滚配置在 `deploy-backups/store-game-2df8b8b/release.env.previous`。
