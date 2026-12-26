# V1.7 · Phase 1 任务与交付记录

2026-12-27，The-Veil 本机工作区。Codex 完成规格、代码、编译、第一轮返修及隔离自测。Antigravity 已完成初审，待复审与实测验收。所有改动保持未提交。

|交付物|状态|
|---|---|
|docs/human-kp-p1/SPEC.md|完成。数据字段、权限矩阵、API、事件、边界、扩展约定和验收用例|
|docs/human-kp-p1/TASKS.md|开发、返修与自测记录完成，独立复验待填|
|Phase 1|已实现并通过下列自测，未发布，未重启服务|

## 独立审查第一轮返修 · 2026-12-27

对应 [REVIEW.md](REVIEW.md) 第一轮意见。5 项 P1 与 2 项 P2 已完成返修及隔离复验，待 Antigravity 独立复审。下方保留初次交付数据，初次与返修各次运行的通过数不累加。

|编号|修复与可复验结果|
|---|---|
|P1-1|获准的直接和排队世界意志均请求延迟发布。服务器以一次性 `pending_narration` 核对 `ai_reply`，只落一条真实 KP 回复。非白名单请求、手发 `type=kp`、跨账号、改文与重放均返回 403。|
|P1-2|锁内检查归档状态。7 种席位操作及手册 POST 的 HP、备忘、密函均返回 `409 room_archived`。对比房间、历史和手册文件的字节与修改时间，确认无写入、无同步、无广播。在席者 GET 可读。|
|P1-3|旧触发器目录保留 visibility，默认 player_visible。公开发放按玩家可见性校验。AI 与真人房间发放 kp_only 均返回 `409 visibility_denied`，无消息与通知，正常资料可发。手册过滤隐藏按钮，公共渲染器也拒绝生成秘密内容。|
|P1-4|kp_changed 携带 active_kp_ids 和 kp_revision，经事件 detail 传给手册。审批、主副移交保留宽屏、页签和未提交编辑，结局按钮随权限切换。验证迟到撤席、有效撤席立即清屏、旧快照无法恢复及重新授权后重新加载。|
|P1-5|扣血与治疗均通过 room_rules.save_room_info 将 HP 和伤势一次写入。核实原 _write_room 已委托同一保存函数，治疗分支原先会重复写入。复验伤害后 HP 11→8、治疗上限 8→12 和对应记录。副 KP 标记结局被拒，主 KP 成功写入后向全房发送只含 room_id 的 room_members_changed。|
|P2-1、P2-2|重开建房弹窗默认取消认领。手册可展示和搜索数组及字典格式的技能，保留 0 值。|

### 返修验证

新增 16 个后端用例（含参数化）和 1 个无头浏览器用例。改业务代码前，后端复现结果为 16 failed、12 passed。修复后在项目根目录用 zsh 运行以下命令。

```sh
npm run typecheck
npm run build:frontend
node --check data/plugins/investigator-book/ui/book.js
node --check data/plugins/veil-map/ui/map.js
node --check dist/public/js/chat.js
node --check dist/public/js/rooms.js
.venv/bin/pytest -q --tb=short tests/test_human_kp_p1.py
.venv/bin/pytest -q --tb=short tests/test_{handbook_inventory,private_intel,props,veil_map_plugin,rooms_routes_snapshot,joint_turns,phase3_rooms,room_interlude}.py tests/test_{room_log,room_console_routes,room_narrative_routes,room_console_archive,room_shutdown_autosave,multiplayer_teams,investigator_sheet,case_evidence,kp_reply_quotes,room_modes,plugin_ui_host}.py tests/test_{multiplayer_pace,chat_turn_pipeline}.py tests/test_human_kp_p1.py tests/test_{world_override,world_override_scope,scenario_modules,scenario_trigger_runtime,scenario_trigger_semantics,scenario_import_triggers,trigger_system,coc7_batch5_magic,room_rules}.py tests/test_{graph_scene_handouts,kp_handout_delivery,frontend_auth_and_submission_guards,frontend_ai_telemetry}.py
git diff --check
```

