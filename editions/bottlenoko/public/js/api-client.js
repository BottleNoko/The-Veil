"use strict";
(function initializeApiClient(global) {
    "use strict";
    async function parseJson(response) {
        const text = await response.text();
        if (!text.trim())
            return null;
        try {
            return JSON.parse(text);
        }
        catch {
            const contentType = response.headers.get("content-type") || "";
            const hint = contentType.includes("text/html")
                ? "服务器返回了网页而不是 JSON（可能是登录失效或接口地址错误）"
                : `服务器返回了无效 JSON（HTTP ${response.status}）`;
            return { success: false, message: hint, error: `HTTP ${response.status}` };
        }
    }
    function buildOptions(options) {
        const requestOptions = { ...options };
        const method = String(requestOptions.method || "GET").toUpperCase();
        const hasBody = Object.prototype.hasOwnProperty.call(requestOptions, "body");
        const isFormData = typeof FormData !== "undefined" && requestOptions.body instanceof FormData;
        const csrfToken = window.currentUser?.csrf_token;
        if (hasBody && requestOptions.body !== null && typeof requestOptions.body === "object" && !isFormData) {
            requestOptions.body = JSON.stringify(requestOptions.body);
            requestOptions.headers = {
                "Content-Type": "application/json",
                ...(requestOptions.headers || {}),
            };
        }
        // Every API request explicitly asks for JSON.  This keeps proxy/router
        // fallbacks from returning the SPA HTML shell, while leaving FormData's
        // Content-Type boundary to the browser.
        requestOptions.headers = {
            Accept: "application/json",
            ...(requestOptions.headers || {}),
        };
        if (csrfToken && ["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
            requestOptions.headers = {
                ...(requestOptions.headers || {}),
                "X-CSRF-Token": csrfToken,
            };
        }
        if (method === "GET") {
            requestOptions.cache = "no-store";
        }
        return requestOptions;
    }
    // 只复用明确列出的无参数读取。角色与用户只合并并发读取，不缓存结果。
    const catalogs = new Set(["/api/character-catalogs/skills", "/api/character-catalogs/occupations", "/api/character-catalogs/weapons"]);
    // 自动回房时，先把带宽留给最近一页对话。只推迟四类启动读取，操作和写入不排队。
    const background = new Set([...catalogs, "/api/rooms", "/api/room-archives", "/api/scenarios?view=summary"]);
    const readerKey = user => JSON.stringify([user?.user_id, user?.role, user?.access, user?.impersonated_by]);
    let opening;
    function prioritizeRoom(read) {
        const events = new AbortController();
        const account = readerKey(global.currentUser);
        const ready = new Promise(resolve => {
            function release() {
                clearTimeout(timer);
                events.abort();
                resolve();
            }
            const timer = setTimeout(release, 900);
            // 语言设置生效时也会刷新同一账号的显示名称，不能误判为切换账号。
            global.addEventListener("trpg:user-changed", () => {
                if (account !== readerKey(global.currentUser)) release();
            }, { signal: events.signal });
            for (const type of ["trpg:tab-changed", "pointerdown", "keydown"])
                global.addEventListener(type, release, { once: true, signal: events.signal });
            read.then(release, release);
        });
        opening = ready;
        ready.then(() => { if (opening === ready) opening = null; });
    }
    const reads = new Map();
    let scope = "";
    global.addEventListener?.("trpg:user-changed", () => reads.clear());
    // 仅保留每项最近一次请求（含 JSON 解析）的耗时，不记录参数、账号或响应内容。
    function metric(url) {
        if (url === "/api/scenarios?view=summary")
            return "veil:scenarios";
        if (url === "/api/rooms")
            return "veil:rooms";
        if (url === "/api/room-archives")
            return "veil:archives";
        if (/^\/api\/rooms\/[^/?]+\?message_limit=50$/.test(url))
            return "veil:room-detail";
        if (url === "/api/rulesets?view=play")
            return "veil:play-rules";
        if (catalogs.has(url))
            return "veil:catalog";
        if (url === "/api/characters")
            return "veil:characters";
        if (url === "/api/users")
            return "veil:users";
        return "";
    }
    function record(name, start) {
        try {
            performance.clearMeasures(name);
            performance.measure(name, { start });
        }
        catch { /* 旧版浏览器不支持带起点的 measure，不能影响请求。 */ }
    }
    async function requestWithResponse(url, options = {}) {
        const init = buildOptions(options);
        const write = (init.method || "GET").toUpperCase() !== "GET";
        const name = write ? "" : metric(url);
        const start = name ? global.performance?.now() ?? 0 : 0;
        if (write)
            reads.clear();
        try {
            if (!write && opening && background.has(url)) {
                const account = readerKey(global.currentUser);
                await opening;
                if (init.signal?.aborted || account !== readerKey(global.currentUser))
                    throw new DOMException("读取已失效", "AbortError");
            }
            const response = await fetch(url, init);
            const data = await parseJson(response);
            return { response, data: data };
        }
        finally {
            if (write)
                reads.clear();
            if (name)
                record(name, start);
        }
    }
    async function request(url, options = {}) {
        return (await requestWithResponse(url, options)).data;
    }
    function get(url, options = {}) {
        const catalog = catalogs.has(url);
        const user = global.currentUser;
        if (!user || typeof structuredClone !== "function" || Object.keys(options).length || (!catalog && url !== "/api/characters" && url !== "/api/users" && url !== "/api/rulesets?view=play")) {
            return request(url, { ...options, method: options.method || "GET" });
        }
        const key = readerKey(user);
        if (scope !== key) {
            reads.clear();
            scope = key;
        }
        const prior = reads.get(url);
        if (prior && prior.expires > performance.now()) {
            record(metric(url) + (prior.expires === Infinity ? ":shared" : ":cached"), performance.now());
            return prior.result.then(value => structuredClone(value));
        }
        const result = requestWithResponse(url, { method: "GET" }).then(({ response, data }) => {
            if (reads.get(url)?.result === result) {
                if (catalog && response.ok && data?.success && data.data != null) {
                    reads.set(url, { result, expires: performance.now() + 5000 });
                }
                else
                    reads.delete(url);
            }
            return data;
        }).catch(error => {
            if (reads.get(url)?.result === result)
                reads.delete(url);
            throw error;
        });
        reads.set(url, { result, expires: Infinity });
        // 避免一个组件排序或编辑数组时改变另一组件的数据。
        return result.then(value => structuredClone(value));
    }
    function post(url, body = null, options = {}) {
        return request(url, { ...options, method: "POST", body });
    }
    function put(url, body = null, options = {}) {
        return request(url, { ...options, method: "PUT", body });
    }
    function del(url, options = {}) {
        return request(url, { ...options, method: options.method || "DELETE" });
    }
    global.TRPG = global.TRPG || {};
    global.TRPG.api = { request, requestWithResponse, get, post, put, del, prioritizeRoom };
    global.TrpgApi = global.TRPG.api;
})(window);
