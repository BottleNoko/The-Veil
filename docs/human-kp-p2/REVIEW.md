# V1.7 · Phase 2 独立审查记录（REVIEW.md）

## 审查轮次 1（2026-12-27）

- **审查者**：Antigravity（未参与任何业务源码修改，实施与审查严格分离）
- **审查对象**：Codex 交付的 Phase 2（相对 P2 前 1,176 份源码快照，实核新增 4 份后端模块 + 2 份测试 + 2 份文档，修改 34 份源码/插件/前端/测试）
- **独立验证方式**：
  1. 逐行审阅全部 4 份新增后端模块（`keeper_copilot.py`、`keeper_actions.py`、`keeper_extensions.py`、`combat/visibility.py`）、全部 P2 纯增量 diff（后端 1,177 行、插件 706 行、前端 462 行）以及 `tests/test_human_kp_p2.py` 与 `tests/tools/human_kp_p2_ui.html`。
  2. 独立运行 `npm run typecheck`（退出 0）及 8 份核心 pytest 套件（含 1440px 桌面与 390px 移动端真实无头浏览器回归 `test_p2_keeper_browser`）：**263 passed, 5 warnings in 58.35s**。

### 审查结论
**暂不通过（发现 1 项 P1 锁顺序反转风险及 1 项 P2 广播隔离改进项）**。退回 Codex 快速清零后复验放行进入 Phase 3。

---

### P0 阻断项
- 无。

### P1 必须清零项（1 项）

1. **[P1-1] `investigator-book/entry.py` 的 `GET /book/<room>` 存在 `books.sqlite` ↔ `room_lock` 锁顺序反转**
   - **位置**：`data/plugins/investigator-book/entry.py:246-310`
   - **问题说明**：`send-kp-note`（233 行）和 `keeper_book`（343 行）均遵守「先取 `room_clock.room_lock(directory)`，再打开 `books.sqlite` 事务」的全局锁序（228 行注释亦显式强调了该顺序）。但 `book()` 的 GET 路径先进入 `with closing(database()) as db, db:` 并执行多次 SQLite 查询，再在其内部调用 `with room_clock.room_lock(directory):` 读取 `_read_room(directory)`。在高并发下（例如玩家 `GET /book/<room>` 与 KP `POST /keeper/<room>` 写入密函/标已读并发），会构成锁序反转，存在互等阻塞乃至 SQLite 锁超时风险。
   - **修复要求**：在打开 `books.sqlite` 之前先在 `room_lock(directory)` 内读取所需 `info` 快照（或把 `whisper_scope` 所需信息提前算出），确保全文件严格遵守「先 `room_lock`、后 `books.sqlite`」且读操作不在持有 SQLite 连接时请求 `room_lock`。补充并发回归验证。

### P2 顺手改进项（1 项）

1. **[P2-1] `keeper_actions._publish` 广播 `new_message` 时未附带 `room_id`**
   - **位置**：`backend/trpg_server/keeper_actions.py:25`
   - **说明**：`socket.emit("new_message", message, room=str(room_id))` 载荷中不含 `room_id`（`frontend/src/app/chat.ts:3646` 依赖 `incoming.room_id` 防止切房窗口期消息串房）。建议改为 `socket.emit("new_message", {**message, "room_id": str(room_id)}, room=str(room_id))`（与 `turn_resume.py` / `room_narrative_commands.py` 对齐）。

---

### 已确认表现优秀的方面
- 隐私与剧透边界极其严密：`sealed_message` / `public_dialogue` / `public_payload` 统一收口，参谋问答、KP 留言、玩家纸条均与聊天流、AI 公屏历史、节点预览、回档快照、普通归档与公共导出彻底隔离。
- 参谋长请求释放房间锁、并发防重与完成后复核席位/分支/归档/清除版本，且用量通过 `sources.kp_copilot` 分类入账。
- 背包转交单次原子写盘并持久化 `inventory_receipts`，并发双点与回档不重复扣减。
- 战斗面板与 Socket.IO 广播对非 KP 玩家严格脱敏（`combat/visibility.py`），撤席时清理草稿与迟到回包。

---

## 审查轮次 2（复验，2026-12-27）

- **复验对象**：Codex 返修交付
- **独立复验动作**：
  1. 核对 `data/plugins/investigator-book/entry.py:244-246`：`GET /book/<room>` 已将 `room_clock.room_lock(directory)` 内读取 `info` 快照完全前移至打开 `books.sqlite` 之前，全局锁序严格统一为「先 `room_lock`、后 SQLite」。
  2. 核对 `backend/trpg_server/keeper_actions.py:25`：`_publish` 广播 `new_message` 已改为 `{**message, "room_id": str(room_id)}` 副本，切房过滤生效。
  3. 独立重跑 `test_human_kp_p2.py`、`test_human_kp_p1.py`、`test_private_intel.py`、`test_handbook_inventory.py`（含新增 4 项并发与串房回归）：**83 passed, 5 warnings in 10.00s**。

### 复验结论
**通过（P0 = 0，P1 = 0，P2 已顺手清零）**。Phase 2 验收通过，放行进入 Phase 3。