- 类型检查、前端构建、四个脚本语法检查和空白检查均退出 0。构建输出 `Packed 128 classic scripts into 4 startup files and 3 optional themes`。已核对 dist/public/index.html 引用本轮 chat、rooms 启动文件。
- 专项测试 `29 passed, 5 warnings in 4.52s`。35 个文件合并运行（含专项）为 `593 passed, 5 warnings in 67.94s (0:01:07)`。警告为 SWIG 类型的 DeprecationWarning。
- 无头 Edge 使用 pytest 临时用户目录，加载实际编译的 chat.js、rooms.js 和手册插件，模拟 HTTP 与 Socket.IO。后端使用临时房间、SQLite、历史目录和模拟模型。未使用真实账号、生产数据、8086 服务或真实模型。跨账号多端联机、移动端交互与真实模型流转留给独立验收。
- 浏览器测试依赖构建产物和可用的 Chromium 系浏览器，缺少时会明确跳过。本机此次已执行，无跳过。

### 返修文件 · 15 个

下列为本轮手改文件，仅新增 `tests/tools/human_kp_ui.html`。保留审查人原始 REVIEW.md 和工作区内其他并行改动。构建重写的模板和 159 个 dist 文件见文末清单，路径按本轮结果更新。

- `backend/trpg_server/keeper.py`
- `backend/trpg_server/room_magic.py`
- `backend/trpg_server/room_rules.py`
- `backend/trpg_server/routes/rooms_kp.py`
- `backend/trpg_server/routes/rooms_messages.py`
- `backend/trpg_server/scenario_store.py`
- `backend/trpg_server/turn_resume.py`
- `data/plugins/investigator-book/entry.py`
- `data/plugins/investigator-book/ui/book.js`
- `frontend/src/app/chat.ts`
- `frontend/src/app/rooms.ts`
- `tests/test_human_kp_p1.py`
- `tests/tools/human_kp_ui.html`
- `docs/human-kp-p1/SPEC.md`
- `docs/human-kp-p1/TASKS.md`

## 初次交付工作项

- [x] 沿用现有调查员手册、图谱运行时、物品、检定、道具工坊、时钟和幕间机制。保留本地既有定制，未迁移真实数据。
- [x] 主持模式、主副席位、审批、转移、撤副、退出、离房与踢出递补。建房可直接任职。manual 在真人主持期间仍禁用 AI。
- [x] 统一权限与玩家视角。房主、房管身份独立于席位。地图 GM、迷雾、道具、暗投日志、插件权限、幕间、团录及回档均纳入检查。
- [x] 聊天三态、AI 入口拦截、公开历史游标、AI 延迟补发校验、联合行动和阅读等待、挂起与查看标记。
- [x] 守密人手册四页与四路发放，含自由房手动状态、时钟结算、指定发放、暗投失败空正文、收件人通知和 KP 定向通知。
- [x] 成员席位条、建房勾选框、桌面宽屏与手机抽屉。切换身份时清空 KP 内存及视图。
- [x] 前端类型检查、构建与插件脚本检查。隔离后端综合测试及扩展回归。
- [x] Antigravity 完成第一轮独立审查，问题与证据见 REVIEW.md。
- [ ] Antigravity 复审返修项，执行真实浏览器多端测试并记录验收结论。

## 初次交付已自测范围

所有自动化用例通过项目虚拟环境调用，以 pytest 临时目录及测试客户端隔离房间、历史和手册。未连接或干预 8086、veil.pid，未操作真实房间、账号和个人手册数据库。

|操作|真实结果摘要|
|---|---|
|npm run typecheck|退出 0。prepare:frontend、tsc --noEmit、tsc --project tsconfig.react.json --noEmit 全部通过|
|npm run build:frontend|退出 0。Packed 128 classic scripts into 4 startup files and 3 optional themes。已在 dist 中核对 keeperVoice|
|node --check data/plugins/investigator-book/ui/book.js|退出 0|
|node --check data/plugins/veil-map/ui/map.js|退出 0|
|临时目录中的 jsdom 检查脚本|PASS 4 keeper tabs, wide mode, NPC voice, account header, no local storage, step-down purge|
|.venv/bin/pytest -q --tb=short tests/test_human_kp_p1.py|12 passed, 5 warnings in 1.93s|
|下列 21 个既有测试文件|358 passed, 5 warnings in 61.81s|
|最终合并运行 22 个文件|370 passed, 5 warnings in 66.39s。5 条均为 SwigPyPacked、SwigPyObject、swigvarlink 类型的 DeprecationWarning|
|git diff --check|退出 0，无输出|

