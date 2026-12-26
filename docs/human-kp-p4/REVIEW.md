# V1.7 · 真人 KP 辅助 Phase 4 独立审查报告

- **审查方**：Antigravity（独立审查，未修改业务源码）
- **实施方**：Codex
- **审查日期**：2026-12-27
- **审查基准**：对比 `pre_p4_manifest.json` 逐文件精确增量（新增 2 个测试/预览文件 + 2 份文档，修改 2 个插件前端文件 `book.js`、`book.css`；`backend/`、`frontend/`、`dist/` 零改动）

## 结论：通过（P0 = 0，P1 = 0，P2 = 0）

Phase 4 的主页「调查员手册 → 守密人手册」紫焰密文内置蜕变动画、独立离线预览页与无头浏览器测试全部符合 [SPEC.md](SPEC.md) 规格与 V1.7 安全/无障碍红线。至此 Phase 1–4 全部独立复验通过。

## 逐项代码、安全与视觉复核

1. **触发与首次持久化（`data/plugins/investigator-book/ui/book.js`）**
   - 统一挂载在 `enterKeeper()` 流程，覆盖直接认领、审批生效、建房时勾选 KP 与已在席首次进房；通过 `visibleBookmark()` 核验实际主页结构（`#mainContent > #home.active`、`#homeChatBody` 面板、无模态遮挡、页面在前台、书签贴合 `#chatComposer` 且 `document.elementFromPoint` 命中书签本体），在手机端成员抽屉遮挡、切页或输入栏未就绪时仅内存排队，恢复可见后再二次核验身份播放。
   - `localStorage` 仅在真实开始播放时写入 `veil.kp.morph.v1:<uid>:<roomId> = "1"`，无房间名、剧本、线索或快照缓存；存储被浏览器拒绝时降级为内存 `seenMorphs` 去重。
   - 同账号同房再次进入仅播 280ms 紫金微光（`iv-keeper-settle`），不重播完整仪式；主副席位刷新与移交不重启进行中的动画。
2. **视觉编排与真实截图复验（`book.css`、`book.js`、`tests/tools/human_kp_p4_preview.html`）**
   - 独立无交互浮层 `#iv-keeper-morph` 挂在 `document.body`（`position: fixed; inset: 0; overflow: hidden; pointer-events: none; aria-hidden="true"`），避免被 `#ivbook { overflow: hidden }` 裁切火焰，也不会撑出横向滚动条。
   - 独立截取 `tests/tools/human_kp_p4_preview.html` 第 620ms 实渲关键帧（27 条并发动画）及 2100ms 定型帧，肉眼复核确认：8 层紫色火舌与亮白焰心、弧形星盘符印、8 枚飘散火星/卢恩符文、左向右斜切紫焰波纹、羊皮纸棕至黑曜石紫金渐变、逐字左向右密文解译（自定义单笔 SVG 卢恩路径，不依赖系统字体）以及金色守密人秘印图标均定位精准、观感清晰、定型后浮层完全消失。
   - 与后端 `app_factory.py` 的 `Content-Security-Policy`（`style-src 'self' 'unsafe-inline' https:`）完全兼容，零外链资源、零网络请求。
3. **交互、无障碍与中止清理**
   - 动画期间暂停鼠标悬停自动展开，避免抽屉收起滑过鼠标打断仪式；点击或键盘激活 `.iv-tab` 立即调用 `stopMorph()` 跳过仪式并展开守密人手册。
   - `tab` 的 `aria-label` 全程保持「守密人手册 · 含剧透」，待办提示写入 `aria-description`，密文浮层 `aria-hidden="true"`，读屏器不会朗读乱码。
   - `prefers-reduced-motion: reduce` 同时在 JS（250ms 柔和淡入，不挂载浮层与粒子）与 CSS 兜底，并监听偏好动态变更实时中止。
   - 撤席（含 `room_id` 过滤）、离房、切房、换号、GET/POST 401/403 鉴权拒绝、卸载均同步清理 `pendingView`、`tick/end` 定时器、浮层 DOM 与守密人状态，并恢复「调查员手册」标签与标题；迟到响应不会重建私有视图。

## 发现与分级

- **P0**：无。
- **P1**：无。
- **P2**：无。

## 独立实测证据

以下均由 Antigravity 独立执行（全部使用隔离临时目录，未触及真实数据、未操作 8086 端口或 `veil.pid`）：

| 验证项 | 性质 | 命令 / 范围 | 结果 |
| --- | --- | --- | --- |
| 插件语法与空白检查 | 独立实测 | `node --check data/plugins/investigator-book/ui/book.js && git diff --check` | 退出 0 |
| 前端类型检查 | 独立实测 | `npm run typecheck` | 退出 0 |
| P1–P4 + 插件/手册合并回归 | 独立实测 | `pytest tests/test_human_kp_p{4,3,2,1}.py tests/test_plugin_ui_host.py tests/test_handbook_inventory.py tests/test_private_intel.py` | **140 passed**, 5 SWIG warnings（27.92s，含 1440×940 与 390×940 双尺寸 14 项 P4 浏览器测试） |
| 真实渲染关键帧视觉复核 | 独立实测 | 无头 Edge 渲染 `tests/tools/human_kp_p4_preview.html`（620ms 紫焰密文中段、2100ms 定型态及移动端视图） | 火焰、星盘、火星、密文解译与黑曜石定型视觉核验通过，无裁切与溢出 |

## 仍需人工 / 真机复验范围

- 真实登录会话下建房、主页点击「我要做 KP」及跨账号审批的端到端视觉串联。
- 真机移动端触屏体验（含手机端关闭成员抽屉后的队列触发）与系统读屏器实际朗读验证。
