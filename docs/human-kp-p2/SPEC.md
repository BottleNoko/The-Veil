# The Veil V1.7 · Phase 2 真人主持辅助

本期扩展 Phase 1 的守密人手册和当前房间的骰桌、战斗面板、道具工坊。自动世界树建议、氛围联动、手册蜕变动画均不启用。

## 权限与存储

|身份|查看与处理|
|---|---|
|真人房活跃主 KP、副 KP|访问同一守密人视图。可提问、清除参谋记录、发送共享留言、删除自己的留言、阅纸条、点名、审批背包、控场及请求 AI 玩家行动|
|活跃非 KP 调查员|使用本人当前角色递纸条与查已读，在自己的回合行动或完成指定投掷。房主、站点管理员无席时也按此范围|
|未绑定、挂起、离房、旁观|不能递纸条、点名或代打。已归档只保留有权限的读取|

手册沿用登录会话、写入 CSRF、X-Book-User 一致校验和 Cache-Control private, no-store。房间锁内重读并核对权限和分支。无权限 403，已归档写操作 409 room_archived。AI 关闭时只有参谋和手点 AI 玩家返回 409 ai_disabled。无对话平台返回 503。长耗时模型调用释放房间锁，在写回前重新检查席位、房间和分支。

- state.json 的 keeper_extensions 私有区保存 advisor、notes、handled_bag_requests。敏感内容不写聊天、公开 AI 历史、个人 books、节点预览和归档。对话按当前剧本与分支隔离。留言保留最近 200 条，含 id、author_id、author_name、text、created_at。
- investigator-books/books.sqlite 的 kp_whispers 独立表按 room、epoch、uid、card 隔离，包含发件人、正文、时间和已读态。epoch 沿用 private_intel.branch。切账号、切房、回档、失去席位时丢弃过期响应并清除相应内存。
- 通过 user 频道发送 keeper_changed 给在席 KP，已读变化只给发件人补发 book_changed。载荷仅用于失效刷新。公开结果只包括显式发出的消息、战斗公共摘要、检定结果、背包裁定回执与被点名的 AI 玩家发言。

## API

GET /api/plugins/investigator-book/keeper/{room} 返回原有四页及 extensions。POST 同路径按 action 分派。

|动作|参数和效果|
|---|---|
|advisor、clear_advisor|question 为 1 至 2000 字，按需传 rules。只返回建议草稿，可清除共享历史。同一房间、同一 KP 并发提问返回 409。按 kp_copilot 单列用量|
|note、delete_note|text 为 1 至 2000 字，删除传 id，仅作者可删|
|read_whisper|按 id 和分支标记已读。回复复用 Phase 1 的 intel 表单|
|request_check|user_id、skill、difficulty、bonus_dice、reason。CoC7 普通、困难或极难，奖惩骰 -2 至 2。显式推送不受自动投掷偏好影响，玩家在骰桌或 /roll 完成|
|combat_start、combat_add|player_ids 与 npcs，追加时传 npc。NPC 指定公开名、HP、DEX 和战斗技能|
|combat_act、combat_next、combat_end|当前 NPC 执行 move，可选 target、weapon、maneuver。复用既有战斗规则，KP 可推进回合或结束战斗|
|bag_approve、bag_reject|message_id 标识真实申请。锁内核验卡、库存及收件人。使用不扣量，消耗扣量，转交保留属性并一次写入双方。重复处理返回 409|

调查员使用 POST /api/plugins/investigator-book/book/{room}?card={card}，传 op=send-kp-note 和 body（1 至 2000 字）。独立于个人笔记版本。GET 仅返回本人当前角色和分支的 whispers。

手点 AI 玩家沿用 POST /api/rooms/{room}/members/{uid}/ai-act。真人模式只有主副 KP 主动点击才发起，不自动串行唤起其他 AI 玩家。战斗 GET 和 POST 沿用 /combat 与 /combat/action，普通玩家只看脱敏摘要。

## 验收

1. 同时使用房主、主副 KP 与两个调查员验证读写、禁缓存、归档、撤席、回档和跨账号隔离。
2. 参谋裁剪长文本，按需查规则，核对账单和无平台、禁用、并发、过期回包。检查纸条和留言不会出现在公共通道。
3. 在两种投掷开关下完成点名，验证战斗行动、玩家视图、背包防重和转交。手动点名 AI 玩家，不向公共历史重复写入。
4. 浏览器核验新增页签、只填草稿、纸条、骰桌和战斗控制。真实多端与真实模型由 Antigravity 独立验收。

## 数据契约与边界

### 私密手册

