# V1.7 · Phase 2 任务与验证

2026-12-27。Codex 负责实现和隔离自测。Antigravity 负责独立审查与实测。Phase 1 第二轮审查已通过。

- [x] 核对现有 AI 平台、用量、背包、骰桌、战斗、托管与房间视图，整理 SPEC。
- [x] 隔离存储、AI 参谋、按来源计量、纸条与内部留言。
- [x] 点名投掷、战斗控场与脱敏、背包审批、AI 玩家手点。
- [x] 手册五页、调查员入口、账单与主应用交互。
- [x] 专项与回归测试、类型检查、构建和浏览器验证。
- [x] Antigravity 完成第一轮独立审查，见 [REVIEW.md](REVIEW.md)。
- [ ] Antigravity 复验返修结果并放行。

## 第一轮审查返修 · 2026-12-27

- [x] P1-1 · `data/plugins/investigator-book/entry.py` 的 `GET /book/<room>` 先在房间锁内读取快照，释放锁后再打开 `books.sqlite`。成员、卡片、密函、共享线索和纸条使用同一份房间信息，读库期间不再请求房间锁。
- [x] P2-1 · `backend/trpg_server/keeper_actions.py` 的 `_publish` 仅给广播副本附加字符串 `room_id`，保留扁平消息和原落盘格式。点名检定骰卡、背包批准与驳回回执均校验消息 ID、频道、房间标识及内容。
- [x] `tests/test_human_kp_p2.py` 新增并发回归。用两个独立 Flask 会话，在 KP 标记纸条已读的真实 SQLite 事务提交前发起玩家 GET，检查取锁、开库顺序、双方成功响应及已读状态。测试使用 `tmp_path`，未连接运行中的 8086 服务。

|复验|结果|
|---|---|
|锁序、两种投掷开关和背包回执共四项|修复前 4 项失败，观测到开库先于取锁、广播缺少房间 ID。修复后 4 项通过|
|`.venv/bin/pytest -q --tb=short --disable-warnings tests/test_human_kp_p2.py::test_book_snapshot_precedes_sqlite_during_keeper_write`|连续独立运行 5 次均通过|
|`.venv/bin/pytest -q --tb=short tests/test_human_kp_p2.py tests/test_human_kp_p1.py tests/test_private_intel.py tests/test_handbook_inventory.py --show-capture=no`|83 passed, 5 warnings in 10.37s。警告来自 SWIG 类型的弃用提示|
|Node 加载现有 `dist/public/js/chat.js` 的消息归一化和接收函数，模拟切换房间|当前房间骰卡和 KP 回执各渲染一次，切房后两条旧房间迟到消息均被忽略。未连接真实 Socket.IO 服务|

## 开发中复验

- 首轮合并回归 970 项通过。随后补充并发提问与清空、同笔审批、无平台、回档、换卡、归档、撤席、战斗与骰桌迟到响应测试。
- 首轮无头点击的检定难度定位到了同名的密函字段。将定位限定在点名表单后，P1 原界面、P2 宽屏和窄屏均通过。随后在页面中加入实际构建的骰桌脚本，复验文本档按钮及 /roll 处理。
- 扩至 67 个测试文件后，首次出现 1 项旧日志测试失败、1130 项通过。原测试仅模拟第一次查房，P1 路由在锁内重读成员时临时目录没有 info.json，导致 403。改为在 tmp_path 建立真实房间，保留原日志隐私断言，增加消息实际落盘断言。单文件复验 `tests/test_chat_agent_context.py` 为 27 passed。

## 已自测范围

