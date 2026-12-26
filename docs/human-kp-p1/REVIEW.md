# V1.7 · Phase 1 独立审查记录（REVIEW.md）

## 审查轮次 1（2026-12-27）

- **审查者**：Antigravity（未参与 P1 任何业务源码修改，实施与审查严格分离）
- **审查对象**：Codex 交付的 Phase 1（相对开发前 1,170 份源码快照，实核新增 4 份代码/测试 + 2 份文档，修改 43 份源码/配置/测试）
- **独立验证方式**：
  1. 逐文件审阅 P1 纯增量 diff（后端 1,435 行、插件 550 行、前端 412 行、测试 74 行）及全部新增模块（`room_kp.py`、`keeper.py`、`routes/rooms_kp.py`、`tests/test_human_kp_p1.py`）。
  2. 独立运行 `npm run typecheck` 与 14 份隔离 pytest 套件（`test_human_kp_p1.py` 及 13 份核心回归）：**333 passed, 5 warnings (57.47s)**。
  3. 编写并运行独立隔离复现脚本（不碰真实数据与 8086 服务），逐项实证下述 5 项 P1 问题。

### 审查结论
**不通过（存在 5 项已实证 P1 缺陷）**。退回 Codex 修复并补回归测试后复验。

---

### P0 阻断项
- 无。

### P1 必须清零项（5 项，均已独立实测复现）

1. **[P1-1] 白名单普通玩家在 `ai` 模式下使用「世界意志（World Override）」持久化 KP 回复时返回 403 回归**
   - **位置**：`frontend/src/app/chat.ts:1071,1152`、`backend/trpg_server/turn_resume.py:246`、`backend/trpg_server/routes/rooms_messages.py:110`
   - **现象与复现**：`chat.ts` 对 `worldOverride` 关闭了 `defer_narration` 并在持久化阶段直接以 `type="kp"` 提交 `/api/rooms/<id>/messages`；`routes/rooms_messages.py:110` 统一收紧 `type="kp"` 仅允许 `is_room_kp` 发送。对于在 `house_rules.world_override_user_ids` 白名单中的普通成员，执行世界意志后提交 `type="kp"` 返回 `403 Permission denied`（实测 `PROBE1_WORLD_OVERRIDE_PERSIST_KP_STATUS: 403`）。
   - **修复要求**：让合法通过 `world_override_allowed` 校验的世界意志回合也走服务端 `pending_narration` / `ai_reply` 托管发布路径（同时注意 `chat.ts:1071` 需覆盖队列中的 `requestMessages.some(m => m.worldOverride)`），不要求白名单普通玩家直接伪造 `type="kp"`。

2. **[P1-2] 已归档房间未禁止 KP 席位变更与守密人手册写操作**
   - **位置**：`backend/trpg_server/routes/rooms_kp.py`、`data/plugins/investigator-book/entry.py:keeper_book`
   - **现象与复现**：`routes/rooms_kp.py` 全部 7 个写接口均未校验 `info.get("archived")`，`entry.py:keeper_book` 的 `POST` 分支也未校验 `info.get("archived")`。独立实测对已归档房间调用 `kp/release-to-ai`、`kp/claim` 以及 `keeper/<room>` 调整玩家 HP 均返回 `200 OK` 并改写落盘数据（`PROBE2A/2B/2C` 均返回 `200`）。
   - **修复要求**：已归档房间调用 `rooms_kp.py` 写接口及 `POST /keeper/<room>` 一律返回 `409`（含明确错误码如 `room_archived`），不得修改 `info.json`、`state.json`、`books.sqlite` 或触发 `sync_history`。

3. **[P1-3] 旧版场景触发器（legacy trigger）的 `kp_only` 剧透防护失效，可被公开发放到聊天流**
   - **位置**：`backend/trpg_server/scenario_store.py:944-985`、`backend/trpg_server/routes/rooms_messages.py:378`、`data/plugins/investigator-book/ui/book.js:749`
   - **现象与复现**：`iter_scenario_trigger_catalog()` 未透传触发器的 `visibility` 字段（实测 `PROBE3A` 返回项不含 `visibility`），导致前端 `book.js:749` 的 `t.visibility !== 'kp_only'` 过滤完全失效；同时 `POST /api/rooms/<id>/triggers` 对非 `new_trigger` 的旧版触发器直接调用 `build_trigger_message()` 而未拦截 `visibility == "kp_only"`，实测返回 `201` 并将「绝密剧透内容」公开发入房间消息（`PROBE3B: 201 绝密剧透内容`）。
   - **修复要求**：① `iter_scenario_trigger_catalog` 透传 `visibility`（默认保留原值）；② `routes/rooms_messages.py` 在 `human_assisted`（或统一对公开发放路径）对 `visibility == "kp_only"` 的旧版触发器同样拒绝发放（返回 `409 visibility_denied`），不写入公共聊天流。