最终命令在项目根目录的 zsh 执行。移除末尾的 tests/test_human_kp_p1.py 即为单独扩展回归命令。

```sh
.venv/bin/pytest -q --tb=short tests/test_{handbook_inventory,private_intel,props,veil_map_plugin,rooms_routes_snapshot,joint_turns,phase3_rooms,room_interlude}.py tests/test_{room_log,room_console_routes,room_narrative_routes,room_console_archive,room_shutdown_autosave,multiplayer_teams,investigator_sheet,case_evidence,kp_reply_quotes,room_modes,plugin_ui_host}.py tests/test_{multiplayer_pace,chat_turn_pipeline}.py tests/test_human_kp_p1.py
```

### 综合用例与证据边界

|用例|核对项|
|---|---|
|test_lifecycle|申请去重、拒绝、批准、主副权限、移交、撤销、退席、挂起、留痕、地图判定、指定道具受众、联合行动关闭|
|test_handoff|冒充 KP 拒绝、AI 409、三态、历史增量与重试去重、导出排除密函与备注|
|test_manual_and_restore|无 AI 模式、手录 NPC、备忘与旗标、时钟、移动、密函、节点外发裁剪、回档保席位与密函分支隔离|
|test_graph_and_deliveries|四页投影、线索与物件、道具、物品增减、HP / SAN 和伤势、暗投成功与失败、收件隔离、账本|
|test_kick_and_leave|移除待审成员、主 KP 离房递补、被踢后恢复 AI|
|test_create_with_seat_and_no_card|freeform、manual 两个无卡建房用例|
|test_stale_save_and_primary_permissions|延迟旧存盘不能复活席位，主 KP 手动结局与幕间就绪|
|test_graph_controls_and_sightings|目击、NPC 公开称呼、幕后备注隔离、移动、时钟旗标、控制台、插件代理下真实地图读权限|
|test_private_delivery_only_invalidates_recipient_and_seats|截获 Socket.IO 事件核对申请、密函、物品和 SAN 发送范围|
|test_trigger_and_clock_settlements|可公开触发资料与 KP 专属资料分离，三档推进调用毒剂、世界日程及疯狂结算钩子|
|test_cache_and_account_guards|宿主真实插件代理下的登录、缺头、错号、拒绝响应禁缓存和跨角色操作限制|

原回归中的 3 个旧引用用例曾假定普通成员可直接提交 type=kp。按 V1.7 更新了断言，保留联合行动顺序与原文校验，并增加拒绝冒用、篡改、重放和私密答复发布的检查。普通成员只能请求服务器发布匹配的 AI 结果。路由快照新增七个席位 API。所有测试通过后重新合并运行。

## 已知限制与待独立实测

- 虚拟环境原缺少 pytest。仅在项目 .venv 内执行 `.venv/bin/python -m pip install pytest` 和 `.venv/bin/python -m pip install pytest-timeout==2.4.0`，安装 pytest 9.2.0、pytest-timeout 2.4.0 及依赖。jsdom 安装在项目外临时目录。未改包清单。
- 在 data/plugins/enabled.json 原有清单中加入 investigator-book，因宿主代理不执行插件蓝图响应钩子，守密人入口按请求设置禁缓存头。自测使用新建测试应用。运行中的服务未重载，线上实例的插件状态未确认。
- 暗投测试固定骰子随机数，检定及投递走实际代码。时间推进验证了结算调用，未对所有毒药和疯狂组合逐例验证。AI 测试使用隔离存储及模拟模型，未消费真实模型配额。
- 待验收桌面与手机布局、多浏览器同时审批与身份切换、断线重连、地图遮罩即时刷新、密函未读红点、道具工坊 AI 起草及脱敏、实际 AI 接棒叙事。jsdom 只验证模拟 DOM 交互。
- 回档范围为节点消息和可用的 state.json 快照。历史节点缺少状态时保留当前状态。密函靠分支隔离，道具库、AI 对话与成员卡不做整体历史回滚。
- Phase 2 至 4 仅保留扩展约定，未实施私密参谋、纸条、推骰桌、战斗轮控制、手点 AI、异步建议、氛围联动或蜕变动画。

