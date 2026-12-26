# The Veil V1.7 · Phase 3 开发与验证

2026-12-27。Codex 已完成实现与隔离自测。后续由 Antigravity 独立复验。范围和接口见 [SPEC.md](SPEC.md)。

## 进度

- [x] 核对 Phase 2 复验、现有房规渲染器、计费、房间锁、沉浸与语音协议。沿用原守密人手册和现有引擎。
- [x] 增加中英文房规枚举，默认手动。支持 KP 公开旁白、代 NPC 和活跃参团玩家发言后异步分析。过滤桌外、命令、背包申请、暗投和非公开内容。
- [x] 裁剪公开对话、场景、世界树及参团者信息，单次无工具调用。严格校验 JSON 与白名单。按房间防重，锁外请求，锁内校验分支、身份、换卡、AI 和归档状态。
- [x] 建议仅留在本分支的私有扩展中。每项可选择批准或忽略，检定单独推送。服务器读取已保存参数并复核权限、目标、库存及状态。批量重试只执行剩余项。
- [x] 参谋与记账独立计量和展示。房主可管理房规及账单，未入席不能查看建议。房规保存时锁内读取最新房间并刷新在席 KP 的手册。
- [x] 统一手册与直接沉浸路由的权限。配乐、独立环境音、场景配图和语音写回受站点及房间限制。外部调用释放房间锁，迟到结果通过复核后才发布。重复配音复用已写回的语音。
- [x] 手册加入建议卡、合并待办数和折叠式氛围操作。气泡支持配音及播放。浏览器验证桌面与手机宽度下的选择、提交、撤席清理和跨房过滤。
- [x] 后端、插件、前端类型检查、构建、差异检查和 91 文件合并回归。
- [ ] Antigravity 独立审查及真实环境验收。Phase 4 蜕变动画留给下一期。

## 自测记录

所有房间、调查员、消息、手册 SQLite、历史、图谱与配置均使用临时测试数据。浏览器使用独立临时配置目录。未操作真实房间、用户和手册目录，未操作 8086 或 `veil.pid`，未提交、推送或部署。

|检查|实测结果|
|---|---|
|`npm run typecheck`|退出 0，普通 TS 和 React 两个项目均通过|
|`npm run build:frontend`|退出 0，128 个经典脚本打包成 4 个启动文件和 3 个可选主题，`dist/` 已同步|
|`node --check data/plugins/investigator-book/ui/book.js`|退出 0|
|`git diff --check`|退出 0|
|`.venv/bin/pytest -q --tb=short tests/test_human_kp_p3.py --show-capture=no`|40 passed, 5 warnings in 7.28s，含两个浏览器尺寸。补充 25 项超限断言后复跑 40 passed, 5 warnings in 8.27s|
|核心合并回归|401 passed, 5 warnings in 49.56s|
|扩展合并回归|首轮 1455 passed, 5 warnings in 111.73s。第二轮 1455 passed, 5 warnings in 112.48s，未跳过用例|

五条警告均为 SWIG 内建类型缺少 `__module__` 的弃用提示。不同轮次包含相同用例，数量不累加。

### 已验证的边界

- 使用受控模型响应验证 18000 字限制、每卡 24 项上限的解析逻辑、字段过滤、KP 专属线索及物件拦截、无平台、格式错误、空响应、用量统计和后台异常处理。多 KP 并发审批一次只扣一笔，批量遇库存不足时保留已执行凭据，补货重试不重复扣血。批准前改为 KP 专属的目标仍会被拒绝。
- 验证手动及两种自动触发、房规更新、20 卡保留、撤席、换卡、分支回档、交还 AI、归档与关闭 AI。核对玩家手册、消息、存档节点、团录、归档和公屏历史不含建议卡、摘要及私密理由。
- 验证配乐、环境音重连、剧本和房间图像缓存、配图降级脱敏、签名语音片段由玩家请求、重复重播命中缓存、配额和延迟结果丢弃。语音云端 HTTP 使用测试替身，实际经过语音导演、票据校验和合成路由，返回 WAV 数据。未访问真实模型、图片、音频或外链音乐供应商。
- 双尺寸无头浏览器使用构建后的 JS、插件与 CSS。1440×940 和 390×940 均验证中英文房规、用量明细与气泡、默认不勾选、刷新保留选择、检定单独推送、忽略、配乐和环境音、场景图、配音与重播按钮、移动端布局、异步撤席清理和浏览器存储隔离。HTTP、Socket.IO 及声音输出使用测试替身。

### 开发中发现并复核

初次扩大断言时，客户端漏传 OOC 标记的在席 KP 玩家消息进入了公开分析上下文。已在服务端补标桌外，并禁止丢弃根级私密标志后误作公开发言。修正配图降级断言使用对外统一错误码 `illustration_fallback`，同时检查原始异常和提示词不进入日志、公开历史与广播。修复后完成两轮扩展回归。

合并回归额外加载本次临时隔离模块，把既有音画缓存和事件路径重定向到 `tmp_path`，禁止进程访问三个真实数据目录和发起对外连接。两轮均只有既有用例 `tests/test_scenario_trigger_semantics.py::test_direct_import_registers_player_material_trigger` 尝试可选识图，连接前即被拦截。单独跟踪确认来自 `scenario_supplements._apply_vision`，离线降级下该用例通过。无真实数据访问告警。

### 执行命令

在项目根目录以 zsh 执行。临时隔离模块位于本次运行的 `veil_p3_isolate.py`，未作为项目代码提交。合并测试范围如下。

