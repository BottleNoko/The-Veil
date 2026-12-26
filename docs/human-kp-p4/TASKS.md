# The Veil V1.7 · Phase 4 开发与验证

2026-12-27。Codex 完成实现与隔离自测，待 Antigravity 独立验收。

## 进度

- [x] 核对 Phase 3 独立审查、主页可见性和手册生命周期，建立 [规格](SPEC.md)。
- [x] 复用现有席位刷新与手册加载流程。按账号及房间记录首次，处理隐藏、挂载、遮挡、悬停、跳过与中止。
- [x] 绘制八层火舌、八枚余烬、弧形符印、五个独立解译字位与秘典图标。完整动画 1450ms，再入微光 280ms，减弱动态 250ms。
- [x] 独立预览及桌面、手机双尺寸无头浏览器验证。
- [x] 插件语法、差异检查、Phase 1 至 4 与相关插件及界面合并回归。附加测试的既有失败单列于下方。
- [ ] Antigravity 独立验收。

## 预览与变更清单

直接用浏览器打开[书签蜕变预览](../../tests/tools/human_kp_p4_preview.html)。页面用相对路径加载项目里的真实插件，模拟房间与存储只存在该页面内存里。点击「播放紫焰密文蜕变（首次）」后看输入栏右上角。还可演示再次切换、点击跳过、减弱动态及撤席。开启系统减弱动态时优先尊重系统偏好。

|本期文件|内容|
|---|---|
|`docs/human-kp-p4/SPEC.md`|新增。触发、视觉时序、安全边界与验收条件|
|`docs/human-kp-p4/TASKS.md`|新增。开发与实测记录|
|`data/plugins/investigator-book/ui/book.js`|修改。可见性、密文轮换、SVG、首次标记与清理|
|`data/plugins/investigator-book/ui/book.css`|修改。书签、浮层、响应式与减弱动态样式|
|`tests/tools/human_kp_p4_preview.html`|新增。离线场景与五种可重复演示|
|`tests/test_human_kp_p4.py`|新增。七组交互，各用两个精确视口执行|

## 自测

浏览器使用独立临时用户目录。专项回归在 `tmp_path` 复制真实插件与页面，禁用网络，内层视口精确设为 1440×940 和 390×940。合并回归使用临时隔离插件阻止访问真实数据目录与外网，并将媒体缓存指向 `tmp_path`。未连接或重启 8086，未操作 `veil.pid`，没有提交或推送。未修改 `frontend/`、`dist/` 和后端，按任务条件无需重建。

|检查|结果|
|---|---|
|`node --check data/plugins/investigator-book/ui/book.js`|退出 0|
|`git diff --check`|退出 0。另核对本期六份文件的行尾空白及变更范围|
|`.venv/bin/pytest -q --tb=short --show-capture=no -p no:cacheprovider tests/test_human_kp_p4.py`|14 passed in 10.23s|
|Phase 1 至 4 与手册、宿主、插件及前端相关回归|298 passed, 5 warnings in 35.44s。补充从 AI 主持就任、后台恢复与切页断言后复跑 298 passed, 5 warnings in 34.61s。警告来自 SWIG 类型弃用提示|

合并回归选择如下。复跑时可用仓库的临时测试夹具。此次本机额外传入 `-p veil_p3_isolate` 加强目录和网络隔离，临时插件位于仓库之外。

```sh
.venv/bin/pytest -q --tb=short --show-capture=no -p no:cacheprovider \
  tests/test_human_kp_p{1,2,3,4}.py \
  tests/test_{plugin_ui_host,plugin_incremental_lifecycle,plugin_route_proxy,plugin_kernel,frontend_auth_and_submission_guards,frontend_ai_telemetry,handbook_inventory,private_intel,case_evidence,investigator_sheet,kp_interactions,veil_map_plugin}.py \
  tests/test_dice_maiden_and_motion_plugins.py::test_app_shell_plugins_load_and_isolate_from_room_ui \
  tests/test_frontend_project_structure.py::test_chat_thinking_state_reports_backend_stages_with_reduced_motion_support
```

- 双尺寸覆盖从 AI 主持直接就任、审批后刷新、首次在席挂载、同房重入、不同账号或房间分别记忆、主副移交不重启、存储拒绝降级。检查新增持久化内容只有规定键的字符串 `"1"`。
- 检查输入栏晚挂载、弹窗、其他面板、后台标签页、抽屉正在收起时不提前播放。中途点击即展开。撤席、切房、换号、卸载、读请求 401/403、写请求 403 和旧响应迟到均覆盖，检查浮层、计时器和私有内容清理。
- 用无头 Edge 另做实时时序检查，抓取两种指定尺寸与 320×667 的六个关键帧。三个宽度均无横向滚动，结束后活动动画数归零。桌面鼠标与模拟触控均可跳过。实测发现原悬停逻辑会因抽屉滑过鼠标而提前打开，已修复并补测。
- 两个指定尺寸均用浏览器无障碍树核对真实按钮名，密文始终不进入可访问名称。Enter 展开、Esc 收起、播放中切页或改为减弱动态均符合预期。

## 附加检查与待验收

在上述合并回归中加上 `test_plugins.py` 并将最后两条单项测试扩为整个 `test_dice_maiden_and_motion_plugins.py` 和 `test_frontend_project_structure.py`，共 388 项。两次均为 384 通过、4 失败，末次输出为 `4 failed, 384 passed, 5 warnings in 37.14s`。使用本期开始前保留的手册 JS/CSS、哈希一致的相关源码和用例，在临时目录单独复跑这四项，均复现相同失败。未改动这些无关模块或降低其断言。

|附加失败项|复现结果|
|---|---|
|`test_manifest_schema_file_is_in_sync`|缺少 `docs/schemas/plugin-manifest.schema.json`|
|`test_safe_plugin_path_rejects_traversal`|macOS 上 Windows 盘符样例没有抛出预期的 `UnsafePluginPath`|
|`test_chat_persists_and_renders_knowledge_usage_below_kp_message`|源码断言要求 `knowledgeUsage: data.knowledge_usage` 字面量，现有聊天实现通过函数参数传入|
|`test_mobile_viewport_and_todolist_contract`|缺少 `docs/todolist.md`|

待 Antigravity 在独立环境核对实际登录、建房及跨账号审批的完整事件链，并用真机触屏和系统读屏复验。当前证据来自模拟席位与接口、真实插件和无头浏览器。