## 初次交付文件清单

以下按相对项目根目录路径列出，不将既有未提交文件整批算入。文档目录、自动模板和 dist 被当前 Git 忽略，需直接读取本机文件。构建清单表示此次命令写出的文件，并不意味着每个文件的字节均有变化。虚拟环境和缓存不属于源码交付。

### 新增 · 6 个文件

- `backend/trpg_server/keeper.py`
- `backend/trpg_server/room_kp.py`
- `backend/trpg_server/routes/rooms_kp.py`
- `docs/human-kp-p1/SPEC.md`
- `docs/human-kp-p1/TASKS.md`
- `tests/test_human_kp_p1.py`

### 修改 · 43 个文件

- `backend/trpg_server/agents/scene_travel.py`
- `backend/trpg_server/agents/turn_pipeline.py`
- `backend/trpg_server/props/policy.py`
- `backend/trpg_server/room_interlude.py`
- `backend/trpg_server/room_log/jobs.py`
- `backend/trpg_server/room_log/model.py`
- `backend/trpg_server/room_ops/access.py`
- `backend/trpg_server/room_ops/autosave.py`
- `backend/trpg_server/room_ops/cards.py`
- `backend/trpg_server/room_ops/joint_turns.py`
- `backend/trpg_server/room_ops/reading.py`
- `backend/trpg_server/room_ops/teams.py`
- `backend/trpg_server/room_ops/views.py`
- `backend/trpg_server/room_ops/visibility.py`
- `backend/trpg_server/room_rules.py`
- `backend/trpg_server/routes/plugin_ui.py`
- `backend/trpg_server/routes/props.py`
- `backend/trpg_server/routes/room_console.py`
- `backend/trpg_server/routes/room_log.py`
- `backend/trpg_server/routes/room_narrative.py`
- `backend/trpg_server/routes/rooms.py`
- `backend/trpg_server/routes/rooms_interlude.py`
- `backend/trpg_server/routes/rooms_lifecycle.py`
- `backend/trpg_server/routes/rooms_members.py`
- `backend/trpg_server/routes/rooms_messages.py`
- `backend/trpg_server/socket_events.py`
- `backend/trpg_server/turn_resume.py`
- `data/plugins/enabled.json`
- `data/plugins/investigator-book/entry.py`
- `data/plugins/investigator-book/ui/book.css`
- `data/plugins/investigator-book/ui/book.js`
- `data/plugins/veil-map/entry.py`
- `data/plugins/veil-map/ui/map.js`
- `frontend/src/app/chat.ts`
- `frontend/src/app/props/prop-card.ts`
- `frontend/src/app/props/prop-library.ts`
- `frontend/src/app/rooms.ts`
- `frontend/src/index/fragments/03-room-tools-auth-settings.html`
- `frontend/src/react/home/HomeChat.tsx`
- `frontend/src/styles/01-foundation-chat.css`
- `frontend/src/types/room.d.ts`
- `tests/test_kp_reply_quotes.py`
- `tests/test_rooms_routes_snapshot.py`

### 本轮构建重写 · 160 个文件

<details><summary>自动模板和 dist 完整路径</summary>