|模块|覆盖点|
|---|---|
|AI 参谋|工具禁用、上下文 18000 字限制、场景与 NPC 备注、规则查询、近期公开对话、连续问答、用量分项及失败脱敏。验证无平台、AI 关闭、重复提交、清空与撤席、归档和回档期间的迟到响应|
|纸条与悄悄话|双调查员分隔、跨角色卡和回档分支、已读回执、回复时卡绑定、200 条上限和仅作者删除。验证 X-Book-User、权限、禁缓存、私有区不进个人笔记、消息流、存档节点、AI 历史、归档或团录|
|点名检定|开关两种状态、真实技能及属性、困难和极难、奖惩骰、真实骰面、非法骰面、重复投掷、强制投掷和超时。已失效的发起席位、角色和分支不能结算|
|战斗|主副 KP、无席房主、玩家回合。开战、加怪、攻击、射击、战技、延迟、跳过、推进和结束。核对 HTTP 与 Socket.IO 的玩家视图、日志、NPC 数值、回档后的挂起攻击|
|背包|使用不扣量、消耗、保留属性的转交、武器、驳回、超额、重复 nonce、双 KP 并发、接收端异常时双方均不写入、回档不重复扣除|
|AI 玩家|手点发起、普通成员与无席房主拒绝、聊天不自动触发、禁用、归档、旧回合不落盘、私密工具输出拦截、交还 AI 后只同步一次|
|无头浏览器|独立临时配置，加载编译后的 chat、rooms、combat、diceTable、prop-editor 及插件 JS/CSS。P1 原回归和 P2 宽屏、窄屏两组。验证切号与撤席清理、工坊迟到回复、纸条已读、三种草稿去向、点名、投掷按钮、/roll、审批与战斗操作|

## 命令与输出

在 The-Veil 根目录执行，pytest 使用项目虚拟环境，房间、手册数据库、身份、归档和历史均指向测试临时目录。以下数量有交叉，不累加。

|命令|结果|
|---|---|
|`npm run typecheck`|退出 0。主工程与 React 两套 tsc --noEmit 通过|
|`npm run build:frontend`|退出 0。128 个经典脚本打包到 4 个启动文件和 3 个可选主题，dice3d.js 为 590.1kb。已检查 index.html 引用本次 chat、rooms 哈希包|
|`node --check data/plugins/investigator-book/ui/book.js`|退出 0，无语法错误。另检查 veil-map 的 map.js、dist/public/js 下的 chat、rooms、combat、diceTable、props/prop-editor 和两个新启动包，全部通过|
|`.venv/bin/pytest -q --tb=short tests/test_human_kp_p2.py tests/test_human_kp_p1.py --show-capture=no`|68 passed, 5 warnings in 9.90s|
|`git diff --check`（本期相关目录）|退出 0。另比对新增文件与启动包引用，未发现新增行尾空格或缺失的启动包|
|`.venv/bin/pytest -q --tb=short tests/test_human_kp_p2.py --show-capture=no -p no:cacheprovider`|39 passed, 5 warnings in 7.65s|
|下列 67 个文件合并复跑|1131 passed, 5 warnings in 93.64s，退出 0。含 P2 专项 39 项，P1 专项 29 项|

```sh
.venv/bin/pytest -q --tb=short \
  tests/test_{handbook_inventory,private_intel,props,veil_map_plugin,rooms_routes_snapshot,joint_turns,phase3_rooms,room_interlude}.py \
  tests/test_{room_log,room_console_routes,room_narrative_routes,room_console_archive,room_shutdown_autosave,multiplayer_teams,investigator_sheet,case_evidence,kp_reply_quotes,room_modes,plugin_ui_host}.py \
  tests/test_{multiplayer_pace,chat_turn_pipeline}.py \
  tests/test_human_kp_p1.py \
  tests/test_{world_override,world_override_scope,scenario_modules,scenario_trigger_runtime,scenario_trigger_semantics,scenario_import_triggers,trigger_system,coc7_batch5_magic,room_rules}.py \
  tests/test_{graph_scene_handouts,kp_handout_delivery,frontend_auth_and_submission_guards,frontend_ai_telemetry}.py \
  tests/test_{human_kp_p2,combat_golden,combat_roll_failures,combat_rules,coc7_batch4_combat_rules,dice_animation,dice_policy,dnd5e_combat,dnd5e_combat_log_chain,dnd5e_vtt_dice,kp_combat_fright,kp_roll_once,room_ai_players,room_combat_commands,room_state,room_state_concurrency,room_usage,ruleset_b1_combat_context,ruleset_d1_combat_semantics,ruleset_d2_weapon_ownership,ruleset_d3_dispatch,ruleset_f1_pending_types,ruleset_knowledge,ruleset_knowledge_routes,veil_map_combat_link}.py \
  tests/test_{chat_agent_context,coc7_audit_fixes,room_card_occupancy,room_console_commands,room_console_store,room_narrative_commands,scene_travel}.py \
  --show-capture=no
```