- `GET /api/plugins/investigator-book/keeper/{room}` 返回 `extensions`。其中 `ai_enabled`、`archived` 是布尔值，`combat` 为在战摘要或 null，其余为 `advisor`、`notes`、`whispers` 和 `bag_requests` 数组。真人房有主副席位才能访问。归档后仍可读。POST 成功返回 `{"ok":true}`，点名检定额外返回 `request_id`。客户端再取新快照。
- `state.json → keeper_extensions` 由房间锁内的局部读改写维护。每条问答与留言共用 `id, author_id, author_name, created_at`。问答正文为 `question, answer`，保留本分支最近 40 组，回答最多 10000 字。留言正文为 `text`，每条 1 至 2000 字，房间级共享，回档时保留当前讨论。清空问答会换掉 `advisor_generation`，不删除留言。
- `kp_whispers` 以随机 id 为主键，索引 `(room, epoch, uid, card)`。另存 `sender, body, created, seen_by_kp`。角色绑定沿用密函的卡标识，分支按剧本、版本和 `dialogue_epoch` 计算。KP 标记已读后全体 KP 共用已读状态。调查员 GET 的每条记录只含 `id, body, created, seen_by_kp`。换卡或离场后，KP 仍可读本分支来信，`can_reply` 置为假。回复沿用 `intel`，传入原纸条的 `recipient_card`，提交前再次核对绑定。
- `keeper_changed` 和 `book_changed` 只发送 `room_id`。敏感界面用登录账号、房间与分支区分，请求设置 no-store。撤席先清空再拉房间详情，丢弃迟到的手册、战斗面板和工坊响应。玩家「笔记」顶部的递纸条表单不写个人草稿。问答不会自动发消息、发信或调用工坊生成。工坊线索最多 800 字，超长先确认截取。
- 手动节点和自动节点都不复制 `keeper_extensions`。恢复时保留当前私有区，按新分支隐藏历史纸条和旧问答。公共 AI 上下文、聊天、归档与团录无此私有区。即使导入的旧消息误带手册保密字段，也会被聊天和团录过滤。

### 参谋与用量

模型使用现有 KP 平台及已启用的对话模型。一次请求只有 system 与 user 两段，无工具调用。系统消息包含场景原文及 KP 备注、自由房备忘、分队与位置、在场 NPC、已知及未知线索、旗标、时钟，按字段限长。最多取最近 20 条公开 player / kp 对话，每条正文最多 320 字，对话合计最多 3500 字。有限收件人、私密标记、暗投、留言、纸条和私有密函均排除。按需传 `rules=true` 检索 CoC7 最多 3 条、1500 字。允许带最近 3 组同分支私密问答。问题与系统上下文合计最多 18000 字。

模型请求不持有房间锁。同进程同房间同提问者最多 1 个在途请求，另一个在席 KP 可以同时编辑。完成后核对房间、分支、席位修订号、是否归档、AI 开关和问答清除版本，过期回答丢弃。已经发生的调用仍记用量。按平台实际回传统计 prompt、completion 和 total tokens。没有 total 时用前两项相加。日志仅记录调用元数据，房主可在用量详情核对 `sources.kp_copilot` 的次数与各类 token。

### 公开操作

- 点名要求 CoC7、当前在场、非托管的调查员。按卡值和难度生成真实投掷计划。无论 `player_dice_roll` 如何，明确点名都进入同一玩家骰桌。每个房间同时 1 个待投，采用现有超时规则，单次点名不重投。可由玩家使用按钮、`/roll`、物理骰面或由 KP 强制结算。公开理由最多 200 字。实际结算时核对席位、分支、归档状态和目标卡，成功结算才发公开骰卡。
- 战斗遵循当前规则引擎。开战传不为空的参团 user_id 数组及 1 至 30 个 NPC。NPC 传 `name, hp, dex, skills`，可带 `weapons`。必须为公开称呼，HP 为 1 至 999，DEX 为 0 至 999，技能为 0 至 100。行动可选 `attack, shoot, maneuver, delay, skip, skip_next`。最后一项只使下一回合跳过一次。手册带上 `id, round, turn` 防止多个 KP 在旧面板上重复推进。NPC 由服务端代投。调查员仍使用原有个人回合和骰桌。玩家 HTTP 与 Socket.IO 中，敌方只显示称呼、阵营、状态和是否为玩家，隐藏 HP、DEX、武器、备注与详细结算日志。
- 背包识别最近 200 条消息内符合现有手册格式的公开调查员申请。申请时用 `bag_bindings` 记录发件和收件角色卡。批准时核对有效成员、库存、目标卡、同名物品属性及容量，复用现有物品增减与归档待写回队列。双方库存和 `inventory_receipts` 通过一次原子替换落盘，锁内再登记 `handled_bag_requests`。双击、两个 KP 并发批准、重放相同 nonce 和回档不会重复扣除。批准与驳回都会发公开裁定，`reason` 最多 200 字。
- 真人房手点 AI 玩家需要匹配的 `X-Book-User` 和当前席位。只使用该角色卡与公开上下文，不传手册内容或任意客户端提示。返回时再次核验分支、席位、卡和托管状态。公开动作留在消息流，之后交还 AI 主持时由原有游标同步。

### 常见拒绝

|状态|示例|处理|
|---|---|---|
|400|invalid_action|校验正文、技能、难度、目标或战斗参数|
|401 / 403|未登录、账号头不一致、无有效席位、非本人留言|不返回私密数据|
|404|whisper_missing、note_missing|记录已不在当前范围|
|409|room_archived、ai_disabled、advisor_busy、advisor_stale|只读、AI 关闭、重复提问或过期回答|
|409|roll_pending、resolve_failed、combat_changed、stale_ai_turn|已有检定或回合状态变化，刷新后核对|
|409|bag_not_pending、bag_conflict、bag_binding_changed、whisper_card_changed|不重复结算，换卡时重新确认|
|502 / 503|advisor_failed、advisor_unavailable|模型失败或无可用平台，返回可读说明，不把供应商回包写入手册|