4. **[P1-4] 任一 KP 席位变动时，`trpg:kp_changed` 无条件清空并隐藏所有仍在席 KP 的守密人手册**
   - **位置**：`backend/trpg_server/routes/rooms_kp.py:86`、`data/plugins/investigator-book/ui/book.js:804`、`frontend/src/app/chat.ts:3426`
   - **现象与复现**：批准副 KP（或副 KP 退席/新增）时，服务端向 `before + managers`（含仍在席的主 KP 与其他副 KP）发送 `kp_changed`（实测 `PROBE4` 向 `user:1` 与 `user:2` 均发出 `kp_changed`）。前端 `book.js:804` 收到 `trpg:kp_changed` 无条件执行 `clearKeeper(); root.hidden=true`，导致仍在席的主 KP/副 KP 正在打开或编辑的守密人手册被瞬间强制清空、收起并重置回默认 `npcs` 页签。
   - **修复要求**：`kp_changed` 事件携带当前有效 `active_kp_ids`（或被撤席的 `revoked_ids`），前端透传 `detail` 给 `trpg:kp_changed`；`book.js` 仅在当前用户**已不在有效席位**时立刻执行 `clearKeeper(); root.hidden=true`（仍保持撤席瞬间 fail-closed），仍在席 KP 不应被中断编辑或重置页签。

5. **[P1-5] `keeper.py` 调整 HP 绕过 `save_room_info` 并发保护，且 `action="ending"` 未广播房间成员/幕间状态刷新**
   - **位置**：`backend/trpg_server/keeper.py:216-231`、`data/plugins/investigator-book/entry.py:327-329`
   - **现象与风险**：① `keeper.py` 的 `action="hp"` 直接调用 `_write_room(directory, info)`（治疗分支在 `room_magic._apply_hp` 已经 `save_room_info` 之后又裸写一次 `_write_room`），绕过 `room_rules.save_room_info` 的 `preserve_stored_clock` / `preserve_transition` 并发合并保护；② `action="ending"` 写入 `completed_at` 和 `interlude_request` 后，服务端仅发了 `keeper_changed` 未发 `room_members_changed`，导致房内其他端（如另一位 KP 或房主页面）无法即时看到幕间提议横幅。
   - **修复要求**：① `action="hp"` 统一通过 `room_rules.save_room_info(directory, info)` 落盘（且治疗分支避免重复写盘）；② `action="ending"`（以及影响成员状态卡片展示的变更如需要）补发 `room_members_changed`（或确保幕间横幅即时同步到有权限确认的端）。

### P2 待办 / 建议顺手修（2 项）
1. **[P2-1]** `frontend/src/app/rooms.ts:openCreateRoomModal()` 未重置 `#claimKpOnCreate.checked = false`，勾选一次后下次开建房弹窗会残留勾选态。
2. **[P2-2]** `data/plugins/investigator-book/ui/book.js:766` 的玩家技能列表使用 `Object.values(c.skills||{})` 读取 `skill.name`，若部分角色卡以 `{技能名: 数值}` 字典结构存储技能，会渲染为 `undefined`。建议兼容数组与字典两种格式。

---

### 备注（未测范围记录）
- 本轮为代码与隔离后端/API 复现审查，尚未执行多账号真实浏览器与移动端交互验收（留待 P1 缺陷清零后或终轮验收时补齐）。

---

## 审查轮次 2（复验，2026-12-27）

- **复验对象**：Codex 返修交付
- **独立复验动作**：
  1. 逐行审阅全部 11 份返修文件差异（`room_magic.py`、`room_rules.py`、`scenario_store.py`、`turn_resume.py`、`routes/rooms_kp.py`、`routes/rooms_messages.py`、`keeper.py`、`entry.py`、`book.js`、`chat.ts`、`rooms.ts`）以及新增 17 项回归用例与无头浏览器测试页 `tests/tools/human_kp_ui.html`。
  2. 独立重跑第 1 轮复现脚本 `verify_p1_findings.py`：
     - `P1-1`：普通玩家伪造 `type="kp"` 仍返回 `403`；白名单玩家世界意志已切至 `defer_narration` + 一次性 `ai_reply` 托管发布（由 `test_whitelisted_world_override_publishes_only_the_pending_answer` 与浏览器脚本覆盖直接及排队路径）。
     - `P1-2`：归档房间 `kp/release-to-ai`、`kp/claim`、`POST /keeper/<room>` 均返回 `409 room_archived` 且无落盘副作用。
     - `P1-3`：`iter_scenario_trigger_catalog` 已透传 `visibility: "kp_only"`，`render_trigger_content` 与 `POST /triggers` 均阻断返回 `409 visibility_denied`。
     - `P1-4`：`kp_changed` 携带 `active_kp_ids` 与 `kp_revision`，前端透传 `detail`；仍在席 KP 保持手册打开与编辑态，撤席后立刻清屏并阻断旧快照回弹。
     - `P1-5`：`keeper.py` 调 HP 已抽出共用 `room_rules.adjust_member_hp` 并通过 `room_rules.save_room_info` 单次落盘；`action="ending"` 提交后广播 `room_members_changed`。
     - `P2-1 / P2-2`：建房弹窗已重置 `#claimKpOnCreate`，玩家技能表已兼容数组与字典两种结构。
  3. 独立执行 `npm run typecheck`（退出 0）及 8 份核心 pytest 套件（含真实无头浏览器回归 `test_keeper_browser_regressions`）：**260 passed, 5 warnings in 29.91s**。

### 复验结论
**通过（P0 = 0，P1 = 0，P2 已顺手清零）**。Phase 1 验收通过，放行进入 Phase 2。