```sh
.venv/bin/pytest -p no:cacheprovider -q --tb=short \
  tests/test_human_kp_p{3,2,1}.py \
  tests/test_immersive*.py \
  tests/test_voice*.py \
  tests/test_{external_music,illustration_trigger,house_rules_namespace,room_house_rules,room_log,room_cache,scenario_cache_invalidation,room_usage,usage_report,private_intel,handbook_inventory}.py \
  --show-capture=no

.venv/bin/pytest -p no:cacheprovider -q --tb=short \
  tests/test_{handbook_inventory,private_intel,props,veil_map_plugin,rooms_routes_snapshot,joint_turns,phase3_rooms,room_interlude}.py \
  tests/test_{room_log,room_console_routes,room_narrative_routes,room_console_archive,room_shutdown_autosave,multiplayer_teams,investigator_sheet,case_evidence,kp_reply_quotes,room_modes,plugin_ui_host}.py \
  tests/test_{multiplayer_pace,chat_turn_pipeline}.py \
  tests/test_human_kp_p1.py \
  tests/test_{world_override,world_override_scope,scenario_modules,scenario_trigger_runtime,scenario_trigger_semantics,scenario_import_triggers,trigger_system,coc7_batch5_magic,room_rules}.py \
  tests/test_{graph_scene_handouts,kp_handout_delivery,frontend_auth_and_submission_guards,frontend_ai_telemetry}.py \
  tests/test_{human_kp_p2,combat_golden,combat_roll_failures,combat_rules,coc7_batch4_combat_rules,dice_animation,dice_policy,dnd5e_combat,dnd5e_combat_log_chain,dnd5e_vtt_dice,kp_combat_fright,kp_roll_once,room_ai_players,room_combat_commands,room_state,room_state_concurrency,room_usage,ruleset_b1_combat_context,ruleset_d1_combat_semantics,ruleset_d2_weapon_ownership,ruleset_d3_dispatch,ruleset_f1_pending_types,ruleset_knowledge,ruleset_knowledge_routes,veil_map_combat_link}.py \
  tests/test_{chat_agent_context,coc7_audit_fixes,room_card_occupancy,room_console_commands,room_console_store,room_narrative_commands,scene_travel}.py \
  tests/test_human_kp_p3.py \
  tests/test_immersive*.py \
  tests/test_voice*.py \
  tests/test_{external_music,illustration_trigger,house_rules_namespace,room_house_rules,room_cache,scenario_cache_invalidation,usage_report,narrative_runtime,narrative_ledger,narrative_state_store,room_locking,room_scenario_switch,room_game_clock,room_owner_transfer,room_leave}.py \
  --show-capture=no
```

## 待独立验收

- 真实平台结构化输出质量、消耗与账单，真实配图、语音音色、播放延迟、外链或程序化配乐的实际听感和移动端触摸操作。
- 两个独立登录终端的 Socket.IO 同步、网络抖动、浏览器自动播放策略。自动分析按房间只允许一项在途，重叠触发会跳过，不排队。当前 macOS/Linux 进程间防重使用文件锁，其他平台退回进程内互斥。
- 批量批准逐项留痕，非整批回滚。模型建议仍需在席 KP 审核，尤其是公开发放对象、NPC 公开称呼和物品名称。

## 本轮实际变更清单

按 Phase 3 开始前的工作区内容逐文件比较，共 37 个路径。保留 Phase 1、2 和其余本地改动。构建脚本更换了聊天和房间两个带内容哈希的启动包。

|路径|本轮变动|
|---|---|
|`backend/trpg_server/immersive/illustration.py`|修改|
|`backend/trpg_server/immersive/music.py`|修改|
|`backend/trpg_server/immersive/service.py`|修改|
|`backend/trpg_server/keeper.py`|修改|
|`backend/trpg_server/keeper_ambience.py`|新增|
|`backend/trpg_server/keeper_bookkeeper.py`|新增|
|`backend/trpg_server/keeper_copilot.py`|修改|
|`backend/trpg_server/keeper_extensions.py`|修改|
|`backend/trpg_server/room_kp.py`|修改|
|`backend/trpg_server/room_ops/constants.py`|修改|
|`backend/trpg_server/room_ops/visibility.py`|修改|
|`backend/trpg_server/routes/immersive.py`|修改|
|`backend/trpg_server/routes/rooms_house_rules.py`|修改|
|`backend/trpg_server/routes/rooms_messages.py`|修改|
|`backend/trpg_server/routes/voice.py`|修改|
|`backend/trpg_server/voice/director.py`|修改|
|`data/plugins/investigator-book/entry.py`|修改|
|`data/plugins/investigator-book/ui/book.css`|修改|
|`data/plugins/investigator-book/ui/book.js`|修改|
|`dist/public/index.html`|修改|
|`dist/public/js/boot/chat.d7cd197ff4bc6e81.js`|移除旧构建包|
|`dist/public/js/boot/chat.ed41d58d6b98f313.js`|新增|
|`dist/public/js/boot/rooms.57e4e7e5c1b8b0d3.js`|新增|
|`dist/public/js/boot/rooms.9518c207a3f8f81c.js`|移除旧构建包|
|`dist/public/js/chat.js`|修改|
|`dist/public/js/immersive/illustration.js`|修改|
|`dist/public/js/immersive/index.js`|修改|
|`dist/public/js/rooms.js`|修改|
|`docs/human-kp-p3/SPEC.md`|新增|
|`docs/human-kp-p3/TASKS.md`|新增|
|`frontend/src/app/chat.ts`|修改|
|`frontend/src/app/immersive/illustration.ts`|修改|
|`frontend/src/app/immersive/index.ts`|修改|
|`frontend/src/app/rooms.ts`|修改|
|`frontend/src/types/immersive.d.ts`|修改|
|`tests/test_human_kp_p3.py`|新增|
|`tests/tools/human_kp_p3_ui.html`|新增|
