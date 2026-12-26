# V1.7 · 真人 KP 辅助 Phase 3 规格

Codex 实现与隔离验证，Antigravity 独立审查。范围为待确认的记账建议与沉浸控制。蜕变动画留给 Phase 4。

## 入口和权限

沿用 `/api/plugins/investigator-book/keeper/<room>`。登录会话必须与 `X-Book-User` 一致，且调用者是 `human_assisted` 当前有效的主 KP 或副 KP。所有响应均为 `private, no-store`。归档可读，写入返回 409 `room_archived`。P3 动作在关闭 AI 的房间返回 409 `ai_disabled`。玩家、未入席的房主及房管均无权代 KP 操作。

|对象|在席 KP|本房玩家|其他账号|
|---|---|---|---|
|建议与操作记录|本分支共享读写|不可见|不可见|
|配乐、环境音、配图、旁白配音|可按站点及房间设置发起|只接收房间公开结果，可自行静音或重播|不可控制|
|Token 账单与房规|须另有房间管理权限|房主、房管等原有管理身份可见|不可见|

房规沿用 `PUT /api/rooms/<room_id>/house-rules`。房主可以设置分析频率、查看费用，不因这一权限获得剧透内容。房规写入与审批共用房间锁，从最新文件合并更新。设置改变时仅通知当前 KP 刷新手册，私密通知 `keeper_changed` 只含房间 ID。

## 记账触发、数据与计费

核心房规 `kp_bookkeeper_mode` 挂在现有 AI 主持设置组，中英文枚举，默认 `manual`。手动分析在三个模式下都可用。`after_kp` 对真人旁白和 NPC 发言生效，`after_player` 对活跃玩家的普通发言生效。仅在公开发言成功落库后尝试异步执行。跳过命令、桌外、暗投、背包申请和非公开内容。自动失败不改变聊天响应。

每个房间最多一个在途请求，自动忽略重叠触发，手动返回 409 `bookkeeper_busy`。锁内获取本轮快照，锁外调用现有无工具对话平台。只取近期公开发言、场景与 KP 备注、世界树相关节点和运行态、参团者摘要。不得输入参谋问答、私信、纸条、暗投、内部留言或旧建议。总提示不超过 18000 字。无平台 503，请求失败或 JSON 格式错误 502，不向浏览器返回上游错误。按实际调用记录 `source/task/agent_id=kp_bookkeeper`，在用量详情和提示中独立列示。返回后锁内复核房间、分支、座席版本、AI 与归档状态，过期结果不落入房间。

仅 `state.json.keeper_extensions` 保存建议，`suggestions_epoch` 取 `private_intel.branch(info)`。当前分支最多 20 张卡。每卡包含服务端生成的 `id / created_at / trigger / basis_message_id / graph / summary / status / items`。每项包含独立操作 ID、类型、目标和白名单参数、私密理由、状态和操作审计。调查员绑定在分析及批准时核对，换卡后不能替新卡结算。存档节点、普通导出、AI 公屏历史、公共消息和浏览器本地存储均不保存建议。Socket.IO 只定向告知在席 KP 刷新。

GET 快照在 `extensions` 中返回 `bookkeeper_mode`、`suggestions` 与 `ambience`。正文取至多 20 条公开对话，每条至多 400 字，对话区最多 4700 字。自动任务只读取触发消息及其之前的对话。模型参数不含工具，不自动重试。分析失败、丢弃及空结果中已经产生的用量仍计入账单。未配置平台时不发出模型请求。自动任务失败只记房间 ID 与错误码。

|POST action|请求及结果|
|---|---|
|`analyze_suggestions`|不接受用户指定目标或上下文，生成一张卡。GET 从 `extensions.suggestions` 查看|
|`apply_suggestions`|传 `suggestion_id` 与非空 `item_ids`，仅按服务端保存值执行待处理项，重复执行返回 409 `suggestion_already_handled`。检定建议单独带 `push_check: true`，只有显式推送才开骰桌|
|`dismiss_suggestion`|传 `suggestion_id`，可选非空 `item_ids`，省略时忽略整卡尚未处理的项|

模型只可返回 JSON 对象 `{"summary":"…","items":[…]}`。原始输出上限 32000 字，摘要 1 至 800 字，最多 24 项。拒绝重复字段、非标准 JSON 数值与额外根字段。每项需要 `kind` 和 1 至 400 字的 `reason`，其他参数在下表内。丢弃非法和完全重复的建议，批准时再次校验。

