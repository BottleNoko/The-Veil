# V1.7 · 真人 KP 辅助 Phase 3 独立审查报告

- **审查方**：Antigravity（独立审查，未修改业务源码）
- **实施方**：Codex
- **审查日期**：2026-12-27
- **审查基准**：对比 `pre_p3_manifest.json` 逐文件精确增量（新增 4 个源码/测试文件 + 2 份文档，修改 22 个源码文件，更新 `dist/` 构建产物）

## 结论：通过（P0 = 0，P1 = 0，P2 = 1 留待办）

Phase 3 的 AI 异步世界树/状态记账建议卡（`kp_bookkeeper`）与沉浸氛围/配音控制（`keeper_ambience`）均符合 [SPEC.md](SPEC.md) 规格与研发军规 V1.7。无阻断性或高优先级缺陷，可进入 Phase 4（紫焰密文蜕变动画）。

## 逐项代码与架构复核

1. **记账建议安全与隔离（`keeper_bookkeeper.py`、`room_kp.py`、`room_ops/visibility.py`）**
   - 模型调用全程在 `room_lock` 锁外执行，禁用工具且 `max_retries=0`，仅输入裁剪后的公开对话（上限 20 条 / 4700 字）、场景与 KP 备注、世界树节点与参团者摘要（总上限 18000 字）；排除私密纸条、密函、内部备忘、暗投、桌外与斜杠命令。
   - 严格 JSON 解析拒绝重复键、NaN/Infinity、超长响应（>32000 字）与超量条目（>24 项），逐项按白名单类型与字段重新校验；`reveal` 阻断 `kp_only` 线索/物件/场景；`check_hint` 经 `check_service.prepare_percentile` 校验真实角色卡且必须显式 `push_check=true` 单条推送。
   - 建议仅存 `state.json.keeper_extensions`（按 `suggestions_epoch` 绑定分支、保留上限 20 卡），不进入消息、存档节点、团录、AI 历史、归档文件或玩家手册；客户端通过 `localStorage` 隔离验证无私密残留。
   - 并发防重使用进程内 `_RUNNING` + macOS/Linux `fcntl.flock`（`.kp_bookkeeper.lock`），锁内复核分支/座席/换卡/归档/AI 状态后落盘；批准结算（`settle`）按项提交持久凭据，遇阻保留已执行项并返回 `applied/remaining`。
   - 计量独立记录 `source=task=agent_id="kp_bookkeeper"`，在房规/详情弹窗中与 `kp_copilot` 分列展示，未入席房主仅可见用量与房规而无剧透。
2. **沉浸氛围与旁白配音（`keeper_ambience.py`、`routes/immersive.py`、`routes/voice.py`、`voice/director.py`、`immersive/{illustration,music,service}.py`）**
   - 统一手册动作与直调沉浸路由权限：真人主持模式均校验 `X-Book-User == session["user_id"]` 及有效 KP 席位，归档返回 409 `room_archived`，关闭 AI 返回 409 `ai_disabled`。站点总开关为上限，房规只能收紧。
   - `mode="ambient"` 单独写入 `ambient_plan` 并广播 `kind="ambient"`，不破坏当前配乐进度，重连经 `/state` 恢复；常规切曲时清除 `ambient_plan`。
   - 场景配图默认取材公开场景摘要/原文（不含 `kp_notes`），自定义提示词与上游异常不进入公开元数据、日志或广播（降级统一错误码 `illustration_fallback`）；延迟写库经 `deferred_writes` + `commit_guard` 锁内二次复核后才落盘和广播。
   - 旁白配音服务端剥离聊天提交自带的 `voice/voice_segments`，仅允许公开真人 KP 发言配音；`prepare_voice(..., defer_quota=True)` 锁外完成，锁内复核原文未变、并发去重并原子扣减小时配额后写回消息，复用原播放与签名合成链路。
3. **房规与前端交互（`routes/rooms_house_rules.py`、`routes/rooms_messages.py`、`book.js`、`chat.ts`、`rooms.ts`、`immersive/{index,illustration}.ts`）**
   - `PUT /api/rooms/<id>/house-rules` 改为 `room_lock` 内重读最新 `info.json` 合并写回，归档房间拒绝修改 `kp_bookkeeper_mode`，变更仅定向推送 `keeper_changed`。
   - `rooms_messages.py` 在真人模式下拦截根级私密标记、自动给在席 KP 的玩家发言标 `ooc=True`，自动分析失败吞错不阻塞公屏聊天。
   - `book.js` 默认全不勾选、刷新保留勾选、`check_hint` 独立推送按钮、撤席立即清屏并忽略迟到响应；`chat.ts` 挂接公开 KP 气泡「配音」入口并在 `kp_changed` 时即时隐藏和刷新沉浸状态。

## 发现与分级

- **P0**：无。
- **P1**：无。
- **P2（留待办，不阻断）**：
  - `backend/trpg_server/routes/immersive.py:88-92` 的 `@bp.after_request`（`room_cache_policy`）对所有含 `room_id` 参数的路由统一写 `Cache-Control: private, no-store`，覆盖了 `get_external_music_audio`（第 515、579 行）原本设置的 `private, max-age=600`。安全性无风险（更保守），但会导致外链音乐代理音频无法在浏览器侧短时缓存。后续如优化外链音频流量，可排除 `get_external_music_audio` 端点。

## 独立实测证据

以下均由 Antigravity 独立执行（全部使用隔离临时目录，未触及真实数据、未操作 8086 端口或 `veil.pid`）：

| 验证项 | 性质 | 命令 / 范围 | 结果 |
| --- | --- | --- | --- |
| 前端类型检查 | 独立实测 | `npm run typecheck` | 退出 0（普通 TS 与 React 均通过） |
| 插件语法与空白检查 | 独立实测 | `node --check data/plugins/investigator-book/ui/book.js && git diff --check` | 退出 0 |
| 核心回归 + 浏览器双尺寸 | 独立实测 | `pytest tests/test_human_kp_p{3,2,1}.py tests/test_room_house_rules.py tests/test_house_rules_namespace.py tests/test_room_usage.py tests/test_usage_report.py` | **191 passed**, 5 SWIG warnings（44.56s，含 1440×940 与 390×940 无头 Edge） |
| 沉浸/语音/外链既有回归 | 独立实测 | `pytest tests/test_immersive*.py tests/test_voice*.py tests/test_external_music.py tests/test_room_house_rules.py tests/test_house_rules_namespace.py` | **197 passed**, 5 SWIG warnings |
| 独立对抗探针（`verify_p3_probes.py`） | 独立实测 | 单批同玩家 HP+SAN+增减道具连写、无图谱房间完整记账流、双 KP 并发配音仅扣一次配额、`/api/immersive/config?room_id=` 非成员 403 与 `Cache-Control: private, no-store` | **4 passed**, 5 SWIG warnings（0.77s） |

## 仍需人工 / 实网验收范围

- 真实模型平台下的记账建议准确率、Token 计费账单、真实生图与云端/本地 TTS 音质与延迟。
- 双账号真实浏览器 Socket.IO 同步、浏览器自动播放解锁策略及真机移动端触摸体验。
