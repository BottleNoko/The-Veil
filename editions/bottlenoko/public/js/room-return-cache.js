// The server releases a key only for its current authorized message and card projection.
(() => {
    const name = "veil-room-return-v1", week = 7 * 86400000;
    const button = document.getElementById("roomCacheSwitch");
    const notice = document.getElementById("roomCacheStatus");
    const supported = () => {
        try { return !!(window.isSecureContext && window.crypto?.subtle && crypto.randomUUID && indexedDB); }
        catch { return false; }
    };
    const t = (zh, en) => window.TrpgI18n?.getLocale() === "en_us" ? en : zh;
    const userId = () => {
        const user = window.currentUser;
        return user?.user_id && !user.impersonation_mode && !user.impersonated_by ? String(user.user_id) : "";
    };
    const utf8 = new TextEncoder();
    const un64 = str => Uint8Array.from(atob(str), c => c.charCodeAt(0));
    const digest = async s => btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest("SHA-256", utf8.encode(s)))));
    const marker = () => {
        try { return localStorage.getItem(name) || ""; } catch { return ""; }
    };
    let epoch = 0, timer, viewer = 0, lastUser = userId();
    const current = ctx => ctx.viewer === viewer && ctx.uid === userId();
    const active = ctx => current(ctx) && ctx.epoch === epoch && ctx.pref === marker();
    const owns = async ctx => ctx.pref && ctx.uid && ctx.pref.startsWith(await digest(name + ":" + ctx.uid) + ".");
    const context = () => ({epoch, viewer, uid: userId(), pref: marker()});

    // A single read/write transaction serializes eviction, removal and writes across tabs.
    // Timeouts never hold up entry or leave a pending write after withdrawal.
    function storage(ctx, action, id, item) {
        return new Promise((resolve, reject) => {
            let db, tx, result, closed = false;
            const done = error => {
                if (closed) return;
                closed = true;
                clearTimeout(timeout);
                if (error) {
                    try { tx?.abort(); } catch { /* already closed */ }
                }
                db?.close();
                if (error) reject(new Error("设备存储不可用"));
                else resolve(result);
            };
            // Keep the 180 ms read budget. If rendering delayed the timer, give
            // queued IndexedDB events a turn before falling back to a full read.
            const fail = () => done(true);
            let timeout = action === "read"
                ? setTimeout(() => { timeout = setTimeout(fail, 30); }, 150)
                : setTimeout(fail, 1500);
            const req = indexedDB.open(name, 1);
            req.onupgradeneeded = () => req.result.createObjectStore("rooms", {keyPath: "id"});
            req.onerror = req.onblocked = () => done(true);
            req.onsuccess = () => {
                db = req.result;
                if (closed || !active(ctx)) { db.close(); done(true); return; }
                try {
                    tx = db.transaction("rooms", "readwrite");
                    tx.onabort = tx.onerror = () => done(true);
                    tx.oncomplete = () => done(false);
                    const store = tx.objectStore("rooms");
                    if (action === "clear") { store.clear(); return; }
                    const all = store.getAll();
                    all.onsuccess = () => {
                        if (!active(ctx)) return done(true);
                        const now = Date.now(), keep = [];
                        for (const row of all.result) {
                            if (!(row.expires > now && row.expires <= now + week) || (row.id === id && action === "drop"))
                                store.delete(row.id);
                            else if (row.id !== id || !item) {
                                keep.push(row);
                                if (row.id === id) result = row;
                            }
                        }
                        if (item && item.expires > now) {
                            item.touched = now;
                            store.put(item);
                            keep.unshift(item);
                        }
                        keep.sort((a,b) => b.touched - a.touched);
                        for (const old of keep.splice(3)) store.delete(old.id);
                        clearTimeout(timer);
                        if (keep.length) timer = setTimeout(() => {
                            if (active(ctx)) storage(ctx, "sweep").catch(() => {});
                        }, Math.max(1, Math.min(...keep.map(row => row.expires)) - now));
                    };
                } catch { done(true); }
            };
        });
    }

    const aes = (key, op) => crypto.subtle.importKey("raw", un64(key), "AES-GCM", false, [op]);
    const algorithm = row => ({name: "AES-GCM", iv: row.iv, additionalData: utf8.encode([row.id, row.tag, row.tail, row.expires].join(":"))});
    async function save(ctx, id, grant) {
        const key = await aes(grant.key, "encrypt");
        const row = {id, tag: grant.tag, tail: grant.tail, expires: Date.now() + Math.min(week, grant.ttl * 1000),
                     iv: crypto.getRandomValues(new Uint8Array(12))};
        row.box = await crypto.subtle.encrypt(algorithm(row), key, utf8.encode(JSON.stringify(grant.parts)));
        if (active(ctx)) await storage(ctx, "write", id, row);
    }
    async function restore(row, grant) {
        if (!row || row.tag !== grant.tag || row.expires <= Date.now()) throw Error("expired");
        const key = await aes(grant.key, "decrypt");
        const bytes = await crypto.subtle.decrypt(algorithm(row), key, row.box);
        return JSON.parse(new TextDecoder().decode(bytes));
    }
    function merge(data, [texts, cards]) {
        for (const [i, text] of texts) data.messages[i].content = text;
        for (const [i, fields] of cards) Object.assign(data.members[i].character_card, fields);
    }
    function status(message = "") {
        if (!button) return;
        const on = !!marker();
        button.textContent = on ? t("关闭并清除", "Turn off and clear") : t("在这台设备开启", "Enable on this device");
        button.setAttribute("aria-pressed", String(on));
        button.disabled = !on && (!userId() || !supported());
        notice.textContent = message || (on ? t("已开启，回房时仍需联网。", "Enabled. Rejoining still requires a connection.") :
            button.disabled ? t("当前浏览器或账号不支持，仍可正常进房。", "Unavailable here. You can still join rooms.") :
            t("未开启。建议仅在个人设备使用。", "Off. Enable only on a personal device."));
    }
    function translate() {
        document.querySelectorAll("[data-veil-cache-label]").forEach(el => el.textContent = t("回房缓存", "Room cache"));
        const info = document.getElementById("roomCacheInfo");
        if (info) info.textContent = t("在本机加密保存最近 3 个房间的可见消息正文和角色摘要，最多 7 天。每次回房先核验权限。退出账号后清除。",
            "Save encrypted visible message text and character summaries for up to 3 rooms for 7 days. Access is checked on each visit. Signing out clears the cache.");
        status();
    }
    async function disable() {
        ++epoch;
        clearTimeout(timer);
        localStorage.removeItem(name);
        await storage(context(), "clear");
    }
    async function toggle() {
        button.disabled = true;
        const ctx = context();
        try {
            if (ctx.pref) await disable();
            else if (ctx.uid && supported()) {
                const owner = await digest(name + ":" + ctx.uid);
                await storage(ctx, "clear");
                if (!active(ctx)) return;
                localStorage.setItem(name, owner + "." + crypto.randomUUID());
                ++epoch;
            }
            status();
        } catch { status(marker() ? t("无法更改设置，请检查浏览器存储权限。", "Check your browser storage permissions.") :
            t("未启用。若清理失败，请清除本站数据。", "Off. If cleanup failed, clear data for this site.")); }
    }
    async function sync() {
        const ctx = context();
        try {
            if (ctx.pref && !await owns(ctx) && active(ctx)) await disable();
            else if (ctx.pref && active(ctx)) await storage(ctx, "sweep");
            status();
        } catch { status(t("设备存储暂不可用，将正常从服务器加载。", "Storage unavailable. Loading from the server.")); }
    }
    button?.addEventListener("click", toggle);
    window.addEventListener("trpg:user-changed", () => {
        if (lastUser !== userId()) { ++viewer; lastUser = userId(); }
        void sync();
    });
    window.addEventListener("trpg:locale-changed", translate);
    translate();
    window.addEventListener("storage", e => {
        if (e.key === name || e.key === null) { ++epoch; clearTimeout(timer); status(); }
    });
    if (window.currentUser) void sync();

    async function get(room, url) {
        const ctx = context();
        if (!ctx.pref || !ctx.uid) return TrpgApi.get(url);
        let id, row;
        try {
            if (!supported() || !await owns(ctx)) return TrpgApi.get(url);
            id = await digest(ctx.pref + ":" + room);
            row = await storage(ctx, "read", id);
        } catch { id = null; }
        const cancelled = {cancelled: true};
        const online = async () => {
            const result = await TrpgApi.get(url, {headers: {"X-Veil-Viewer":ctx.uid}});
            return current(ctx) && result?.error !== "viewer_changed" ? result : cancelled;
        };
        if (!current(ctx)) return cancelled;
        if (!id || !active(ctx)) return online();
        const token = /^[0-9]{10}\.[\w-]{43}$/.test(row?.tag) ? row.tag : "new";
        const headers = {"X-Veil-Return":token, "X-Veil-Viewer":ctx.uid};
        if (/^[a-f0-9]{24}$/.test(row?.tail)) headers["X-Veil-Tail"]=row.tail;
        const result = await TrpgApi.get(url, {headers});
        if (!current(ctx) || result?.error === "viewer_changed") return cancelled;
        const data = result?.data, grant = data?._return;
        if (data) delete data._return;
        const drop = () => storage(ctx, "drop", id).catch(() => {});
        if (!grant || !result.success) {
            if (row) void drop();
            return result;
        }
        if (!active(ctx)) return online();
        try {
            if (grant.prior) {
                const [old] = await restore(row, {tag:row.tag, key:grant.prior});
                const kept = old.filter(([i]) => i>=grant.skip).map(([i,text]) => [i-grant.skip,text]);
                grant.parts[0] = kept.concat(grant.parts[0]);
                grant.ttl = Math.min(grant.ttl, Math.floor((row.expires-Date.now())/1000));
            }
            const parts = grant.parts || await restore(row, grant);
            if (!current(ctx)) return cancelled;
            if (!active(ctx)) return online();
            merge(data, parts);
            const commit = grant.parts ? save(ctx, id, grant) : storage(ctx, "write", id, row);
            commit.catch(() => active(ctx) && status(t("本次未写入缓存，房间仍可使用。", "Not cached. You can still use the room.")));
            return result;
        } catch {
            await drop();
            return current(ctx) ? online() : cancelled;
        }
    }
    window.VeilRoomCache = {get};
})();