- `frontend/src/app/generated/templates.ts`
- `dist/public/apple-touch-icon.png`
- `dist/public/assets/brand/apple-touch-icon.png`
- `dist/public/assets/brand/favicon.ico`
- `dist/public/assets/brand/icon-128.png`
- `dist/public/assets/brand/icon-16.png`
- `dist/public/assets/brand/icon-16.svg`
- `dist/public/assets/brand/icon-256.png`
- `dist/public/assets/brand/icon-32.png`
- `dist/public/assets/brand/icon-48.png`
- `dist/public/assets/brand/icon-512.png`
- `dist/public/assets/brand/icon-64.png`
- `dist/public/assets/brand/icon-maskable-512.png`
- `dist/public/assets/brand/icon-maskable.svg`
- `dist/public/assets/brand/icon-mono-256.png`
- `dist/public/assets/brand/icon-mono.svg`
- `dist/public/assets/brand/icon-simple.svg`
- `dist/public/assets/brand/icon.svg`
- `dist/public/data/tools/check-tool-registry.js`
- `dist/public/data/tools/checkTool.js`
- `dist/public/data/tools/diceTool.js`
- `dist/public/data/tools/toolManager.js`
- `dist/public/favicon.ico`
- `dist/public/index.html`
- `dist/public/js/api-client.js`
- `dist/public/js/appPlugins.js`
- `dist/public/js/auth/api.js`
- `dist/public/js/auth/floating-field.js`
- `dist/public/js/auth/index.js`
- `dist/public/js/auth/login-view.js`
- `dist/public/js/auth/profile-dialog.js`
- `dist/public/js/auth/profile-favorites.js`
- `dist/public/js/auth/register-view.js`
- `dist/public/js/auth/state.js`
- `dist/public/js/auth/user-card.js`
- `dist/public/js/avatar-utils.js`
- `dist/public/js/bgm.js`
- `dist/public/js/boot/abyss.aa0dfdf4435ef202.js`
- `dist/public/js/boot/chat.5c7ef8c71782e95e.js`
- `dist/public/js/boot/core.e39c55b05574c38a.js`
- `dist/public/js/boot/cyber.f4ca4caf83f6f9ea.js`
- `dist/public/js/boot/main.587eed4215e67581.css`
- `dist/public/js/boot/rooms.65064fcabff8ac06.js`
- `dist/public/js/boot/shell.2a524c3b9e53e940.js`
- `dist/public/js/boot/tome.4ed4d9f0b81b20a0.js`
- `dist/public/js/character-sheet-registry.js`
- `dist/public/js/character-sheet.js`
- `dist/public/js/chat.js`
- `dist/public/js/combat.js`
- `dist/public/js/config/AIPlatformManager.js`
- `dist/public/js/config/ConfigManager.js`
- `dist/public/js/config/TestRequestConfig.js`
- `dist/public/js/controllers/ScenarioController.js`
- `dist/public/js/cookie-consent.js`
- `dist/public/js/dialog.js`
- `dist/public/js/dice/adminDiceTextures.js`
- `dist/public/js/dice/dice3d.js`
- `dist/public/js/dice/dice3dAdapter.js`
- `dist/public/js/dice/diceAppearance.js`
- `dist/public/js/dice/diceAppearanceSettings.js`
- `dist/public/js/dice/diceDegradation.js`
- `dist/public/js/dice/diceOverlay.js`
- `dist/public/js/dice/diceSimple.js`
- `dist/public/js/dice/diceTypes.js`
- `dist/public/js/diceTable.js`
- `dist/public/js/dom-utils.js`
- `dist/public/js/fvtt-world-import.js`
- `dist/public/js/generated/templates.js`
- `dist/public/js/i18n.js`
- `dist/public/js/immersive/ambient-engine.js`
- `dist/public/js/immersive/audio-blocks.js`
- `dist/public/js/immersive/external-player.js`
- `dist/public/js/immersive/illustration.js`
- `dist/public/js/immersive/index.js`
- `dist/public/js/immersive/music-arranger.js`
- `dist/public/js/immersive/music-engine.js`
- `dist/public/js/immersive/music-theory.js`
- `dist/public/js/immersive/music-voices.js`
- `dist/public/js/immersive/player.js`
- `dist/public/js/immersive/settings.js`
- `dist/public/js/immersive/voice.js`
- `dist/public/js/latex.js`
- `dist/public/js/main.js`
- `dist/public/js/models/ScenarioModel.js`
- `dist/public/js/network.js`
- `dist/public/js/platform-ui.js`
- `dist/public/js/pluginKit.js`
- `dist/public/js/props/prop-api.js`
- `dist/public/js/props/prop-card.js`
- `dist/public/js/props/prop-editor.js`
- `dist/public/js/props/prop-library.js`
- `dist/public/js/qr.js`
- `dist/public/js/react/main.css`
- `dist/public/js/react/main.js`
- `dist/public/js/reading.js`
- `dist/public/js/room-console.js`
- `dist/public/js/room-log.js`
- `dist/public/js/room-narrative.js`
- `dist/public/js/rooms.js`
- `dist/public/js/scenario-favorites.js`
- `dist/public/js/scenario-narrative.js`
- `dist/public/js/scenario-narrative/conflict.js`
- `dist/public/js/scenario-narrative/generate.js`
- `dist/public/js/scenario-narrative/graph-edit.js`
- `dist/public/js/scenario-narrative/graph-view.js`
- `dist/public/js/scenario-narrative/history.js`
- `dist/public/js/scenario-narrative/inspector.js`
- `dist/public/js/scenario-narrative/layout.js`
- `dist/public/js/scenario-narrative/map-graph.js`
- `dist/public/js/scenario-narrative/opening.js`
- `dist/public/js/scenario-narrative/preview.js`
- `dist/public/js/scenario-narrative/shared.js`
- `dist/public/js/scenario-narrative/tree.js`
- `dist/public/js/scenario-narrative/validation.js`
- `dist/public/js/scenario-triggers.js`
- `dist/public/js/scenario.js`
- `dist/public/js/settings/about.js`
- `dist/public/js/settings/plugins.js`
- `dist/public/js/settings/settingsAssistant.js`
- `dist/public/js/setup-wizard.js`
- `dist/public/js/tabs.js`
- `dist/public/js/themes/abyss/atmosphere.js`
- `dist/public/js/themes/abyss/core.js`
- `dist/public/js/themes/abyss/environment.js`
- `dist/public/js/themes/abyss/eye.js`
- `dist/public/js/themes/abyss/fx.js`
- `dist/public/js/themes/abyss/main.js`
- `dist/public/js/themes/abyss/sigils.js`
- `dist/public/js/themes/abyss/spores.js`
- `dist/public/js/themes/abyss/tentacles.js`
- `dist/public/js/themes/contract.js`
- `dist/public/js/themes/cyber/atmosphere.js`
- `dist/public/js/themes/cyber/core.js`
- `dist/public/js/themes/cyber/fx.js`
- `dist/public/js/themes/cyber/hud.js`
- `dist/public/js/themes/cyber/main.js`
- `dist/public/js/themes/cyber/rain.js`
- `dist/public/js/themes/engine/bus.js`
- `dist/public/js/themes/engine/host.js`
- `dist/public/js/themes/engine/textures.js`
- `dist/public/js/themes/engine/types.js`
- `dist/public/js/themes/settings-ui.js`
- `dist/public/js/themes/tome/core.js`
- `dist/public/js/themes/tome/illuminations.js`
- `dist/public/js/themes/tome/main.js`
- `dist/public/js/update-prompt.js`
- `dist/public/js/vendor/qrcode.js`
- `dist/public/js/views/ScenarioView.js`
- `dist/public/js/views/scenario-helpers.js`
- `dist/public/js/views/scenario-map.js`
- `dist/public/js/views/scenario-modules.js`
- `dist/public/js/workspace.js`
- `dist/public/js/worldOverride.js`
- `dist/public/locales/en_us.json`
- `dist/public/locales/zh_cn.json`
- `dist/public/rulesets/coc7/character-sheet.js`
- `dist/public/rulesets/coc7/checkTool.js`
- `dist/public/rulesets/dnd5e/character-levelup.js`
- `dist/public/rulesets/dnd5e/character-sheet.js`
- `dist/public/rulesets/dnd5e/character-wizard.js`

</details>
