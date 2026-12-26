# The Veil V1.7 · 真人 KP 与守密人手册

Phase 1 将房间管理与主持分开。房主可组织成员、审批主持席位，也可以只做玩家。进入席位后才加载守密人手册。主持人在同一聊天区切换旁白、NPC 与桌外交流，玩家发言不自动唤起 AI。

## 1　持久化与兼容性

|位置|字段|含义与默认值|
|---|---|---|
|info.json|kp_control|ai、human_assisted 或 manual。缺省沿用 ai_kp_enabled 和原房间模式，通常为 ai|
|info.json|kp_requests|申请数组，每项含 user_id、username、requested_seat、created_at。只给审批者和申请本人|
|info.json|kp_revision|缺省 0。席位或分支转换递增。延迟保存时从磁盘保留较新的席位、申请、退房状态、游标和分支|
|info.json|ai_history_synced_message_id、kp_history_pending|最近已覆盖的消息 ID 和待同步标志。第一位真人就任时记录当时的消息尾部|
|info.json|dialogue_epoch|回档生成新值，和剧本 ID、版本共同决定密函分支|
|members[]|kp_seat、kp_since|null、primary 或 assistant。就任时间用 UTC ISO 8601，决定顺位|
|members[]|kp_suspended、has_seen_kp_view|默认 false。就任时有角色卡即挂起，保留 character_card 与 character_state。就任即留痕，离席不撤销标记|
|state.json|keeper_npcs、keeper_memo|无图谱时手动 NPC 的 ID 字典与场景备忘。图谱设定保持原样|
|state.json 的 narrative|npc_state、world_plans、party_locations、node_status、flags、clocks、revealed_clues、pc_known_clues、keeper_objects|沿用原世界树，keeper_objects 用「节点 ID/物件 ID」映射收件人 ID 数组。键缺失表示尚未发放，空数组表示全房|
|history/room-{id}-kp.json|human_message_id、role、content|真人期间的公开消息增量。以原消息 ID 去重，角色为 user 或 assistant|
|investigator-books/books.sqlite|private_intel|沿用 0.8.0。按 uid、room、card 绑定和 epoch 分支查收。turn 为独立发放 ID，seen 初始为 0|

manual 认领时进入 human_assisted，保留原 room_mode 和 ai_kp_enabled。无 AI 能力时最后一位离席恢复 manual。已有 scripted 与 freeform 不需迁移。没有图谱时世界树显示人工地点、时钟、旗标、备忘与手录 NPC，图谱专有操作不可用。

## 2　权限矩阵

下表适用于真人主持期间。room_kp.is_room_kp 只承认活跃主副席位。站点管理员亦须入房取得席位才能查看剧透。席位管理权与剧透权限独立，兼任身份按其具备的权限执行。

|身份|就任方式|审批 / 移交 / 撤副 / 交还|手册读写 / GM 地图 / 暗投 / 道具 / 旁白|标记结局 / 幕间管理|
|---|---|---|---|---|
|普通成员|申请|否|否|否|
|房管|直接认领|否|须取得席位|须为主 KP|
|房主或站点管理员|直接认领|是|须取得席位|须为主 KP|
|主 KP|已就位|是|是|是|
|副 KP|已就位|仅兼任房主或站点管理员时|是|否|

在 ai 或 manual 下保留原管理能力。守密人手册额外要求 human_assisted。个人调查员手册即使由房主管理员访问也按本人收件范围过滤。席位与挂起成员不进入编队、联合行动和阅读统计。真人接手时撤销联合等待窗口，不发起自动阅读等待。

## 3　房间 API 与事件

建房 POST `/api/rooms` 可传布尔值 claim_kp，每次打开建房弹窗默认不勾选。以下操作相对 `/api/rooms/{room_id}/kp`，均需登录及宿主写请求 CSRF 校验，在 room_lock 内重读。成功返回 data 中的 pending、kp_control、kp_seat。未登录 401，越权 403，房间不存在 404，席位已变动或不支持交还 409。已归档房间对有权限的席位变更与守密人手册 POST 返回 `409 room_archived`，不写数据、不发事件、不触发历史同步。仍允许在席者读取手册。

