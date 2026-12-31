"use strict";
/**
 * 应用级插件 UI 宿主（挂载 ``app.shell`` 槽位）。
 *
 * 与房间 workspace 的 ``room.*`` 槽位相互独立：核心不认识任何具体插件，
 * 只在用户登录后读取 ``GET /api/plugins/ui``，按清单声明加载同源 CSS/JS，
 * 调用 ``window.TrpgAppPlugins[plugin_id][slot.mount](ctx)``，并在插件禁用
 * 或退出登录时调用 ``unmount()`` 清理副作用。
 */
(function () {
    "use strict";
    const activePlugins = new Map();
    const loadedAssets = new Map();
    let initialized = false;
    let refreshSeq = 0;
    function appendVersion(url, version) {
        if (!version)
            return url;
        const sep = url.includes("?") ? "&" : "?";
        return `${url}${sep}v=${encodeURIComponent(version)}`;
    }
    function isSafePluginAssetUrl(pluginId, rawUrl) {
        const prefix = `/api/plugins/${encodeURIComponent(pluginId)}/assets/`;
        if (typeof rawUrl !== "string" || !rawUrl.startsWith(prefix))
            return false;
        if (rawUrl.startsWith("//") || rawUrl.includes("\\") || /[\u0000-\u001f]/.test(rawUrl))
            return false;
        const pathOnly = rawUrl.split(/[?#]/, 1)[0] ?? "";
        let decoded = pathOnly;
        try {
            decoded = decodeURIComponent(pathOnly);
        }
        catch {
            return false;
        }
        const segments = decoded.split("/");
        return !segments.some((seg) => seg === ".." || seg === ".");
    }
    function loadAsset(type, url) {
        const key = type + ":" + url;
        const existing = loadedAssets.get(key);
        if (existing)
            return existing.ready;
        const script = type === "script";
        const node = document.createElement(script ? "script" : "link");
        if (script) {
            node.src = url;
            node.async = false;
        }
        else {
            node.rel = "stylesheet";
            node.href = url;
        }
        node.dataset.pluginAsset = url;
        const ready = new Promise((resolve, reject) => {
            node.onload = () => resolve();
            node.onerror = () => {
                node.remove();
                loadedAssets.delete(key);
                reject(new Error("failed to load " + type + ": " + url));
            };
            document.head.appendChild(node);
        });
        loadedAssets.set(key, { ready, node });
        return ready;
    }
    async function loadSlotAssets(pluginId, assets, version) {
        const styleUrls = [];
        for (const asset of assets) {
            if (!asset || !asset.url)
                continue;
            if (!isSafePluginAssetUrl(pluginId, asset.url)) {
                throw new Error(`unsafe plugin asset url: ${asset.url}`);
            }
            const url = appendVersion(asset.url, version);
            if (asset.type === "style" || asset.type === "script")
                await loadAsset(asset.type, url);
            if (asset.type === "style")
                styleUrls.push(url);
        }
        return styleUrls;
    }
    function cleanupUnusedStyles(styleUrls) {
        if (!styleUrls.length)
            return;
        for (const url of styleUrls) {
            let stillReferenced = false;
            activePlugins.forEach((other) => {
                if (other.styleUrls.includes(url))
                    stillReferenced = true;
            });
            if (stillReferenced)
                continue;
            const key = "style:" + url;
            loadedAssets.get(key)?.node.remove();
            loadedAssets.delete(key);
        }
    }
    function unmountEntry(entry) {
        try {
            if (entry.instance && typeof entry.instance.unmount === "function") {
                entry.instance.unmount();
            }
        }
        catch (error) {
            console.warn("app plugin unmount failed", entry.pluginId, error);
        }
        while (entry.disposers.length) {
            const dispose = entry.disposers.pop();
            try {
                dispose?.();
            }
            catch (error) {
                console.warn("app plugin disposer failed", entry.pluginId, error);
            }
        }
    }
    function unmountAll() {
        const entries = Array.from(activePlugins.values());
        activePlugins.clear();
        for (const entry of entries) {
            unmountEntry(entry);
            cleanupUnusedStyles(entry.styleUrls);
        }
    }
    function createActionHandle(button, onRemove) {
        const labelNode = button.querySelector(".sidebar-plugin-action-label, .mobile-plugin-action-label");
        return {
            element: button,
            setActive(active) {
                button.classList.toggle("is-active", Boolean(active));
                button.setAttribute("aria-pressed", active ? "true" : "false");
            },
            setLabel(text) {
                if (labelNode)
                    labelNode.textContent = text;
                button.title = text;
                button.setAttribute("aria-label", text);
            },
            setHidden(hidden) {
                button.hidden = Boolean(hidden);
            },
            remove() {
                onRemove();
            },
        };
    }
    function buildContext(slot, disposers) {
        const assets = Array.isArray(slot.assets) ? slot.assets.map((item) => ({ ...item })) : [];
        const version = slot.plugin_version || "";
        return {
            pluginId: slot.plugin_id,
            slotId: slot.id,
            version,
            assets,
            assetUrl(relPath) {
                const raw = String(relPath || "").replace(/\\/g, "/").replace(/^\/+/, "");
                const segments = raw.split("/");
                if (!raw || segments.some((seg) => seg === ".." || seg === "." || seg === "")) {
                    return "";
                }
                const found = assets.find((item) => item.path === raw || item.url.endsWith(`/${raw}`));
                const candidate = found
                    ? found.url
                    : `/api/plugins/${encodeURIComponent(slot.plugin_id)}/assets/${raw}`;
                if (!isSafePluginAssetUrl(slot.plugin_id, candidate)) {
                    return "";
                }
                return appendVersion(candidate, version);
            },
            addSidebarAction(options) {
                const host = document.getElementById("sidebarPluginActions");
                if (!host)
                    return null;
                const button = document.createElement("button");
                button.type = "button";
                button.className = "sidebar-plugin-action-btn";
                button.dataset.pluginId = slot.plugin_id;
                if (options.id)
                    button.id = options.id;
                button.title = options.title || options.label;
                button.setAttribute("aria-label", options.title || options.label);
                button.setAttribute("aria-pressed", options.active ? "true" : "false");
                if (options.active)
                    button.classList.add("is-active");
                if (options.icon) {
                    const icon = document.createElement("i");
                    icon.className = options.icon;
                    icon.setAttribute("aria-hidden", "true");
                    button.appendChild(icon);
                }
                const label = document.createElement("span");
                label.className = "sidebar-plugin-action-label";
                label.textContent = options.label;
                button.appendChild(label);
                button.addEventListener("click", () => options.onClick());
                host.appendChild(button);
                const remove = () => {
                    if (button.isConnected)
                        button.remove();
                };
                disposers.push(remove);
                return createActionHandle(button, remove);
            },
            addMobileBarAction(options) {
                const host = document.getElementById("mobileBarActions");
                if (!host)
                    return null;
                const button = document.createElement("button");
                button.type = "button";
                button.className = "mobile-app-bar-btn";
                button.dataset.pluginId = slot.plugin_id;
                if (options.id)
                    button.id = options.id;
                button.title = options.title || options.label;
                button.setAttribute("aria-label", options.title || options.label);
                button.setAttribute("aria-pressed", options.active ? "true" : "false");
                if (options.active)
                    button.classList.add("is-active");
                if (options.icon) {
                    const icon = document.createElement("i");
                    icon.className = options.icon;
                    icon.setAttribute("aria-hidden", "true");
                    button.appendChild(icon);
                }
                else {
                    const label = document.createElement("span");
                    label.className = "mobile-plugin-action-label";
                    label.textContent = options.label;
                    button.appendChild(label);
                }
                button.addEventListener("click", () => options.onClick());
                const membersBtn = document.getElementById("mobileMembersToggle");
                if (membersBtn && membersBtn.parentElement === host) {
                    host.insertBefore(button, membersBtn);
                }
                else {
                    host.appendChild(button);
                }
                const remove = () => {
                    if (button.isConnected)
                        button.remove();
                };
                disposers.push(remove);
                return createActionHandle(button, remove);
            },
            // 随插件卸载自动解除订阅，不持有房间快照或原始消息。
            onRoomEvent(name, listener) {
                const events = { room: "trpg:room-changed", members: "trpg:room-members-rendered", chat: "trpg:chat-delta" };
                if (!Object.hasOwn(events, name) || typeof listener !== "function") throw new TypeError("Invalid room event");
                const callback = event => listener(event.detail);
                window.addEventListener(events[name], callback);
                const off = () => window.removeEventListener(events[name], callback);
                disposers.push(off);
                return off;
            },
            onDispose(fn) {
                if (typeof fn === "function")
                    disposers.push(fn);
            },
            notify(message, type = "info") {
                window.showNotification?.(message, type);
            },
            getUser: () => window.currentUser || null,
            getRoom: () => window.currentRoom || null,
            isMobile: () => window.matchMedia("(max-width: 768px)").matches,
        };
    }
    async function refresh() {
        const seq = ++refreshSeq;
        try {
            await mountCurrent(seq);
        }
        finally {
            if (seq === refreshSeq && window.currentUser) {
                window.roomArrival?.mounted(Array.from(activePlugins.values()).some(item => item.pluginId === "investigator-book"));
            }
        }
    }
    async function mountCurrent(seq) {
        const currentUserId = String(window.currentUser?.user_id ?? "");
        if (!currentUserId) {
            unmountAll();
            return;
        }
        let userChanged = false;
        activePlugins.forEach((entry) => {
            if (entry.userId !== currentUserId)
                userChanged = true;
        });
        if (userChanged) {
            unmountAll();
        }
        let slots = [];
        try {
            const response = await TrpgApi.get("/api/plugins/ui");
            if (seq !== refreshSeq || String(window.currentUser?.user_id ?? "") !== currentUserId)
                return;
            if (!response?.success || !Array.isArray(response.data?.slots)) {
                return;
            }
            slots = response.data.slots;
        }
        catch (error) {
            console.warn("failed to load app plugin ui declarations", error);
            return;
        }
        const nextKeys = new Set(slots.map((slot) => `${slot.plugin_id}:${slot.id}`));
        Array.from(activePlugins.entries()).forEach(([key, entry]) => {
            if (!nextKeys.has(key)) {
                activePlugins.delete(key);
                unmountEntry(entry);
                cleanupUnusedStyles(entry.styleUrls);
            }
        });
        for (const slot of slots) {
            if (seq !== refreshSeq || String(window.currentUser?.user_id ?? "") !== currentUserId)
                return;
            const key = `${slot.plugin_id}:${slot.id}`;
            const existing = activePlugins.get(key);
            if (existing && existing.userId === currentUserId && existing.version === (slot.plugin_version || "")) {
                continue;
            }
            if (existing) {
                activePlugins.delete(key);
                unmountEntry(existing);
                cleanupUnusedStyles(existing.styleUrls);
            }
            const disposers = [];
            try {
                const styleUrls = await loadSlotAssets(slot.plugin_id, Array.isArray(slot.assets) ? slot.assets : [], slot.plugin_version || "");
                if (seq !== refreshSeq || String(window.currentUser?.user_id ?? "") !== currentUserId)
                    return;
                const allPlugins = window.TrpgAppPlugins;
                const registry = allPlugins && Object.prototype.hasOwnProperty.call(allPlugins, slot.plugin_id)
                    ? allPlugins[slot.plugin_id]
                    : undefined;
                const mountKey = slot.mount || "mount";
                const mount = registry && Object.prototype.hasOwnProperty.call(registry, mountKey)
                    ? registry[mountKey]
                    : (registry && Object.prototype.hasOwnProperty.call(registry, "mount") ? registry.mount : undefined);
                if (typeof mount !== "function") {
                    console.warn(`app plugin mount missing: ${slot.plugin_id}.${slot.mount}`);
                    continue;
                }
                const instance = mount(buildContext(slot, disposers)) || null;
                activePlugins.set(key, {
                    key,
                    pluginId: slot.plugin_id,
                    version: slot.plugin_version || "",
                    userId: currentUserId,
                    styleUrls,
                    instance,
                    disposers,
                });
            }
            catch (error) {
                console.warn(`app plugin failed to mount: ${slot.plugin_id}`, error);
                while (disposers.length) {
                    try {
                        disposers.pop()?.();
                    }
                    catch {
                        // 忽略清理失败
                    }
                }
            }
        }
    }
    function init() {
        if (!initialized) {
            initialized = true;
            window.addEventListener("trpg:user-changed", () => {
                void refresh();
            });
            window.addEventListener("trpg:plugins-changed", () => {
                void refresh();
            });
        }
        void refresh();
    }
    window.TrpgAppPluginHost = {
        init,
        refresh,
        isMounted: (pluginId) => Array.from(activePlugins.values()).some((entry) => entry.pluginId === pluginId),
    };
})();
