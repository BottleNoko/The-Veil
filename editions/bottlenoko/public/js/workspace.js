"use strict";
/**
 * 房间 workspace 布局仲裁与 canvas 舞台宿主。
 *
 * 主视图归属只读规则集插件在 ``/api/rulesets`` 暴露的 ``workspace`` 声明；
 * 核心不写死 5e 的 380/48/720，也不为未声明 canvas 的规则集创建地图 DOM。
 * 布局切换只改 data 属性与 CSS 变量，不重挂载聊天节点，聊天滚动与地图镜头都保留。
 */
(function () {
    const sessionLayouts = new Map();
    const cameras = new Map();
    const stageViews = new Map();
    const chatScroll = new Map();
    let rows = [];
    let roomChangeSeq = 0;
    let workspaceUser = "";
    let initialized = false;
    let spec = null;
    let layout = "conversation";
    let roomId = "";
    let panel = "chat";
    let sizeMode = "wide";
    let sidebarCollapsed = false;
    let sidebarTouched = false;
    let overlayOpen = false;
    let drawer = "collapsed";
    let activeScope = "session";
    let userSidebarWidth = 0;
    let activeTool = "select";
    let showGrid = true;
    let combatState = null;
    let resizeTimer = 0;
    let stagePlugin = null;
    let railPlugin = null;
    let pluginRequestSeq = 0;
    let railRequestSeq = 0;
    const pluginAssets = new Map();
    const pluginNotified = new Set();
    const railNotified = new Set();
    let canvas = null;
    let stageContext = null;
    let stageObserver = null;
    let backgroundImage = null;
    let backgroundPending = null;
    let backgroundGeneration = 0;
    let backgroundUrl = "";
    let retryBackgroundAt = 0;
    let cameraFrame = 0;
    let dragging = false;
    let dragStartX = 0;
    let dragStartY = 0;
    let dragCameraX = 0;
    let dragCameraY = 0;
    function byId(id) {
        return document.getElementById(id);
    }
    function bodyElement() {
        return byId("homeChatBody");
    }
    function translate(key, fallback) {
        return window.TrpgI18n?.t(key, fallback) || fallback;
    }
    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }
    function clamp(value, minimum, maximum) {
        return Math.max(minimum, Math.min(maximum, value));
    }
    // 画布网格的每格像素窗口，与 veil-map 服务端 MIN_GRID/MAX_GRID 同步：
    // 真实世界包有 282px/格的高清地图，钳到 256 会把它们悄悄改小。
    const STAGE_GRID_MIN = 16;
    const STAGE_GRID_MAX = 512;
    function normalize(value) {
        return String(value ?? "").trim().toLowerCase();
    }
    function currentUserId() {
        return String(window.currentUser?.user_id || "anon");
    }
    function readStore(key) {
        try {
            return window.localStorage.getItem(key) || "";
        }
        catch {
            return "";
        }
    }
    function writeStore(key, value) {
        try {
            window.localStorage.setItem(key, value);
        }
        catch {
            // 隐私模式/存储不可用：仅本次会话生效。
        }
    }
    function removeStore(key) {
        try {
            window.localStorage.removeItem(key);
        }
        catch {
            // 同上。
        }
    }
    function roomLayoutKey(id = roomId) {
        return `trpg:workspace:room:${currentUserId()}:${id}`;
    }
    function defaultLayoutKey() {
        return `trpg:workspace:default:${currentUserId()}`;
    }
    function sidebarWidthKey() {
        return `trpg:workspace:sidebar:${currentUserId()}`;
    }
    function stageStorageKey(id = roomId) {
        return `trpg:workspace:stage:${currentUserId()}:${id}`;
    }
    function activeRoom() {
        return window.currentRoom || null;
    }
    function memberCard(member) {
        return (member?.character_card || {});
    }
    function selfMember(room) {
        if (!room)
            return undefined;
        return (room.members || []).find((member) => String(member.user_id) === String(window.currentUser?.user_id));
    }
    function roomRulesetId(room) {
        if (!room)
            return "";
        const explicit = normalize(room.ruleset_id || room.scenario?.ruleset_id);
        if (explicit)
            return explicit;
        // 角色卡规则集只在房间/剧本都缺失时作为最低优先级的归属提示。
        const card = memberCard(selfMember(room));
        return normalize(card.rulesetId || card.ruleset_id || card.sheet_ui);
    }
    function isDm() {
        const role = String(window.currentUser?.role || "").toUpperCase();
        if (role === "ADMIN" || role === "OWNER")
            return true;
        const self = selfMember(activeRoom());
        return self?.room_role === "owner" || self?.room_role === "admin";
    }
    /** 场景内容（棋子 / 墙体 / 地图设置）由模组决定：玩家侧直接收起这些入口。 */
    function syncDmOnlyTools() {
        const dm = isDm();
        document.querySelectorAll("[data-ws-dm-only]").forEach((button) => {
            button.hidden = !dm;
            button.setAttribute("aria-hidden", dm ? "false" : "true");
            button.tabIndex = dm ? 0 : -1;
        });
    }
    function specFor(rulesetId) {
        const key = normalize(rulesetId);
        if (!key)
            return null;
        const row = rows.find((item) => normalize(item.id) === key);
        return row?.workspace || null;
    }
    function supportsRuleset(candidate, rulesetId) {
        if (!candidate)
            return false;
        // 空数组表示适用所有规则集；与后端 select_workspace 的语义保持一致。
        if (candidate.rulesets.length === 0)
            return true;
        return candidate.rulesets.map(normalize).includes(normalize(rulesetId));
    }
    function canvasCapable(candidate, rulesetId) {
        const canvas = candidate?.detail?.optional_canvas || candidate;
        return Boolean(canvas && canvas.primary === "canvas" && supportsRuleset(canvas, rulesetId));
    }
    function compatibleLayout(value, candidate, rulesetId) {
        if (value === "conversation")
            return "conversation";
        if (value === "canvas" && canvasCapable(candidate, rulesetId))
            return "canvas";
        return null;
    }
    function resolveLayout(room) {
        if (!room?.id)
            return "conversation";
        const rulesetId = roomRulesetId(room);
        const candidate = specFor(rulesetId);
        const sessionChoice = sessionLayouts.get(room.id);
        // The investigation surface belongs to chat. Do not restore an old
        // default tactical layout when opening a CoC story on the desktop.
        if (!sessionChoice && rulesetId === "coc7" && room.scenario_id && !miniPhone())
            return "conversation";
        if (sessionChoice) {
            return compatibleLayout(sessionChoice, candidate, rulesetId) || "conversation";
        }
        const roomChoice = readStore(roomLayoutKey(room.id));
        if (roomChoice) {
            const allowed = compatibleLayout(roomChoice, candidate, rulesetId);
            if (allowed)
                return allowed;
        }
        if (room.ui_layout) {
            const allowed = compatibleLayout(room.ui_layout, candidate, rulesetId);
            if (allowed)
                return allowed;
        }
        const defaultChoice = readStore(defaultLayoutKey());
        if (defaultChoice) {
            const allowed = compatibleLayout(defaultChoice, candidate, rulesetId);
            if (allowed)
                return allowed;
        }
        if (candidate?.primary === "canvas" && canvasCapable(candidate, rulesetId))
            return "canvas";
        if (room.scenario?.ui_layout) {
            const allowed = compatibleLayout(room.scenario.ui_layout, candidate, rulesetId);
            if (allowed)
                return allowed;
        }
        return "conversation";
    }
    function detectSizeMode() {
        const width = window.innerWidth;
        if (width >= 1440)
            return "wide";
        if (width >= 1080)
            return "medium";
        if (width >= 768)
            return "compact";
        return "narrow";
    }
    function applyWorkspaceVariables() {
        const body = bodyElement();
        if (!body || !spec)
            return;
        const baseWidth = userSidebarWidth > 0 ? userSidebarWidth : spec.sidebar.width;
        body.style.setProperty("--ws-sidebar-width", `${baseWidth}px`);
        body.style.setProperty("--ws-sidebar-min", `${spec.sidebar.min_width}px`);
        body.style.setProperty("--ws-sidebar-max", `${spec.sidebar.max_width}px`);
        body.style.setProperty("--ws-sidebar-collapsed", `${spec.sidebar.collapsed_width}px`);
        // 中等宽度按声明基准收紧 40px（380 → 340），不把 340 写进核心样式。
        body.style.setProperty("--ws-sidebar-medium", `${Math.max(spec.sidebar.min_width - 20, baseWidth - 40)}px`);
        body.style.setProperty("--ws-sidebar-overlay", `${spec.sidebar.min_width}px`);
        body.style.setProperty("--ws-topbar-height", `${spec.topbar.height}px`);
        body.style.setProperty("--ws-topbar-compact", `${Math.max(0, spec.topbar.height - 4)}px`);
        body.style.setProperty("--ws-rail-width", `${spec.left_rail.visible ? spec.left_rail.width : 0}px`);
        body.style.setProperty("--ws-primary-min", `${spec.primary_min_width}px`);
    }
    function syncResponsiveState() {
        const body = bodyElement();
        if (!body)
            return;
        sizeMode = detectSizeMode();
        const narrowScreen = window.innerWidth < 1200;
        if (sizeMode === "compact" || sizeMode === "narrow" || narrowScreen) {
            sidebarCollapsed = true;
        }
        else if (sizeMode === "wide" || sizeMode === "medium") {
            if (!sidebarTouched)
                sidebarCollapsed = false;
        }
        const baseWidth = userSidebarWidth > 0 ? userSidebarWidth : (spec?.sidebar.width || 260);
        let activeWidth = baseWidth;
        if (layout === "canvas" && spec) {
            if (sizeMode === "medium")
                activeWidth = Math.max(spec.sidebar.min_width - 20, baseWidth - 40);
            else if (sizeMode === "compact")
                activeWidth = spec.sidebar.min_width;
        }
        if (sidebarCollapsed && (sizeMode === "wide" || sizeMode === "medium")) {
            activeWidth = spec?.sidebar.collapsed_width || 48;
        }
        body.style.setProperty("--ws-sidebar-active", `${activeWidth}px`);
        const docked = layout === "canvas" && (sizeMode === "wide" || sizeMode === "medium") && !sidebarCollapsed;
        body.dataset.wsSize = sizeMode;
        body.dataset.wsSidebar = sidebarCollapsed ? "collapsed" : "expanded";
        body.dataset.wsDock = docked ? "true" : "false";
        body.dataset.wsChat = sizeMode === "narrow" ? "drawer" : docked ? "dock" : "overlay";
        body.dataset.wsOverlay = overlayOpen && layout === "canvas" ? "true" : "false";
        body.dataset.wsDrawer = drawer;
    }
    function captureChatScroll() {
        const history = byId("chatHistory");
        if (!history || !roomId)
            return;
        chatScroll.set(roomId, {
            top: history.scrollTop,
            bottom: history.scrollHeight - history.scrollTop - history.clientHeight < 48,
        });
    }
    function restoreChatScroll() {
        const snapshot = chatScroll.get(roomId);
        const history = byId("chatHistory");
        if (!snapshot || !history)
            return;
        window.requestAnimationFrame(() => {
            if (snapshot.bottom)
                history.scrollTop = history.scrollHeight;
            else
                history.scrollTop = snapshot.top;
            scheduleMessageDecoration();
        });
    }
    let mini = {};
    let miniKey = "";
    let floating = false;
    let large = false;
    let miniObserver;
    const miniPhone = () => window.innerWidth <= 800;
    function loadMini(room) {
        const enabled = room?.id && roomRulesetId(room) === "coc7" && specFor("coc7")?.detail?.optional_canvas;
        const key = enabled ? roomLayoutKey() + ":mini:" + (miniPhone() ? "phone" : "desktop") : "";
        if (key === miniKey)
            return;
        miniKey = key;
        large = false;
        mini = { hidden: miniPhone() || !room?.scenario_id };
        if (!key)
            return;
        try {
            const saved = JSON.parse(readStore(key) || "{}");
            if (typeof saved?.hidden === "boolean")
                mini.hidden = saved.hidden;
            for (const field of ["width", "x", "y"]) {
                if (Number.isFinite(saved?.[field]))
                    mini[field] = saved[field];
            }
        }
        catch { /* Invalid saved geometry uses the defaults. */ }
    }
    function placeMini() {
        const body = bodyElement();
        const box = byId("wsMapBox");
        if (!body || !box || !floating || !body.clientWidth || !body.clientHeight)
            return;
        const w = body.clientWidth, h = body.clientHeight;
        const composer = byId("chatComposer");
        const limit = Math.max(185, h - (composer?.offsetHeight || 0) - 16);
        const maxWidth = Math.max(1, Math.min(w - 16, Math.max(220, w * .49), (limit - 38) * 1.5));
        const width = large ? w - 16 : clamp(mini.width ?? clamp(innerWidth * .25, 260, 390), Math.min(220, maxWidth), maxWidth);
        const height = large ? h - 16 : Math.round(width * 2 / 3) + 38;
        const left = large ? 8 : clamp(mini.x ?? w, 8, w - width - 8);
        const top = large ? 8 : clamp(mini.y ?? 8, 8, Math.max(8, h - height - (composer?.offsetHeight || 0) - 8));
        box.style.cssText = `width:${width}px;height:${height}px;left:${left}px;top:${top}px`;
        box.classList.toggle("is-large", large);
        const expand = byId("wsMiniExpand");
        if (expand) {
            expand.title = large ? "返回小地图 (Esc)" : "放大地图";
            expand.setAttribute("aria-label", expand.title);
            expand.setAttribute("aria-pressed", String(large));
        }
        // Reserve space above the member list only when parked at the right edge.
        const dock = !large && w >= 880 && left + width >= w - 12 && top <= 16;
        body.style.setProperty("--mini-space", dock ? (top + height + 8) + "px" : "0px");
        body.style.setProperty("--mini-width", dock ? (width + 16) + "px" : "260px");
    }
    function toggleLargeMap() {
        large = !large;
        placeMini();
        resizeStage();
        fitStage();
    }
    function setMiniHidden(hidden) {
        mini.hidden = hidden;
        large = false;
        writeStore(miniKey, JSON.stringify(mini));
        applyLayout("conversation");
    }
    function bindMini() {
        const box = byId("wsMapBox");
        const body = bodyElement();
        if (!box || !body)
            return;
        byId("wsMiniClose")?.addEventListener("click", () => setMiniHidden(true));
        byId("wsMiniExpand")?.addEventListener("click", toggleLargeMap);
        byId("wsMiniFit")?.addEventListener("click", fitStage);
        const settings = byId("wsMiniTools");
        if (settings && !byId("wsMiniOptions")) {
            const options = document.createElement("div");
            options.id = "wsMiniOptions";
            options.hidden = true;
            options.innerHTML = `<button type="button" data-map-toggle>切换路线与底图</button>
                <button type="button" data-map-refresh>刷新调查地图</button>
                <button type="button" data-edge="left">靠左停放</button>
                <button type="button" data-edge="right">靠右停放</button>
                <button type="button" data-edge="reset">还原大小和位置</button>`;
            box.appendChild(options);
            const display = (shown) => {
                options.hidden = !shown;
                const toggle = options.querySelector("[data-map-toggle]");
                if (toggle)
                    toggle.disabled = !box.querySelector(".iva-switch button");
                settings.setAttribute("aria-expanded", String(shown));
            };
            settings.onclick = () => display(options.hidden);
            options.onclick = event => {
                const target = event.target;
                if (target.hasAttribute("data-map-toggle")) {
                    box.querySelector(".iva-switch button")?.click();
                    display(false);
                    return;
                }
                if (target.hasAttribute("data-map-refresh")) {
                    emitPluginEvent("members", activeRoom());
                    display(false);
                    return;
                }
                const edge = target.dataset.edge;
                if (!edge || !floating)
                    return;
                if (large)
                    toggleLargeMap();
                mini.x = edge === "left" ? 8 : undefined;
                mini.y = undefined;
                if (edge === "reset")
                    delete mini.width;
                writeStore(miniKey, JSON.stringify(mini));
                placeMini();
                display(false);
                settings.focus();
            };
            document.addEventListener("pointerdown", event => {
                if (!options.hidden && !settings.contains(event.target) && !options.contains(event.target))
                    display(false);
            });
            document.addEventListener("keydown", event => {
                if (!options.hidden && event.key === "Escape") {
                    event.stopImmediatePropagation();
                    display(false);
                    settings.focus();
                }
            }, true);
            window.addEventListener("trpg:room-changed", () => display(false));
        }
        for (const id of ["wsMiniBar", "wsMiniGrip"]) {
            const handle = byId(id);
            if (!handle)
                continue;
            handle.onpointerdown = (e) => {
                if (large || !e.isPrimary || e.button !== 0 || e.target.closest("button"))
                    return;
                e.preventDefault();
                handle.setPointerCapture(e.pointerId);
                const x = box.offsetLeft, y = box.offsetTop, width = box.offsetWidth;
                handle.onpointermove = (move) => {
                    if (move.pointerId !== e.pointerId)
                        return;
                    const dx = move.clientX - e.clientX, dy = move.clientY - e.clientY;
                    if (id === "wsMiniGrip") {
                        mini.width = width + (Math.abs(dx) > Math.abs(dy) ? -dx : dy * 1.5);
                        mini.x = x + width - mini.width;
                        placeMini();
                        mini.width = box.offsetWidth;
                        mini.x = x + width - mini.width;
                    }
                    else {
                        mini.x = x + dx;
                        mini.y = y + dy;
                    }
                    placeMini();
                };
                handle.onlostpointercapture = () => {
                    handle.onpointermove = null;
                    mini.x = box.offsetLeft + box.offsetWidth > body.clientWidth - 24 ? undefined : box.offsetLeft;
                    mini.y = box.offsetTop < 24 ? undefined : box.offsetTop;
                    writeStore(miniKey, JSON.stringify(mini));
                    placeMini();
                    if (id === "wsMiniGrip")
                        fitStage();
                };
            };
        }
        if (typeof ResizeObserver !== "undefined") {
            miniObserver = new ResizeObserver(placeMini);
            miniObserver.observe(body);
            const input = byId("chatComposer");
            if (input)
                miniObserver.observe(input);
        }
    }
    function updateLayoutFloat() {
        const floatButton = byId("wsLayoutFloat");
        if (!floatButton)
            return;
        const capable = canvasCapable(spec, roomRulesetId(activeRoom()));
        floatButton.hidden = floating || !(capable && layout === "conversation");
    }
    function updateLayoutControls() {
        const capable = canvasCapable(spec, roomRulesetId(activeRoom()));
        document.querySelectorAll("[data-ws-layout]").forEach((button) => {
            const value = button.dataset.wsLayout;
            if (value === "canvas" || value === "conversation") {
                button.disabled = value === "canvas" && !capable;
                button.classList.toggle("is-active", value === layout);
                button.setAttribute("aria-pressed", value === layout ? "true" : "false");
            }
        });
        document.querySelectorAll("[data-ws-scope]").forEach((button) => {
            const value = button.dataset.wsScope;
            button.classList.toggle("is-active", value === activeScope);
            button.setAttribute("aria-pressed", value === activeScope ? "true" : "false");
        });
        const hint = byId("wsLayoutScopeHint");
        if (hint) {
            const messages = {
                session: "仅本次会话：刷新或重进房间后失效。",
                room: "当前房间：只影响你在这个房间的视图，刷新后保留。",
                default: "我的默认：只影响你自己，房间标记优先于它。",
            };
            hint.textContent = messages[activeScope];
        }
        const widthInput = byId("wsSidebarWidth");
        if (widthInput && spec) {
            widthInput.min = String(spec.sidebar.min_width);
            widthInput.max = String(spec.sidebar.max_width);
            widthInput.disabled = !spec.sidebar.collapsible && spec.sidebar.position === "none";
            widthInput.value = String(userSidebarWidth > 0 ? userSidebarWidth : spec.sidebar.width);
        }
        const widthValue = byId("wsSidebarWidthValue");
        if (widthValue) {
            widthValue.textContent = `${userSidebarWidth > 0 ? userSidebarWidth : (spec?.sidebar.width || 0)}px`;
        }
        const overlayButton = byId("wsChatOverlayButton");
        if (overlayButton)
            overlayButton.hidden = layout !== "canvas";
        const sidebarToggle = byId("wsSidebarToggle");
        if (sidebarToggle)
            sidebarToggle.hidden = layout !== "canvas";
        const resizer = byId("wsSidebarResizer");
        if (resizer)
            resizer.hidden = !(layout === "canvas" && (sizeMode === "wide" || sizeMode === "medium") && !sidebarCollapsed);
    }
    function applyLayout(next) {
        const body = bodyElement();
        if (!body)
            return;
        captureChatScroll();
        const wasFloating = floating;
        layout = next;
        body.dataset.roomLayout = next;
        floating = Boolean(next === "conversation" && miniKey && !mini.hidden);
        body.toggleAttribute("data-mini-map", floating);
        body.toggleAttribute("data-mini-available", Boolean(miniKey));
        if (!floating) {
            large = false;
            body.style.removeProperty("--mini-space");
            body.style.removeProperty("--mini-width");
        }
        if (next === "conversation") {
            if (floating) {
                placeMini();
                destroyRailPlugin();
                ensureStage();
                if (backgroundImage)
                    fitStage();
            }
            else
                destroyStage();
            overlayOpen = false;
            drawer = "collapsed";
            panel = "chat";
            body.dataset.roomPanel = "chat";
            updatePanelTabs();
            syncResponsiveState();
            updateLayoutFloat();
            updateLayoutControls();
            restoreChatScroll();
            window.dispatchEvent(new CustomEvent("trpg:workspace-layout", { detail: { layout, roomId } }));
            return;
        }
        applyWorkspaceVariables();
        syncResponsiveState();
        ensureStage();
        if (wasFloating && backgroundImage)
            fitStage();
        refreshTopbar(activeRoom());
        updateLayoutFloat();
        updateLayoutControls();
        updatePanelTabs();
        restoreChatScroll();
        window.requestAnimationFrame(() => {
            resizeStage();
            scheduleMessageDecoration();
        });
        window.dispatchEvent(new CustomEvent("trpg:workspace-layout", { detail: { layout, roomId } }));
    }
    function setLayout(choice) {
        if (!choice || (choice.layout !== "canvas" && choice.layout !== "conversation"))
            return;
        if (choice.layout === "canvas" && !canvasCapable(spec, roomRulesetId(activeRoom()))) {
            window.showNotification?.("当前规则集没有声明画布布局。", "error");
            return;
        }
        if (roomId) {
            if (choice.scope === "session") {
                sessionLayouts.set(roomId, choice.layout);
            }
            else if (choice.scope === "room") {
                sessionLayouts.delete(roomId);
                writeStore(roomLayoutKey(), choice.layout);
            }
            else {
                sessionLayouts.delete(roomId);
                removeStore(roomLayoutKey());
                writeStore(defaultLayoutKey(), choice.layout);
            }
        }
        applyLayout(choice.layout);
        closeLayoutPopover();
    }
    function setPanel(next) {
        if (layout !== "canvas")
            return;
        if (panel === next) {
            if (next === "chat" && bodyElement()?.dataset.wsChat !== "dock") {
                overlayOpen = true;
                syncResponsiveState();
                restoreChatScroll();
            }
            return;
        }
        if (panel === "chat")
            captureChatScroll();
        panel = next;
        if (next !== "chat" && sidebarCollapsed && (sizeMode === "wide" || sizeMode === "medium")) {
            // 折叠态点击角色/设置 tab 时展开侧栏，避免面板被 48px 图标栏挤没。
            sidebarCollapsed = false;
            sidebarTouched = true;
        }
        const body = bodyElement();
        if (body)
            body.dataset.roomPanel = next;
        updatePanelTabs();
        if (next === "chat" && (sizeMode === "compact" || sizeMode === "narrow" || sidebarCollapsed)) {
            overlayOpen = true;
        }
        syncResponsiveState();
        updateLayoutControls();
        if (next === "chat")
            restoreChatScroll();
        else
            scheduleMessageDecoration();
    }
    function updatePanelTabs() {
        document.querySelectorAll("[data-ws-panel]").forEach((button) => {
            const active = button.dataset.wsPanel === panel;
            button.classList.toggle("is-active", active);
            button.setAttribute("aria-selected", active ? "true" : "false");
        });
    }
    function toggleSidebar() {
        if (layout !== "canvas")
            return;
        sidebarTouched = true;
        if (sizeMode === "compact" || sizeMode === "narrow") {
            overlayOpen = !overlayOpen;
            if (overlayOpen) {
                panel = "chat";
                const body = bodyElement();
                if (body)
                    body.dataset.roomPanel = "chat";
                updatePanelTabs();
            }
        }
        else if (sizeMode === "medium" && window.innerWidth < 1200) {
            sidebarCollapsed = !sidebarCollapsed;
            if (!sidebarCollapsed) {
                overlayOpen = false;
            }
            else {
                overlayOpen = false;
            }
        }
        else {
            sidebarCollapsed = !sidebarCollapsed;
            overlayOpen = false;
        }
        syncResponsiveState();
        updateLayoutControls();
        if (panel === "chat")
            restoreChatScroll();
    }
    function toggleChatOverlay(force) {
        if (layout !== "canvas")
            return;
        overlayOpen = typeof force === "boolean" ? force : !overlayOpen;
        if (overlayOpen) {
            panel = "chat";
            const body = bodyElement();
            if (body)
                body.dataset.roomPanel = "chat";
            updatePanelTabs();
        }
        syncResponsiveState();
        updateLayoutControls();
        if (overlayOpen)
            restoreChatScroll();
    }
    function renderAvatars(room) {
        const container = byId("wsTopbarPlayers");
        if (!container)
            return;
        const members = (room?.members || []).filter((member) => member.status !== "removed");
        if (!members.length) {
            container.innerHTML = `<span class="ws-topbar-empty">${escapeHtml(translate("workspace.players.empty", "暂无玩家"))}</span>`;
            return;
        }
        const shown = members.slice(0, 8);
        const html = shown.map((member) => {
            const card = memberCard(member);
            const label = String(card.name || member.username || "玩家");
            const avatar = String(card.avatar || member.avatar || "");
            const initial = escapeHtml(label.slice(0, 1) || "?");
            const image = avatar
                ? `<img src="${escapeHtml(avatar)}" alt="${escapeHtml(label)}" loading="lazy">`
                : `<span class="ws-avatar-initial">${initial}</span>`;
            const online = member.is_online === true ? " is-online" : "";
            return `<span class="ws-avatar${online}" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}">${image}</span>`;
        }).join("");
        const overflow = members.length > shown.length
            ? `<span class="ws-avatar ws-avatar-more" title="还有 ${members.length - shown.length} 位玩家">+${members.length - shown.length}</span>`
            : "";
        container.innerHTML = html + overflow;
    }
    function renderOnline(room, presence) {
        const target = byId("wsOnlineCount");
        if (!target)
            return;
        const members = room?.members || [];
        const online = Number.isFinite(Number(presence?.online_count))
            ? Number(presence?.online_count)
            : (Number.isFinite(Number(room?.online_count)) ? Number(room?.online_count) : members.filter((member) => member.is_online === true).length);
        const total = Number.isFinite(Number(presence?.member_count))
            ? Number(presence?.member_count)
            : members.length;
        target.textContent = `在线 ${Math.max(0, online)}/${Math.max(0, total)}`;
    }
    function renderTurnCapsule() {
        const capsule = byId("wsTurnCapsule");
        if (!capsule)
            return;
        if (!combatState?.active) {
            capsule.hidden = true;
            capsule.textContent = "";
            return;
        }
        const round = Number(combatState.round || 1);
        const current = String(combatState.current || "");
        const order = combatState.order || [];
        const index = order.findIndex((item) => String(item.name || "") === current);
        const next = index >= 0 && order.length > 1 ? String(order[(index + 1) % order.length]?.name || "") : "";
        capsule.textContent = `第 ${round} 轮${current ? ` · ${current}` : ""}${next ? ` → ${next}` : ""}`;
        capsule.hidden = false;
    }
    function refreshTopbar(room) {
        const scene = byId("wsSceneName");
        if (scene)
            scene.textContent = room?.name || translate("home.not_joined", "未加入房间");
        renderAvatars(room);
        renderOnline(room);
        renderTurnCapsule();
        const dm = isDm();
        document.querySelectorAll("[data-ws-dm-only]").forEach((button) => {
            button.hidden = !dm;
        });
    }
    function parseStageState(raw) {
        if (!raw)
            return null;
        try {
            const parsed = JSON.parse(raw);
            return parsed && typeof parsed === "object" ? parsed : null;
        }
        catch {
            return null;
        }
    }
    function normalizeGridOffset(raw) {
        const value = raw && typeof raw === "object" ? raw : {};
        const x = Number(value.x);
        const y = Number(value.y);
        return { x: Number.isFinite(x) ? x : 0, y: Number.isFinite(y) ? y : 0 };
    }
    function defaultBackgroundGeometry() {
        return { width: 0, height: 0, offsetX: 0, offsetY: 0 };
    }
    /** 背景对象形态的摆放字段：width/height 非正数按「原图自然尺寸」处理。 */
    function normalizeBackgroundGeometry(raw) {
        const value = raw && typeof raw === "object"
            ? raw
            : {};
        const width = Number(value.width);
        const height = Number(value.height);
        const offsetX = Number(value.offsetX);
        const offsetY = Number(value.offsetY);
        return {
            width: Number.isFinite(width) && width > 0 ? width : 0,
            height: Number.isFinite(height) && height > 0 ? height : 0,
            offsetX: Number.isFinite(offsetX) ? offsetX : 0,
            offsetY: Number.isFinite(offsetY) ? offsetY : 0,
        };
    }
    function sameBackgroundGeometry(a, b) {
        return a.width === b.width && a.height === b.height && a.offsetX === b.offsetX && a.offsetY === b.offsetY;
    }
    /** 背景（声明/存储/插件传入）可能是字符串（原图居中）或对象（显式尺寸与摆放）。 */
    function readBackgroundSpec(raw) {
        if (raw && typeof raw === "object") {
            const source = raw;
            return {
                src: typeof source.src === "string" ? source.src : "",
                geometry: normalizeBackgroundGeometry(raw),
            };
        }
        return { src: typeof raw === "string" ? raw : "", geometry: defaultBackgroundGeometry() };
    }
    function illustrationBackground() {
        const image = byId("immersiveStageImage");
        if (image && !image.hidden && image.getAttribute("src"))
            return image.getAttribute("src") || "";
        return "";
    }
    function buildMemberMarkers(room) {
        const members = (room?.members || []).filter((member) => Boolean(memberCard(member).name || member.username));
        const palette = ["#c8a35a", "#6fa8dc", "#93c47d", "#e06666", "#8e7cc3", "#76a5af", "#f6b26b", "#a64d79"];
        return members.slice(0, 12).map((member, index) => {
            const card = memberCard(member);
            return {
                id: String(member.user_id ?? index),
                label: String(card.name || member.username || `玩家 ${index + 1}`),
                x: (index % 4 - 1.5) * 112,
                y: (Math.floor(index / 4) - 1) * 112,
                color: palette[index % palette.length] || "#c8a35a",
                avatar: String(card.avatar || member.avatar || ""),
                member: true,
            };
        });
    }
    function stageView() {
        const key = stageStorageKey();
        const cached = stageViews.get(key);
        if (cached)
            return cached;
        const room = activeRoom();
        const stored = parseStageState(readStore(stageStorageKey()));
        const declared = room?.stage && typeof room.stage === "object" ? room.stage : null;
        const markers = Array.isArray(declared?.markers) && declared.markers.length
            ? declared.markers
            : Array.isArray(stored?.markers) && stored.markers.length
                ? stored.markers
                : buildMemberMarkers(room);
        let backgroundSpec = readBackgroundSpec(declared?.background);
        if (!backgroundSpec.src)
            backgroundSpec = readBackgroundSpec(stored?.background);
        if (!backgroundSpec.src)
            backgroundSpec = readBackgroundSpec(illustrationBackground());
        const view = {
            background: backgroundSpec.src,
            backgroundGeometry: backgroundSpec.geometry,
            gridSize: clamp(Number(declared?.grid_size || stored?.grid_size || 64), STAGE_GRID_MIN, STAGE_GRID_MAX),
            gridOffset: normalizeGridOffset(declared?.grid_offset || stored?.grid_offset),
            markers,
        };
        stageViews.set(key, view);
        return view;
    }
    function invalidateStageView() {
        if (roomId)
            stageViews.delete(stageStorageKey());
    }
    /** 房间被删除或被移出：丢弃该房间的布局、镜头、舞台与滚动缓存，防止旧地图复用。 */
    function forgetRoom(id) {
        const roomKey = String(id || "").trim();
        if (!roomKey)
            return;
        sessionLayouts.delete(roomKey);
        cameras.delete(stageStorageKey(roomKey));
        stageViews.delete(stageStorageKey(roomKey));
        chatScroll.delete(roomKey);
        try {
            localStorage.removeItem(stageStorageKey(roomKey));
        }
        catch {
            // 隐私模式下不可写，忽略即可。
        }
    }
    function camera() {
        const key = stageStorageKey();
        const existing = cameras.get(key);
        if (existing)
            return existing;
        const next = { x: 0, y: 0, zoom: 1 };
        cameras.set(key, next);
        return next;
    }
    function loadBackground(url) {
        // 切场景/重导地图时的两个坑，这里一起堵：
        // 1) 「先清后载」会在新图解码前留下一帧空底图（旧场景棋子 + 黑底）；
        // 2) 连续切换场景时，先发出的旧 Image.onload 晚到会覆盖新背景。
        // 用代际号判定 + 新图 onload 才替换旧图，旧图保留到新图就绪。
        if (backgroundUrl === url && (backgroundPending || (retryBackgroundAt ? performance.now() < retryBackgroundAt : backgroundImage)))
            return;
        retryBackgroundAt = 0;
        if (!url) {
            // 没有底图（空场景/纯网格场景）时，只有「原本有图」才需要重画一次。
            // 无条件 drawStage() 会让 drawStage → loadBackground("") → drawStage
            // 无限递归，栈溢出后整块画布与插件挂载都会被掐死。
            const hadBackground = Boolean(backgroundUrl || backgroundImage || backgroundPending);
            backgroundGeneration += 1;
            backgroundPending = null;
            backgroundImage = null;
            backgroundUrl = "";
            if (hadBackground)
                drawStage();
            return;
        }
        // The previous visibility mask must never be used for a new player projection.
        if (backgroundUrl.includes("/map/vision.png") || url.includes("/map/vision.png"))
            backgroundImage = null;
        const generation = ++backgroundGeneration;
        backgroundUrl = url;
        const image = new Image();
        backgroundPending = image;
        image.onload = () => {
            if (generation !== backgroundGeneration)
                return; // 过期图：丢弃
            backgroundImage = image;
            backgroundPending = null;
            if (url.includes("/exploration/"))
                fitStage();
            else
                drawStage();
        };
        image.onerror = () => {
            if (generation !== backgroundGeneration)
                return;
            backgroundPending = null;
            // A redraw from here would immediately start another failing request.
            retryBackgroundAt = performance.now() + 1500;
        };
        image.src = url;
    }
    function drawGrid(context, width, height, cam, gridSize, gridOffset) {
        const left = (-width / 2 - cam.x) / cam.zoom;
        const right = (width / 2 - cam.x) / cam.zoom;
        const top = (-height / 2 - cam.y) / cam.zoom;
        const bottom = (height / 2 - cam.y) / cam.zoom;
        // 格线以标定原点为基准，而不是固定从世界 (0, 0) 起算。
        const startX = gridOffset.x + Math.floor((left - gridOffset.x) / gridSize) * gridSize;
        const startY = gridOffset.y + Math.floor((top - gridOffset.y) / gridSize) * gridSize;
        const columns = Math.min(400, Math.ceil((right - left) / gridSize) + 2);
        const rowsCount = Math.min(400, Math.ceil((bottom - top) / gridSize) + 2);
        context.lineWidth = 1 / cam.zoom;
        context.strokeStyle = "rgba(255, 255, 255, 0.10)";
        context.beginPath();
        for (let index = 0; index <= columns; index += 1) {
            const x = startX + index * gridSize;
            context.moveTo(x, top);
            context.lineTo(x, bottom);
        }
        for (let index = 0; index <= rowsCount; index += 1) {
            const y = startY + index * gridSize;
            context.moveTo(left, y);
            context.lineTo(right, y);
        }
        context.stroke();
    }
    function drawMarkers(context, markers, zoom) {
        markers.forEach((marker) => {
            const x = Number(marker.x) || 0;
            const y = Number(marker.y) || 0;
            const radius = 22;
            context.beginPath();
            context.arc(x, y, radius, 0, Math.PI * 2);
            context.fillStyle = marker.color || "#c8a35a";
            context.fill();
            context.lineWidth = 2 / zoom;
            context.strokeStyle = "rgba(0, 0, 0, 0.45)";
            context.stroke();
            context.fillStyle = "#101010";
            context.font = `700 ${Math.round(13 / Math.max(0.6, zoom))}px "Segoe UI", sans-serif`;
            context.textAlign = "center";
            context.textBaseline = "middle";
            context.fillText(String(marker.label || "?").slice(0, 1), x, y);
            if (zoom >= 0.7) {
                context.font = `600 ${Math.round(11 / zoom)}px "Segoe UI", sans-serif`;
                context.fillStyle = "rgba(245, 240, 226, 0.92)";
                context.fillText(String(marker.label || ""), x, y + radius + 14 / zoom);
            }
        });
    }
    function drawStage() {
        if (!canvas || !stageContext)
            return;
        const host = byId("wsStageHost");
        if (!host)
            return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const width = canvas.width / dpr;
        const height = canvas.height / dpr;
        if (width <= 0 || height <= 0)
            return;
        const cam = camera();
        const view = stageView();
        loadBackground(view.background);
        stageContext.setTransform(dpr, 0, 0, dpr, 0, 0);
        stageContext.clearRect(0, 0, width, height);
        stageContext.fillStyle = "#0d1114";
        stageContext.fillRect(0, 0, width, height);
        stageContext.save();
        stageContext.translate(width / 2 + cam.x, height / 2 + cam.y);
        stageContext.scale(cam.zoom, cam.zoom);
        if (backgroundImage && backgroundImage.complete && backgroundImage.naturalWidth > 0) {
            const geometry = view.backgroundGeometry;
            const drawWidth = geometry.width > 0 ? geometry.width : backgroundImage.naturalWidth;
            const drawHeight = geometry.height > 0 ? geometry.height : backgroundImage.naturalHeight;
            stageContext.globalAlpha = 0.92;
            // 背景对象带尺寸/偏移时按其摆放绘制；缺省保持原图原始像素居中于世界原点。
            stageContext.drawImage(backgroundImage, geometry.offsetX - drawWidth / 2, geometry.offsetY - drawHeight / 2, drawWidth, drawHeight);
            stageContext.globalAlpha = 1;
        }
        if (showGrid)
            drawGrid(stageContext, width, height, cam, view.gridSize, view.gridOffset);
        // 插件挂载后棋子由插件绘制；核心只保留背景与网格，避免占位标记与 token 重影。
        if (!stagePlugin)
            drawMarkers(stageContext, view.markers, cam.zoom);
        stageContext.restore();
        const zoomLabel = byId("wsZoomLabel");
        if (zoomLabel)
            zoomLabel.textContent = `${Math.round(cam.zoom * 100)}%`;
    }
    function resizeStage() {
        if (!canvas)
            return;
        const host = byId("wsStageHost");
        if (!host)
            return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        const width = Math.max(1, Math.round(host.clientWidth));
        const height = Math.max(1, Math.round(host.clientHeight));
        if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
            canvas.width = Math.round(width * dpr);
            canvas.height = Math.round(height * dpr);
            if (floating && backgroundImage && width > 1 && height > 1)
                fitStage();
        }
        drawStage();
        emitPluginEvent("resize", {
            width,
            height,
            ...camera(),
            gridSize: stageView().gridSize,
            gridOffset: { ...stageView().gridOffset },
        });
    }
    function ensureStage() {
        if (layout !== "canvas" && !floating)
            return;
        const host = byId("wsStageHost");
        if (!host)
            return;
        if (!canvas) {
            canvas = document.createElement("canvas");
            canvas.className = "ws-stage-canvas";
            canvas.setAttribute("aria-label", "地图画布");
            host.insertBefore(canvas, host.firstChild);
            stageContext = canvas.getContext("2d");
            bindStageEvents();
            if (typeof ResizeObserver !== "undefined") {
                stageObserver = new ResizeObserver(() => resizeStage());
                stageObserver.observe(host);
            }
        }
        resizeStage();
        // Share only this mount's manifest. A layout or room change checks permissions again.
        const manifest = roomId ? TrpgApi.get('/api/rooms/' + encodeURIComponent(roomId) + '/ui') : null;
        void ensureStagePlugin(manifest);
        if (!floating)
            void ensureRailPlugin(manifest);
    }
    function destroyStage() {
        destroyStagePlugin();
        destroyRailPlugin();
        setStageEmptyHint(false);
        if (stageObserver) {
            stageObserver.disconnect();
            stageObserver = null;
        }
        if (canvas)
            canvas.remove();
        canvas = null;
        stageContext = null;
        backgroundImage = null;
        backgroundPending = null;
        backgroundGeneration += 1;
        backgroundUrl = "";
        retryBackgroundAt = 0;
        dragging = false;
        if (cameraFrame)
            window.cancelAnimationFrame(cameraFrame);
        cameraFrame = 0;
    }
    // ---------------------------------------------------------------- 插件宿主
    function emitPluginEvent(type, payload) {
        // 事件总线广播给全部在挂插件（舞台 / 右栏），各自按需订阅。
        for (const plugin of [stagePlugin, railPlugin]) {
            const handlers = plugin?.handlers.get(type);
            if (!handlers)
                continue;
            handlers.forEach((handler) => {
                try {
                    handler(payload);
                }
                catch (error) {
                    console.warn("workspace plugin handler failed", type, error);
                }
            });
        }
    }
    function notifyCamera() {
        emitPluginEvent("camera", { ...camera() });
    }
    function scheduleCameraDraw() {
        if (cameraFrame)
            return;
        cameraFrame = window.requestAnimationFrame(() => {
            cameraFrame = 0;
            drawStage();
            notifyCamera();
        });
    }
    function destroyStagePlugin(invalidate = true) {
        if (invalidate)
            pluginRequestSeq += 1;
        if (stagePlugin?.instance?.destroy) {
            try {
                stagePlugin.instance.destroy();
            }
            catch (error) {
                console.warn("workspace plugin destroy failed", error);
            }
        }
        if (stagePlugin?.el)
            stagePlugin.el.remove();
        stagePlugin = null;
    }
    function destroyRailPlugin(invalidate = true) {
        if (invalidate)
            railRequestSeq += 1;
        if (railPlugin?.instance?.destroy) {
            try {
                railPlugin.instance.destroy();
            }
            catch (error) {
                console.warn("workspace rail plugin destroy failed", error);
            }
        }
        if (railPlugin?.el)
            railPlugin.el.remove();
        railPlugin = null;
    }
    function setStageEmptyHint(visible) {
        const hint = byId("wsStageEmpty");
        if (hint)
            hint.hidden = !visible;
    }
    function loadRoomAsset({ type, url }) {
        if (!url || (type !== "script" && type !== "style"))
            return;
        // Slots may share a URL or declare different files for the same plugin.
        const key = type + ":" + url;
        if (pluginAssets.has(key))
            return pluginAssets.get(key);
        const script = type === "script";
        const task = new Promise((resolve, reject) => {
            const node = document.createElement(script ? "script" : "link");
            if (script) {
                node.async = false;
                node.src = url;
            }
            else {
                node.rel = "stylesheet";
                node.href = url;
            }
            node.dataset.pluginAsset = url;
            node.onload = () => resolve();
            node.onerror = () => {
                node.remove();
                pluginAssets.delete(key);
                // A missing optional style still allows the stage to mount.
                if (script)
                    reject(new Error("plugin asset failed: " + url));
                else
                    resolve();
            };
            document.head.appendChild(node);
        });
        pluginAssets.set(key, task);
        return task;
    }
    function loadPluginAssets(assets) {
        const list = Array.isArray(assets) ? assets : [];
        return Promise.all(list.filter(a => a?.type === "style").concat(list.filter(a => a?.type === "script")).map(loadRoomAsset));
    }
    function setBaseStage(view) {
        const current = stageView();
        let changed = false;
        if (typeof view.background === "string" || (view.background && typeof view.background === "object")) {
            // 字符串 = 原图原始像素居中于世界原点；对象 = 显式尺寸/摆放，缺省字段与字符串等价。
            const spec = readBackgroundSpec(view.background);
            if (spec.src !== current.background || !sameBackgroundGeometry(spec.geometry, current.backgroundGeometry)) {
                current.background = spec.src;
                current.backgroundGeometry = spec.geometry;
                changed = true;
            }
        }
        if (Number.isFinite(view.gridSize)) {
            const grid = clamp(Number(view.gridSize), STAGE_GRID_MIN, STAGE_GRID_MAX);
            if (grid !== current.gridSize) {
                current.gridSize = grid;
                changed = true;
            }
        }
        if (view.gridOffset !== undefined) {
            const offset = normalizeGridOffset(view.gridOffset);
            if (offset.x !== current.gridOffset.x || offset.y !== current.gridOffset.y) {
                current.gridOffset = offset;
                changed = true;
            }
        }
        if (!changed)
            return;
        writeStore(stageStorageKey(), JSON.stringify({
            // 默认摆放存纯字符串（与旧数据同形）；带尺寸/偏移时存对象形态，重载后原样恢复。
            background: sameBackgroundGeometry(current.backgroundGeometry, defaultBackgroundGeometry())
                ? current.background
                : { src: current.background, ...current.backgroundGeometry },
            grid_size: current.gridSize,
            grid_offset: current.gridOffset,
            markers: current.markers,
        }));
        // Grid/offset edits reuse the current image. Map revisions have their own URL.
        drawStage();
        emitPluginEvent("stage", {
            gridSize: current.gridSize,
            background: current.background,
            backgroundGeometry: { ...current.backgroundGeometry },
            gridOffset: { ...current.gridOffset },
        });
    }
    function stageSize() {
        const host = byId("wsStageHost");
        return { width: host?.clientWidth || 0, height: host?.clientHeight || 0 };
    }
    function createPluginContext(payload, slot, handlers) {
        const room = activeRoom();
        return {
            room: {
                id: roomId,
                name: room?.name,
                ruleset_id: payload.ruleset_id,
                members: room?.members || [],
            },
            ruleset_id: payload.ruleset_id,
            user: {
                id: currentUserId(),
                name: String(window.currentUser?.username || ""),
                role: String(window.currentUser?.role || "USER"),
            },
            permissions: Array.isArray(payload.permissions) ? [...payload.permissions] : [],
            assets: Array.isArray(slot.assets) ? [...slot.assets] : [],
            events: {
                on(type, handler) {
                    let bucket = handlers.get(type);
                    if (!bucket) {
                        bucket = new Set();
                        handlers.set(type, bucket);
                    }
                    bucket.add(handler);
                    return () => {
                        bucket?.delete(handler);
                    };
                },
            },
            getCamera: () => ({ ...camera() }),
            setCamera: (next) => {
                const cam = camera();
                if (Number.isFinite(next.x))
                    cam.x = next.x;
                if (Number.isFinite(next.y))
                    cam.y = next.y;
                if (Number.isFinite(next.zoom))
                    cam.zoom = clamp(next.zoom, floating ? 0.06 : 0.25, 3);
                drawStage();
                notifyCamera();
            },
            panBy: (dx, dy) => {
                if (!Number.isFinite(dx) || !Number.isFinite(dy))
                    return;
                const cam = camera();
                cam.x += dx;
                cam.y += dy;
                scheduleCameraDraw();
            },
            zoomAt: (factor, clientX, clientY) => {
                if (!Number.isFinite(factor) || factor <= 0)
                    return;
                zoomStage(camera().zoom * factor, clientX, clientY);
            },
            worldToScreen: (x, y) => {
                const cam = camera();
                const size = stageSize();
                return {
                    x: size.width / 2 + cam.x + x * cam.zoom,
                    y: size.height / 2 + cam.y + y * cam.zoom,
                };
            },
            screenToWorld: (x, y) => {
                const cam = camera();
                const size = stageSize();
                return {
                    x: (x - size.width / 2 - cam.x) / cam.zoom,
                    y: (y - size.height / 2 - cam.y) / cam.zoom,
                };
            },
            getViewport: () => {
                const cam = camera();
                const size = stageSize();
                const view = stageView();
                return {
                    width: size.width,
                    height: size.height,
                    zoom: cam.zoom,
                    gridSize: view.gridSize,
                    gridOffset: { ...view.gridOffset },
                    gridVisible: showGrid,
                    camera: { ...cam },
                };
            },
            getGridSize: () => stageView().gridSize,
            setBaseStage,
            notify: (message, type) => {
                window.showNotification?.(message, type || "info");
            },
        };
    }
    async function ensureStagePlugin(manifest) {
        if ((layout !== "canvas" && !floating) || !roomId) {
            destroyStagePlugin();
            return;
        }
        const seq = ++pluginRequestSeq;
        try {
            const response = await manifest;
            if (seq !== pluginRequestSeq)
                return;
            const payload = response?.success ? response.data : null;
            const slots = payload && Array.isArray(payload.slots) ? payload.slots : [];
            const stages = slots
                .filter((item) => item.slot === "room.stage.primary")
                .sort((left, right) => Number(right.priority || 0) - Number(left.priority || 0));
            // The floating investigation view (including its expanded state) has
            // its own renderer. Only an explicit canvas opens tabletop tools.
            const tabletop = stages.find(item => item.layout?.surface !== "investigation");
            const slot = (floating ? stages.find(item => item.layout?.surface === "investigation") : tabletop) || stages[0];
            const tools = byId("wsMiniTools");
            if (tools)
                tools.hidden = !floating;
            if (!payload || !slot) {
                destroyStagePlugin(false);
                // 没有地图插件（如 veil-map 未启用）时给空画布提示，而不是黑屏。
                setStageEmptyHint(true);
                window.roomArrival?.ready(roomId, "map");
                return;
            }
            if (stagePlugin?.pluginId === slot.plugin_id && stagePlugin.el.isConnected) {
                return;
            }
            destroyStagePlugin(false);
            await loadPluginAssets(slot.assets);
            if (seq !== pluginRequestSeq || (layout !== "canvas" && !floating))
                return;
            const host = byId("wsStageHost");
            if (!host)
                return;
            const el = document.createElement("div");
            el.className = "ws-plugin-stage";
            el.dataset.pluginId = slot.plugin_id;
            host.appendChild(el);
            const handlers = new Map();
            stagePlugin = { pluginId: slot.plugin_id, el, instance: null, handlers };
            const module = window.TrpgStagePlugins?.[slot.plugin_id];
            const mount = module?.[slot.mount] || module?.mount;
            if (typeof mount !== "function") {
                throw new Error(`plugin mount missing: ${slot.plugin_id}.${slot.mount}`);
            }
            const instance = mount(el, createPluginContext(payload, slot, handlers)) || null;
            stagePlugin = { pluginId: slot.plugin_id, el, instance, handlers };
            if (slot.layout?.surface !== "investigation")
                window.roomArrival?.ready(roomId, "map");
            setStageEmptyHint(false);
            drawStage();
            emitPluginEvent("combat", combatState);
            emitPluginEvent("members", activeRoom());
            emitPluginEvent("resize", {
                width: stageSize().width,
                height: stageSize().height,
                ...camera(),
            });
        }
        catch (error) {
            console.warn("workspace stage plugin failed", error);
            if (seq === pluginRequestSeq) {
                window.roomArrival?.ready(roomId, "map", true);
                destroyStagePlugin(false);
                drawStage();
                if (!pluginNotified.has(roomId)) {
                    pluginNotified.add(roomId);
                    window.showNotification?.("地图插件加载失败，已回退到基础画布。", "error");
                }
            }
        }
    }
    /**
     * 右侧栏插件（``room.rail.right`` 槽）：dnd5e-vtt 战桌面板等。
     * 与舞台插件共用同一条房间 UI 声明接口与资产加载路径；没有声明该槽的
     * 房间保持核心三 tab 侧栏，不做任何 DOM 变更。
     */
    async function ensureRailPlugin(manifest) {
        if (layout !== "canvas" || !roomId) {
            destroyRailPlugin();
            return;
        }
        const seq = ++railRequestSeq;
        try {
            const response = await manifest;
            if (seq !== railRequestSeq)
                return;
            const payload = response?.success ? response.data : null;
            const slots = payload && Array.isArray(payload.slots) ? payload.slots : [];
            const slot = slots
                .filter((item) => item.slot === "room.rail.right")
                .sort((left, right) => Number(right.priority || 0) - Number(left.priority || 0))[0];
            if (!payload || !slot) {
                destroyRailPlugin(false);
                return;
            }
            if (railPlugin?.pluginId === slot.plugin_id && railPlugin.el.isConnected) {
                return;
            }
            destroyRailPlugin(false);
            await loadPluginAssets(slot.assets);
            if (seq !== railRequestSeq || layout !== "canvas")
                return;
            const body = bodyElement();
            if (!body)
                return;
            const el = document.createElement("div");
            el.className = "ws-chrome ws-plugin-rail";
            el.dataset.pluginId = slot.plugin_id;
            body.appendChild(el);
            const handlers = new Map();
            railPlugin = { pluginId: slot.plugin_id, el, instance: null, handlers };
            const module = window.TrpgStagePlugins?.[slot.plugin_id];
            const mount = module?.[slot.mount] || module?.mount;
            if (typeof mount !== "function") {
                throw new Error(`plugin mount missing: ${slot.plugin_id}.${slot.mount}`);
            }
            const instance = mount(el, createPluginContext(payload, slot, handlers)) || null;
            railPlugin = { pluginId: slot.plugin_id, el, instance, handlers };
            emitPluginEvent("combat", combatState);
            emitPluginEvent("members", activeRoom());
        }
        catch (error) {
            console.warn("workspace rail plugin failed", error);
            if (seq === railRequestSeq) {
                destroyRailPlugin(false);
                if (!railNotified.has(roomId)) {
                    railNotified.add(roomId);
                    window.showNotification?.("战桌面板加载失败，已回退到基础侧栏。", "error");
                }
            }
        }
    }
    function zoomStage(next, clientX, clientY) {
        const cam = camera();
        const host = byId("wsStageHost");
        const clamped = clamp(next, floating ? 0.06 : 0.25, 3);
        if (host && Number.isFinite(clientX) && Number.isFinite(clientY)) {
            const rect = host.getBoundingClientRect();
            const width = rect.width;
            const height = rect.height;
            const localX = Number(clientX) - rect.left - width / 2;
            const localY = Number(clientY) - rect.top - height / 2;
            const ratio = clamped / cam.zoom;
            cam.x = localX - (localX - cam.x) * ratio;
            cam.y = localY - (localY - cam.y) * ratio;
        }
        cam.zoom = clamped;
        scheduleCameraDraw();
    }
    function fitStage() {
        const host = byId("wsStageHost");
        const view = stageView();
        const cam = camera();
        if (host && backgroundImage && (floating || view.background.includes("/exploration/") || view.markers.length === 0) && host.clientWidth && host.clientHeight) {
            cam.x = cam.y = 0;
            cam.zoom = clamp(Math.min(host.clientWidth / backgroundImage.naturalWidth, host.clientHeight / backgroundImage.naturalHeight), floating ? 0.06 : 0.25, 1.6);
            drawStage();
            notifyCamera();
            return;
        }
        if (!host || view.markers.length === 0) {
            cam.x = 0;
            cam.y = 0;
            cam.zoom = 1;
            drawStage();
            return;
        }
        const xs = view.markers.map((marker) => Number(marker.x) || 0);
        const ys = view.markers.map((marker) => Number(marker.y) || 0);
        const minX = Math.min(...xs) - 96;
        const maxX = Math.max(...xs) + 96;
        const minY = Math.min(...ys) - 96;
        const maxY = Math.max(...ys) + 96;
        const centerX = (minX + maxX) / 2;
        const centerY = (minY + maxY) / 2;
        const zoom = clamp(Math.min(host.clientWidth / (maxX - minX), host.clientHeight / (maxY - minY)), 0.25, 1.6);
        cam.zoom = zoom;
        cam.x = -centerX * zoom;
        cam.y = -centerY * zoom;
        drawStage();
        notifyCamera();
    }
    function bindStageEvents() {
        if (!canvas)
            return;
        canvas.addEventListener("wheel", (event) => {
            event.preventDefault();
            const factor = event.deltaY < 0 ? 1.12 : 0.89;
            zoomStage(camera().zoom * factor, event.clientX, event.clientY);
        }, { passive: false });
        canvas.addEventListener("pointerdown", (event) => {
            if (event.button !== 0)
                return;
            dragging = true;
            dragStartX = event.clientX;
            dragStartY = event.clientY;
            const cam = camera();
            dragCameraX = cam.x;
            dragCameraY = cam.y;
            canvas?.setPointerCapture(event.pointerId);
            canvas?.classList.add("is-dragging");
        });
        canvas.addEventListener("pointermove", (event) => {
            if (!dragging)
                return;
            const cam = camera();
            cam.x = dragCameraX + (event.clientX - dragStartX);
            cam.y = dragCameraY + (event.clientY - dragStartY);
            scheduleCameraDraw();
        });
        const endDrag = (event) => {
            if (!dragging)
                return;
            dragging = false;
            canvas?.releasePointerCapture?.(event.pointerId);
            canvas?.classList.remove("is-dragging");
        };
        canvas.addEventListener("pointerup", endDrag);
        canvas.addEventListener("pointercancel", endDrag);
    }
    function ensureLayoutPopover() {
        const existing = byId("wsLayoutPopover");
        if (existing)
            return existing;
        const popover = document.createElement("div");
        popover.id = "wsLayoutPopover";
        popover.className = "ws-layout-popover";
        popover.hidden = true;
        popover.innerHTML = `
            <strong class="ws-popover-title">主视图布局</strong>
            <div class="ws-layout-choices" role="group" aria-label="主视图布局">
                <button type="button" data-ws-layout="canvas">画布</button>
                <button type="button" data-ws-layout="conversation">聊天</button>
            </div>
            <div class="ws-layout-scopes" role="group" aria-label="布局覆盖范围">
                <button type="button" data-ws-scope="session">仅本次会话</button>
                <button type="button" data-ws-scope="room">当前房间</button>
                <button type="button" data-ws-scope="default">我的默认</button>
            </div>
            <p class="ws-popover-hint" id="wsLayoutPopoverHint">仅本次会话：刷新或重进房间后失效。</p>
        `;
        document.body.appendChild(popover);
        popover.addEventListener("click", (event) => {
            const target = event.target;
            const layoutButton = target?.closest("[data-ws-layout]");
            if (layoutButton?.dataset.wsLayout) {
                setLayout({ layout: layoutButton.dataset.wsLayout, scope: activeScope });
                updateLayoutControls();
                return;
            }
            const scopeButton = target?.closest("[data-ws-scope]");
            if (scopeButton?.dataset.wsScope) {
                activeScope = scopeButton.dataset.wsScope;
                updateLayoutControls();
                const hint = byId("wsLayoutPopoverHint");
                if (hint)
                    hint.textContent = byId("wsLayoutScopeHint")?.textContent || "";
            }
        });
        return popover;
    }
    function openLayoutPopover(anchor) {
        const popover = ensureLayoutPopover();
        updateLayoutControls();
        const hint = byId("wsLayoutPopoverHint");
        if (hint)
            hint.textContent = byId("wsLayoutScopeHint")?.textContent || "";
        popover.hidden = false;
        const rect = anchor.getBoundingClientRect();
        const width = 260;
        const height = popover.offsetHeight || 170;
        const below = rect.bottom + 8;
        const top = below + height > window.innerHeight - 8
            ? Math.max(8, rect.top - height - 8)
            : below;
        popover.style.top = `${top}px`;
        popover.style.left = `${clamp(rect.right - width, 8, Math.max(8, window.innerWidth - width - 8))}px`;
    }
    function closeLayoutPopover() {
        const popover = byId("wsLayoutPopover");
        if (popover)
            popover.hidden = true;
    }
    // New rows, streaming edits and media loads share a single read/write pass.
    const dirtyMessages = new Set();
    let decorationFrame = 0;
    let decorateAll = false;
    function scheduleMessageDecoration(message) {
        if (layout !== "canvas")
            return;
        if (!message)
            decorateAll = true;
        else if (!decorateAll)
            dirtyMessages.add(message);
        if (!decorationFrame)
            decorationFrame = window.requestAnimationFrame(decorateMessages);
    }
    function onMessageChanges(records) {
        if (layout !== "canvas" || decorateAll)
            return;
        for (const record of records) {
            const target = record.target.nodeType === Node.ELEMENT_NODE ? record.target : record.target.parentElement;
            if (!target || target.closest(".ws-message-toggle"))
                continue;
            const message = target.closest(".message");
            if (message) {
                // Creating/removing our own control must never queue another frame.
                if (record.type === "childList" &&
                    [...record.addedNodes, ...record.removedNodes].every(node => node.classList?.contains("ws-message-toggle")))
                    continue;
                scheduleMessageDecoration(message);
                continue;
            }
            for (const node of record.addedNodes) {
                if (node.nodeType !== Node.ELEMENT_NODE)
                    continue;
                if (node.matches(".message"))
                    scheduleMessageDecoration(node);
                else
                    node.querySelectorAll(".message").forEach(scheduleMessageDecoration);
            }
        }
    }
    function updateToggle(button, content) {
        const expanded = content.classList.contains("is-expanded");
        const label = (expanded ? "收起" : "展开") + (content.classList.contains("ws-thinking-content") ? "思考" : "全文");
        if (button.textContent !== label)
            button.textContent = label;
        button.setAttribute("aria-expanded", String(expanded));
    }
    function toggleMessage() {
        const content = this.closest(".message")?.querySelector(".message-content");
        if (!content)
            return;
        content.classList.toggle("is-expanded");
        updateToggle(this, content);
        const chat = byId("chatHistory");
        if (chat && chatScroll.get(roomId)?.bottom)
            chat.scrollTop = chat.scrollHeight;
    }
    function decorateMessages() {
        decorationFrame = 0;
        const history = byId("chatHistory");
        const changes = [];
        if (history && layout === "canvas") {
            const messages = decorateAll ? history.querySelectorAll(".message") : dirtyMessages;
            for (const message of messages) {
                if (!history.contains(message))
                    continue;
                const content = message.querySelector(".message-content");
                if (!content)
                    continue;
                const thinking = message.classList.contains("thinking") || message.dataset.messageType === "thinking";
                const long = !thinking && content.scrollHeight > (parseFloat(window.getComputedStyle(content).lineHeight) || 26) * 10 + 8;
                changes.push({ message, content, thinking, long });
            }
        }
        dirtyMessages.clear();
        decorateAll = false;
        for (const { message, content, thinking, long } of changes) {
            const container = message.querySelector(".message-content-container") || message;
            let toggle = container.querySelector(":scope > .ws-message-toggle");
            content.classList.toggle("ws-long-message", long);
            content.classList.toggle("ws-thinking-content", thinking);
            if (!long && !thinking) {
                content.classList.remove("is-expanded");
                toggle?.remove();
                continue;
            }
            if (!toggle) {
                toggle = document.createElement("button");
                toggle.type = "button";
                toggle.className = "ws-message-toggle";
                toggle.addEventListener("click", toggleMessage);
                container.appendChild(toggle);
            }
            updateToggle(toggle, content);
        }
    }
    async function onRoomChanged(room) {
        const seq = ++roomChangeSeq;
        workspaceUser = currentUserId();
        const nextRoomId = String(room?.id || "");
        if (nextRoomId !== roomId) {
            destroyStage();
            roomId = nextRoomId;
            sidebarTouched = false;
            panel = "chat";
            overlayOpen = false;
            drawer = "collapsed";
            activeScope = "session";
            combatState = null;
            const body = bodyElement();
            if (body)
                body.dataset.roomPanel = "chat";
            updatePanelTabs();
        }
        if (!room) {
            spec = null;
            loadMini(null);
            applyLayout("conversation");
            refreshTopbar(null);
            syncDmOnlyTools();
            return;
        }
        // The transport shares this in-flight read with the dice table. Never apply a stale response.
        const response = await TrpgApi.get("/api/rulesets?view=play").catch(() => null);
        if (seq !== roomChangeSeq || workspaceUser !== currentUserId())
            return;
        if (response?.success && Array.isArray(response.data))
            rows = response.data;
        userSidebarWidth = Number(readStore(sidebarWidthKey())) || 0;
        const primary = specFor(roomRulesetId(room));
        spec = primary?.detail?.optional_canvas || primary;
        loadMini(room);
        applyLayout(resolveLayout(room));
        if (!floating && layout !== "canvas")
            window.roomArrival?.ready(roomId, "map");
        refreshTopbar(room);
        syncDmOnlyTools();
    }
    async function refresh() {
        await onRoomChanged(activeRoom());
    }
    function bindStaticEvents() {
        bindMini();
        window.addEventListener("trpg:room-changed", (event) => {
            const detail = event.detail;
            if (roomId && roomId === String(detail?.room?.id || "")) {
                destroyStagePlugin();
                destroyRailPlugin();
            }
            void onRoomChanged(detail?.room || null);
        });
        window.addEventListener("trpg:user-changed", () => {
            if (workspaceUser && workspaceUser !== currentUserId()) {
                roomChangeSeq++;
                rows = [];
                spec = null;
                destroyStage();
            }
            syncDmOnlyTools();
        });
        window.addEventListener("trpg:room-meta", (event) => {
            const detail = event.detail;
            syncDmOnlyTools();
            if (layout === "canvas" || floating) {
                refreshTopbar(detail?.room || activeRoom());
                emitPluginEvent("members", detail?.room || activeRoom());
            }
        });
        window.addEventListener("trpg:room-members-rendered", () => {
            invalidateStageView();
            if (layout === "canvas" || floating) {
                refreshTopbar(activeRoom());
                drawStage();
                emitPluginEvent("members", activeRoom());
            }
        });
        window.addEventListener("trpg:room-presence", (event) => {
            const detail = event.detail;
            if (layout === "canvas" || floating) {
                renderOnline(activeRoom(), detail);
                emitPluginEvent("members", activeRoom());
            }
        });
        window.addEventListener("trpg:combat-changed", (event) => {
            const detail = event.detail;
            combatState = detail?.state || null;
            if (layout === "canvas" || floating) {
                renderTurnCapsule();
                emitPluginEvent("combat", combatState);
            }
        });
        window.addEventListener("resize", () => {
            if (miniKey && layout === "conversation") {
                const oldKey = miniKey;
                loadMini(activeRoom());
                if (oldKey !== miniKey)
                    applyLayout("conversation");
                else
                    placeMini();
                return;
            }
            if (layout !== "canvas")
                return;
            window.clearTimeout(resizeTimer);
            resizeTimer = window.setTimeout(() => {
                syncResponsiveState();
                updateLayoutControls();
                resizeStage();
            }, 120);
        });
        window.addEventListener("keydown", (event) => {
            if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === "c") {
                if (layout !== "canvas")
                    return;
                event.preventDefault();
                toggleChatOverlay();
                return;
            }
            if (event.key === "Escape") {
                if (floating && large && !document.fullscreenElement)
                    toggleLargeMap();
                closeLayoutPopover();
                if (layout !== "canvas")
                    return;
                if (overlayOpen) {
                    overlayOpen = false;
                    sidebarTouched = true;
                    syncResponsiveState();
                }
            }
        });
        byId("wsLayoutControl")?.addEventListener("click", (event) => {
            openLayoutPopover(event.currentTarget);
        });
        byId("wsLayoutFloat")?.addEventListener("click", (event) => {
            if (miniKey)
                setMiniHidden(false);
            else if (specFor(roomRulesetId(activeRoom()))?.detail?.optional_canvas) {
                setLayout({ layout: "canvas", scope: "session" });
            }
            else {
                openLayoutPopover(event.currentTarget);
            }
        });
        byId("wsSettingsButton")?.addEventListener("click", () => setPanel("settings"));
        byId("wsFullscreenButton")?.addEventListener("click", () => {
            if (document.fullscreenElement)
                void document.exitFullscreen();
            else
                void document.documentElement.requestFullscreen?.();
        });
        byId("wsSidebarToggle")?.addEventListener("click", () => toggleSidebar());
        byId("wsChatOverlayButton")?.addEventListener("click", () => toggleChatOverlay());
        byId("wsChatBackdrop")?.addEventListener("click", () => {
            overlayOpen = false;
            if (sizeMode === "narrow")
                drawer = "collapsed";
            syncResponsiveState();
        });
        byId("wsChatDrawerHandle")?.addEventListener("click", () => {
            drawer = drawer === "collapsed" ? "half" : drawer === "half" ? "full" : "collapsed";
            syncResponsiveState();
        });
        byId("wsChatDrawerHandle")?.addEventListener("keydown", (event) => {
            if (event.key !== "Enter" && event.key !== " ")
                return;
            event.preventDefault();
            drawer = drawer === "collapsed" ? "half" : drawer === "half" ? "full" : "collapsed";
            syncResponsiveState();
        });
        byId("wsSceneButton")?.addEventListener("click", () => {
            if (!isDm()) {
                window.showNotification?.("场景内容由模组（房主或房管）管理。", "info");
                return;
            }
            if (stagePlugin) {
                emitPluginEvent("tool", { tool: "scene" });
                return;
            }
            window.showNotification?.("场景切换将在地图插件接入后开放。", "info");
        });
        byId("wsZoomIn")?.addEventListener("click", () => zoomStage(camera().zoom * 1.15));
        byId("wsZoomOut")?.addEventListener("click", () => zoomStage(camera().zoom / 1.15));
        byId("wsZoomFit")?.addEventListener("click", fitStage);
        byId("wsStageFullscreen")?.addEventListener("click", () => {
            const host = byId("wsStageHost");
            if (document.fullscreenElement)
                void document.exitFullscreen();
            else
                void host?.requestFullscreen?.();
        });
        activeTool = "select";
        document.querySelectorAll("[data-ws-tool]").forEach((button) => {
            button.addEventListener("click", () => {
                const tool = String(button.dataset.wsTool || "");
                if (button.dataset.wsDmOnly === "true" && !isDm()) {
                    window.showNotification?.("场景内容由模组（房主或房管）添加，玩家不能放置棋子、墙体或地图物件。", "info");
                    return;
                }
                if (tool === "grid") {
                    showGrid = !showGrid;
                    button.classList.toggle("is-active", showGrid);
                    drawStage();
                    // 插件层（棋子/坐标）与网格可见性联动，需要主动重绘一次。
                    emitPluginEvent("grid", { visible: showGrid });
                    return;
                }
                if (tool !== "select" && tool !== "measure") {
                    if (stagePlugin && (tool === "fog" || tool === "light")) {
                        emitPluginEvent("tool", { tool: "scene" });
                        return;
                    }
                    if (stagePlugin && (tool === "token" || tool === "scene")) {
                        emitPluginEvent("tool", { tool });
                        return;
                    }
                    window.showNotification?.("该地图工具将在地图插件接入后开放。", "info");
                    return;
                }
                activeTool = tool;
                document.querySelectorAll("[data-ws-tool]").forEach((item) => {
                    if (item.dataset.wsTool !== "grid")
                        item.classList.toggle("is-active", item === button);
                });
            });
        });
        document.querySelectorAll("[data-ws-panel]").forEach((button) => {
            button.addEventListener("click", () => {
                const target = button.dataset.wsPanel;
                if (target === "chat" || target === "character" || target === "settings")
                    setPanel(target);
            });
        });
        document.querySelectorAll("#wsLayoutSettings [data-ws-layout], #wsSidebarSettings [data-ws-layout]").forEach((button) => {
            button.addEventListener("click", () => {
                const target = button.dataset.wsLayout;
                if (target === "canvas" || target === "conversation") {
                    setLayout({ layout: target, scope: activeScope });
                }
            });
        });
        document.querySelectorAll("#wsLayoutScopes [data-ws-scope]").forEach((button) => {
            button.addEventListener("click", () => {
                const target = button.dataset.wsScope;
                if (target === "session" || target === "room" || target === "default") {
                    activeScope = target;
                    updateLayoutControls();
                    const popoverHint = byId("wsLayoutPopoverHint");
                    if (popoverHint)
                        popoverHint.textContent = byId("wsLayoutScopeHint")?.textContent || "";
                }
            });
        });
        byId("wsSidebarWidth")?.addEventListener("input", (event) => {
            const input = event.target;
            if (!spec)
                return;
            userSidebarWidth = clamp(Number(input.value) || spec.sidebar.width, spec.sidebar.min_width, spec.sidebar.max_width);
            writeStore(sidebarWidthKey(), String(userSidebarWidth));
            applyWorkspaceVariables();
            syncResponsiveState();
            updateLayoutControls();
        });
        const resizer = byId("wsSidebarResizer");
        if (resizer) {
            resizer.addEventListener("pointerdown", (event) => {
                if (!spec || layout !== "canvas")
                    return;
                event.preventDefault();
                const startX = event.clientX;
                const startWidth = userSidebarWidth > 0 ? userSidebarWidth : spec.sidebar.width;
                resizer.setPointerCapture(event.pointerId);
                const move = (moveEvent) => {
                    const next = clamp(startWidth + (startX - moveEvent.clientX), spec.sidebar.min_width, spec.sidebar.max_width);
                    userSidebarWidth = next;
                    applyWorkspaceVariables();
                    syncResponsiveState();
                    updateLayoutControls();
                };
                const up = () => {
                    writeStore(sidebarWidthKey(), String(userSidebarWidth));
                    resizer.removeEventListener("pointermove", move);
                    resizer.removeEventListener("pointerup", up);
                };
                resizer.addEventListener("pointermove", move);
                resizer.addEventListener("pointerup", up);
            });
        }
        document.addEventListener("click", (event) => {
            const target = event.target;
            const popover = byId("wsLayoutPopover");
            if (!popover || popover.hidden)
                return;
            if (popover.contains(target))
                return;
            if (target?.closest("#wsLayoutControl, #wsLayoutFloat"))
                return;
            popover.hidden = true;
        });
        const history = byId("chatHistory");
        if (history && typeof MutationObserver !== "undefined") {
            const observer = new MutationObserver(onMessageChanges);
            observer.observe(history, { childList: true, subtree: true, characterData: true });
            history.addEventListener("load", event => {
                const message = event.target.closest?.(".message");
                if (message)
                    scheduleMessageDecoration(message);
            }, true);
            if (typeof ResizeObserver !== "undefined") {
                let lastWidth;
                new ResizeObserver(([entry]) => {
                    const width = entry.contentRect.width;
                    if (width && width !== lastWidth)
                        scheduleMessageDecoration();
                    lastWidth = width;
                }).observe(history);
            }
            document.fonts?.addEventListener?.("loadingdone", () => scheduleMessageDecoration());
        }
    }
    function init() {
        if (initialized)
            return;
        initialized = true;
        bindStaticEvents();
        // onRoomChanged 在确有房间时才读取受保护的规则集，访客无需预取。
        void onRoomChanged(activeRoom());
    }
    window.TrpgWorkspace = {
        init,
        refresh: () => void refresh(),
        setLayout,
        toggleSidebar,
        toggleChatOverlay,
        setPanel,
        isCanvas: () => layout === "canvas",
        forgetRoom,
    };
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    }
    else {
        init();
    }
})();