|方法与路径|约定|
|---|---|
|POST claim|房主、房管或站点管理员按空缺认领主或副。普通成员只登记申请，重复时去重，pending 为 true|
|POST requests/{uid}/approve 或 reject|批准时重新检查在场状态及主席空缺，拒绝仅移除申请|
|POST step-down|可传 restore_card=true 恢复参团。若暂不恢复，可再次调用解除挂起。主 KP 可传 transfer_to 指定活跃副 KP，否则按最早就任递补|
|POST transfer|transfer_to 指向活跃副 KP，原主降副|
|DELETE seats/{uid}|只允许撤副，并恢复原参团态|
|POST release-to-ai|只允许有 AI 能力且已有真人席位的房间，解散全部席位，恢复参团并同步历史|

离房与踢出清除申请和席位，主 KP 离开顺位递补，最后一席离开记录日志。房间收到 room_members_changed 后重新读取各自视图。kp_request 只推给房主与现任主 KP。kp_changed 定向传递 room_id、active_kp_ids 和 kp_revision，客户端原样转发至 trpg:kp_changed 的 detail。在席者保留手册页签、宽屏状态与未保存输入，移交时按新席位更新结局按钮。撤席立即清空，旧成员快照不得恢复手册。keeper_changed 仅定向在线 KP。book_changed 只提示相关收件人重新拉取，事件不含密函、投掷、NPC 或备注正文。

### 消息与交接

- POST `/api/rooms/{room_id}/messages` 的 type=kp 只接受有权限的当前成员。metadata.kp_speak_mode 默认 narrator。npc 要求 npc_id，优先使用指定 sender_name、NPC 的 public_name，否则显示「神秘人」。桌外发言用 type=player 与 metadata.ooc=true。
- 真人期间 POST `/api/chat` 返回 409 human_kp_active，玩家发言直接进入房间。保留掷骰、检定、理智、物品和背包请求。调查员使用、消耗、转交仍发送裁定请求，不自动修改背包。
- AI 托管时优先由服务器直接发布。开场、含附件的延迟发布和获准的世界意志均使用同一消息路径的 type=ai_reply 与 metadata.aiRequestId。直接或排队的世界意志请求均传 world_override=true 与 defer_narration=true，通过 world_override_allowed 校验后由服务端保留一次性 pending_narration。白名单不授权手发 type=kp。仅接受本房间、账号、登录会话、分支及主持修订均匹配的未发布服务器结果，核对全文并重建元数据。冒用、篡改与重复请求拒绝。私密道具问答不进入该路径。
- 恢复 AI 时只同步游标之后的公开 player、kp 正文和发言称呼。排除 private、定向 revealed_to、private_intel、kp_notes、kp_only 等内容。开轮再检查待同步记录。回档还原消息和节点中的 state，不覆盖当前席位、主持能力或成员卡，推进 dialogue_epoch。无 state 的历史节点只恢复已有消息。原有独立道具库、密函库和完整 AI 对话文件不随节点整体倒退。
- 公共与玩家团录过滤私密消息、密函、秘密备注和未向查看者发放的道具。节点响应移除原始 state 和 KP 历史。地图与插件宿主均依据当前身份计算 GM 权限。

## 4　守密人手册 API

GET / POST `/api/plugins/investigator-book/keeper/{room}` 强制登录、X-Book-User 与会话一致、活跃 KP 席位。写请求使用宿主 CSRF 头。视图响应包括拒绝访问均带 `Cache-Control: private, no-store`。GET 返回原始 JSON 中的 npcs、world、assets、players、primary。POST 传 action 与下列参数，成功返回 `{"ok":true}`，参数或业务错误返回 400，越权 403。每次变更置于房间锁内。图谱房间复用运行时记录及账本审计，不写密函正文。