|kind|字段与限制|
|---|---|
|`move`|`id` 为地点、区域或结局节点。默认 `scope=party`，可带 `user_id` 单移。`scene` 仅调整主场景|
|`npc`|`id` 必须已存在，允许修改 `location / attitude / status / public_name / kp_notes`，至少一项|
|`reveal`|`id` 是线索或 `场景ID/物件ID`，可选 `user_id`，默认全房。禁止发放仅 KP 可见的线索、物件或此类场景下的物件|
|`flag`|`id` 与 `value`，值仅支持布尔、非空短文本或有限数值|
|`clock`|`id` 与 `delta`，非零整数，绝对值不超过 10|
|`hp / san / item`|`user_id` 与非零整数 `delta`，绝对值不超过 999。物品还需要 `name`，扣除时检查余量|
|`check_hint`|`user_id / skill / difficulty`，难度限 `regular / hard / extreme`，可选 `bonus_dice` 在 −2 至 2。必须能在真实调查员卡上解析，推送前不掷骰|

卡片的 `items[].id` 是服务端生成的操作 ID。模型提供的目标 ID 存在 `items[].params.id`。任何来自浏览器的替换参数均不参与结算。每项初始为 `pending`，执行或忽略时写入 `applied_by / applied_at` 或 `dismissed_by / dismissed_at` 并改为 `applied` 或 `dismissed`。有待办时卡片为 `pending`，处理完后只要执行过一项即为 `applied`，全忽略为 `dismissed`，无建议为 `empty`。

复用 `keeper.change` 与 `keeper_actions.request_check`。不将模型理由写入公屏、骰卡或角色记录。批量按卡内顺序处理，在同一房间锁内逐项回写凭据。首项条件不符返回 409，后续项遇阻则停止并返回已执行数 `applied` 和待核对数 `remaining`。重试仅处理待办项。仅变更相关调查员收到手册刷新，成员状态变化触发房间刷新。

## 沉浸动作

|POST action|行为|
|---|---|
|`ambience_music`|可选 `mood / prompt / mode`，按场景或指定氛围调用既有音乐引擎。环境音模式不替换当前配乐，尊重每位玩家的开关|
|`ambience_illustration`|可选 `prompt`，优先复用允许的缓存。只向房间推送公开场景描述和配图结果|
|`voice_message`|传本房公开 KP 消息的 `message_id`。复用语音导演及原播放协议，写回 `metadata.voice`，通知房间刷新。正文不变，私密消息不可配音|

原房间沉浸路由与手册共用控制权限。站点总开关是上限，房规只能收紧。房间状态对成员只读，按本人权限返回 `can_manage`。配图、语音长调用释放房间锁，完成后复核权限、分支、归档、内容与配置再发布。语音沿用系统端播放或本地/云端按段合成，不新建合成服务。锁序统一先房间锁再手册库，分析与沉浸操作无需打开手册库。

真人房的 `GET /api/immersive/rooms/<room_id>/state`、历史与配乐、配图控制接口核对 `X-Book-User`。手册按 `ambience.music / ambient / illustration / voice` 显示可用按钮。配乐模式 `music` 和环境音模式 `ambient` 共享氛围解析，后者只广播环境音指令并保留原配乐进度，重新进入房间时恢复。配图默认从当前场景摘要或原文取材，不取 KP 备注，可复用剧本和本房缓存。自定义提示词不写入公开元数据。玩家收到的是房间结果，配图和语音的内容本身会公开，发起前应核对剧透。

最近一条公开旁白尚未配音时，可从手册发起配音。聊天气泡还可指定一条公开 NPC 发言。服务端忽略真人聊天客户端自填的配音载荷，配音时重新读取消息正文，不接受替换文本。重复请求复用已写回结果，不重复消耗配额。房间收到 `room_messages_changed` 后刷新播放入口。系统音色由浏览器朗读，本地和云端按原有协议在重播时合成。

## 验收

- 隔离房间内验证手动、两种自动模式、关 AI、无平台、无效模型输出、并发防重、撤席与回档、权限和计费。
- 确认前世界状态不变。只执行勾选项，跨分支、重复提交、非法节点与 KP 专属物件均不能写入。检查玩家手册、消息、节点、归档、团录、AI 历史无建议内容。
- 配乐、环境音、配图、旁白分别验证站点与房规关闭、未入席房主、错号、归档、迟到响应与玩家播放。宽屏和手机端验证勾选、推骰、忽略、氛围操作、撤席清理。外部服务使用测试替身。