五条警告均来自 SWIG 内建类型缺少 `__module__` 的 DeprecationWarning。

## 已知限制与待独立实测

- 模型和规则返回使用可控测试响应，验证了上下文、拟稿和用量流转。真实模型的回答质量、延迟、服务商计量回传以及实际费用待独立验收。并发提问防重位于服务进程内，沿用项目单进程运行方式。
- 无头测试使用临时 Edge 配置，请求窗口为 1440×940 和 390×940，HTTP、Socket.IO、Bootstrap 与工坊生成服务为模拟。后端使用 Flask 测试客户端、真实临时文件与 SQLite，广播通过事件捕获验证。真实双端并发网络、移动设备触屏、WebGL 骰子动画、真实工坊生成及样式观感仍需独立实测。
- 每次点名明确创建一次待投，沿用现有骰桌超时，禁止同一次裁定重投。纸条和参谋问答按分支隔离，内部备忘按房间保留。工坊转入长度沿用现有 800 字限制。
- 本轮仅 Phase 2。未启动或重启 8086 服务，未操作真实房间、用户、手册数据。所有修改保留在工作区，未提交、推送或部署。

## 本轮文件清单

按开发前工作区副本逐文件比较。列出实际内容变化，省略重新打包后字节相同的文件。共 42 个源代码、文档及测试文件，另有 8 个当前构建产物及构建替换掉的 2 个旧哈希包。

### 新增 · 8 个文件

- `backend/trpg_server/combat/visibility.py`
- `backend/trpg_server/keeper_actions.py`
- `backend/trpg_server/keeper_copilot.py`
- `backend/trpg_server/keeper_extensions.py`
- `docs/human-kp-p2/SPEC.md`
- `docs/human-kp-p2/TASKS.md`
- `tests/test_human_kp_p2.py`
- `tests/tools/human_kp_p2_ui.html`

### 修改 · 34 个文件

- `backend/trpg_server/agents/context.py`
- `backend/trpg_server/agents/player_agent.py`
- `backend/trpg_server/agents/player_roll.py`
- `backend/trpg_server/agents/room_state.py`
- `backend/trpg_server/agents/tools/combat.py`
- `backend/trpg_server/agents/tools/dice.py`
- `backend/trpg_server/agents/tools/inventory.py`
- `backend/trpg_server/combat/scheduler.py`
- `backend/trpg_server/keeper.py`
- `backend/trpg_server/props/policy.py`
- `backend/trpg_server/room_kp.py`
- `backend/trpg_server/room_log/model.py`
- `backend/trpg_server/room_ops/autosave.py`
- `backend/trpg_server/room_ops/views.py`
- `backend/trpg_server/room_ops/visibility.py`
- `backend/trpg_server/room_rules.py`
- `backend/trpg_server/room_usage.py`
- `backend/trpg_server/routes/combat.py`
- `backend/trpg_server/routes/dice_rolls.py`
- `backend/trpg_server/routes/rooms_ai_players.py`
- `backend/trpg_server/routes/rooms_lifecycle.py`
- `backend/trpg_server/routes/rooms_messages.py`
- `backend/trpg_server/socket_events.py`
- `data/plugins/investigator-book/entry.py`
- `data/plugins/investigator-book/ui/book.css`
- `data/plugins/investigator-book/ui/book.js`
- `frontend/src/app/chat.ts`
- `frontend/src/app/combat.ts`
- `frontend/src/app/diceTable.ts`
- `frontend/src/app/props/prop-editor.ts`
- `frontend/src/app/rooms.ts`
- `frontend/src/types/room.d.ts`
- `tests/test_chat_agent_context.py`
- `tests/test_human_kp_p1.py`

### 构建产物内容变化 · 8 个文件

- `dist/public/index.html`
- `dist/public/js/boot/chat.d7cd197ff4bc6e81.js`
- `dist/public/js/boot/rooms.9518c207a3f8f81c.js`
- `dist/public/js/chat.js`
- `dist/public/js/combat.js`
- `dist/public/js/diceTable.js`
- `dist/public/js/props/prop-editor.js`
- `dist/public/js/rooms.js`

### 构建自动替换的旧包 · 2 个文件

- `dist/public/js/boot/chat.5c7ef8c71782e95e.js`
- `dist/public/js/boot/rooms.65064fcabff8ac06.js`