|页签|action 或既有路径|字段与验收行为|
|---|---|---|
|NPC 信息|npc|图谱使用现有 id。自由房可省略 id 新增，编辑 title、summary、body、aliases。状态含 location、attitude、status、visible、following、restrained_by、public_name、kp_notes。读取别名、幕后日程、当前分支目击和称呼记录|
|世界树|move|id 为地点。scope=scene 只切主场景，省略范围移动全队，指定 user_id 移动单人。可查看原文、备注、出口、未发现 POI 和 DM 编号|
|世界树|flag / clock / memo|旗标使用 id、value，活动时钟用 id、delta，场景备忘用 text|
|世界树|time|step 为 15m、1h、day，分别推进 900、3600、86400 秒。关闭时需明确传 enable=true。复用游戏时钟、世界日程、毒剂和疯狂到期处理|
|世界树|trigger / ending|trigger 按 id 调用 force_trigger，确认 publish=true 才发放玩家可见的资料。ending 仅主 KP 可标记结局并提出幕间请求，成功落盘后发出仅含 room_id 的 room_members_changed 刷新横幅，沿用已有确认与结算|
|线索道具 A|reveal|用线索 id 或场景物件 key。指定 user_id 为单人，省略为全房。重复操作可扩展范围，禁止缩小已公开范围。仅向调查员证据页投影安全标题与摘要|
|线索道具 B|房间路径 /props/{id}/reveal 与 /triggers|复用道具工坊的新建、编辑、AI 起草、脱敏和发放。道具使用 all=true 或 to 数组，场景资料传 trigger_id 和 notify_room=true。旧触发器目录透传 visibility，缺省为 player_visible。隐藏 kp_only 发放按钮，公开发放 kp_only 资料返回 409 visibility_denied|
|线索道具 C|intel|必填 user_id、body。可传 CoC7 skill 和 difficulty，支持 regular、hard、extreme。服务器判定失败时入库空正文及检定结果。收件人分享只复制已收正文|
|线索道具 D|item|user_id、name、带符号 delta，数量绝对值 1 至 999。沿用物品增减与写回记录|
|玩家信息|hp / san|user_id 和带符号 delta。HP 镜像与对应伤势或治疗记录通过 save_room_info 一次写入。复用 SAN 规则与角色状态。技能表兼容数组与名称到数值的字典并可检索。单人快捷发放、移动、揭示复用上述接口|

客户端沿用 #ivbook，守密人页显示剧透提示，桌面可切换书签和宽屏，手机沿用抽屉。KP 快照只在内存，切账号、换房、退席和分支变更时销毁并拒绝过期响应。禁止写入 localStorage 与个人 books。调查员笔记仍使用原有缓存机制。

## 5　验收用例与扩展边界

1. 两名普通成员和一名未认领的房主同时在房。房管认领、批准普通成员为副，房主只能管理席位。验证地图迷雾、隐藏道具、DM 日志、触发器和手册均无越权读取。
2. 依次移交、撤副、退出、离房、踢出。验证卡与伤势保留、挂起可解除、查看标记保留、申请清理、顺位和最后一席恢复。旧请求不得恢复已撤席位。
3. 分别用三种口吻发言，验证普通成员伪造 KP 返回 403、真人期间 AI 返回 409、接棒后公开对话只同步一次，密函和秘密备注不进历史及导出。
4. 图谱房操作 NPC、单人及全队移动、旗标、活动时钟、触发和四路发放。核对指定调查员和非收件人证据页、道具及密函，暗投失败禁止分享。自由房和 manual 验证手录 NPC、时钟、场景备忘、密函及回档。
5. 独立浏览器验收检查多账号实时更新、桌面宽屏和手机抽屉、退席及切号清屏、AI 实际生成和道具工坊完整操作。执行记录见 TASKS.md。

Phase 2 与 Phase 3 保留独立的 keeper_extensions 命名空间约定，可按需增加 advisor、notes、rolls、combat、ai_players、suggestions、ambience。以 room_id、dialogue_epoch、kp_revision 作为后续异步请求校验依据，沿用 action 分派与定向通知。Phase 4 可在 #ivbook.iv-keeper 切换处接入动画。本期不创建这些业务数据，不启动后续服务或动画。
