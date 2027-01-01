"use strict";
// 广场、建房和收藏只共享摘要。写请求可能返回完整剧本，也必须先裁掉正文再入缓存。
function scenarioSummary(row) {
    const { id, title, author, playerCount } = row;
    const summary = { id, title, author, playerCount };
    if (typeof row.can_read_body === "boolean")
        summary.can_read_body = row.can_read_body;
    if (row.creator_username !== undefined)
        summary.creator_username = row.creator_username;
    if (row.ruleset_id !== undefined)
        summary.ruleset_id = row.ruleset_id;
    if (row.notes !== undefined)
        summary.notes = row.notes;
    if (row.cover !== undefined)
        summary.cover = row.cover;
    if (row.owner_id !== undefined)
        summary.owner_id = row.owner_id;
    if (row.user_id !== undefined)
        summary.user_id = row.user_id;
    if (row.public_id !== undefined)
        summary.public_id = row.public_id;
    if (row.scenario_version !== undefined)
        summary.scenario_version = row.scenario_version;
    if (row.createdAt !== undefined)
        summary.createdAt = row.createdAt;
    if (row.updatedAt !== undefined)
        summary.updatedAt = row.updatedAt;
    if (row.import_mode !== undefined)
        summary.import_mode = row.import_mode;
    return summary;
}
function scenarioCatalogScope() {
    const user = window.currentUser;
    return JSON.stringify([user?.user_id, user?.role, user?.access, user?.impersonated_by]);
}
let scenarioCatalog;
function loadScenarioSummaries(refresh = false) {
    const scope = scenarioCatalogScope();
    if (!refresh && scenarioCatalog?.scope === scope && scenarioCatalog.expires > Date.now())
        return scenarioCatalog.result;
    scenarioCatalog?.controller.abort();
    const controller = new AbortController();
    const result = TrpgApi.requestWithResponse("/api/scenarios?view=summary", { signal: controller.signal })
        .then(({ response, data }) => {
        if (scenarioCatalog?.result !== result || scope !== scenarioCatalogScope()) {
            throw new Error("剧本列表已刷新");
        }
        if (!response.ok || !data?.success || !Array.isArray(data.data)) {
            throw new Error(data?.message || data?.error || "无法加载剧本列表");
        }
        // 旧服务可能返回个别无效记录。建房仍支持字符串 ID，广场另按 isScenario 校验。
        const rows = data.data.filter((row) => row && typeof row.title === "string"
            && (Number.isFinite(row.id) || (typeof row.id === "string" && String(row.id).trim() !== "")));
        if (data.data.length && !rows.length)
            throw new Error("剧本列表缺少有效记录");
        scenarioCatalog.complete = !data.incomplete && rows.length === data.data.length;
        scenarioCatalog.expires = Date.now() + 10_000;
        return rows.map(scenarioSummary);
    })
        .catch((error) => {
        // 若同账号在选择器等待读取时主动刷新，等待者跟随最新结果，不能退回空列表。
        if (scope === scenarioCatalogScope() && scenarioCatalog?.scope === scope
            && scenarioCatalog.result !== result)
            return scenarioCatalog.result;
        if (scenarioCatalog?.result === result)
            scenarioCatalog = undefined;
        throw error;
    });
    // 同一账号的并发请求复用同一个 Promise，成功后才开始计算有效期。
    scenarioCatalog = { scope, expires: Infinity, result, controller, complete: false };
    return result;
}
class ScenarioModel {
    scenarios = [];
    snapshotScope = "";
    hasSnapshot = false;
    listRevision = 0;
    apiBaseUrl = "/api";
    userId = null;
    isAuthenticated = false;
    getCurrentUserId() {
        return this.userId;
    }
    async checkAuthStatus() {
        try {
            const { response, data } = await TrpgApi.requestWithResponse("/api/auth/status");
            if (response.ok && data.success && data.data) {
                this.userId = data.data.user_id;
                this.isAuthenticated = true;
                return true;
            }
        }
        catch (error) {
            console.error("检查认证状态失败:", error);
        }
        this.userId = null;
        this.isAuthenticated = false;
        return false;
    }
    async init() {
        // 大厅在鉴权后才初始化。后续写操作仍由 checkAuthStatus 和服务端校验。
        return this.loadScenarios();
    }
    async loadScenarios(refresh = false) {
        this.userId = window.currentUser?.user_id ?? null;
        this.isAuthenticated = this.userId !== null;
        const scope = scenarioCatalogScope();
        const revision = ++this.listRevision;
        if (scope !== this.snapshotScope) {
            this.scenarios = [];
            this.snapshotScope = scope;
            this.hasSnapshot = false;
        }
        try {
            const rows = await loadScenarioSummaries(refresh);
            if (revision !== this.listRevision || scope !== scenarioCatalogScope())
                return this.scenarios;
            this.scenarios = rows.filter(isScenario);
            this.hasSnapshot = Boolean(scenarioCatalog?.complete);
            if (this.hasSnapshot)
                this.saveScenarios();
        }
        catch (error) {
            if (revision !== this.listRevision || scope !== scenarioCatalogScope())
                return this.scenarios;
            console.warn("加载剧本列表失败:", error);
            if (!this.hasSnapshot && !this.scenarios.length)
                this.scenarios = this.loadCachedScenarios(scope);
        }
        return this.scenarios;
    }
    async loadDetail(id, purpose) {
        const suffix = purpose === "edit" ? "?purpose=edit" : "";
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/${id}${suffix}`);
        if (!response.ok || !data?.success)
            throw new Error(data?.message || data?.error || "无法加载剧本详情");
        // 完整详情即便没有场景也带 modules 数组，不能用列表摘要初始化编辑表单。
        if (!isScenario(data.data) || data.data.id !== id ||
            (data.data.can_read_body === false ? purpose !== "preview" : !Array.isArray(data.data.modules))) {
            throw new Error("剧本详情不完整，请重新加载");
        }
        return data.data;
    }
    async recordChange(scope, id, row) {
        if (scope !== scenarioCatalogScope())
            return;
        const pending = scenarioCatalog?.scope === scope && scenarioCatalog.expires === Infinity;
        if (this.snapshotScope !== scope) {
            this.scenarios = [];
            this.snapshotScope = scope;
            this.hasSnapshot = false;
        }
        scenarioCatalog?.controller.abort();
        scenarioCatalog = undefined;
        ++this.listRevision;
        const index = this.scenarios.findIndex((item) => item.id === id);
        if (row) {
            if (index < 0)
                this.scenarios.push(scenarioSummary(row));
            else
                this.scenarios[index] = scenarioSummary(row);
        }
        else if (index >= 0) {
            this.scenarios.splice(index, 1);
        }
        // 首次列表未完成时，单条写入结果并不代表全部剧本。保留新结果，同时重新取完整摘要。
        if (this.hasSnapshot)
            this.saveScenarios();
        if (!this.hasSnapshot || pending)
            await this.loadScenarios(true);
    }
    async createScenario(scenarioData) {
        const scope = scenarioCatalogScope();
        if (!this.isAuthenticated) {
            await this.checkAuthStatus();
        }
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios`, {
            method: "POST",
            body: {
                ...scenarioData,
                user_id: this.userId || "anonymous",
            },
        });
        if (!response.ok || !data.success || !isScenario(data.data)) {
            throw new Error(data.message || data.error || `API 请求失败: ${response.status}`);
        }
        await this.recordChange(scope, data.data.id, data.data);
        return data.data;
    }
    async updateScenario(id, scenarioData) {
        const scope = scenarioCatalogScope();
        if (!this.isAuthenticated) {
            const authenticated = await this.checkAuthStatus();
            if (!authenticated)
                throw new Error("请先登录");
        }
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/${id}`, {
            method: "PUT",
            body: {
                ...scenarioData,
                user_id: this.userId,
            },
        });
        if (!response.ok || !data.success || !isScenario(data.data)) {
            const payload = data;
            const error = new Error(data.message || data.error || `API 请求失败: ${response.status}`);
            error.code = payload.code;
            error.detail = data.data;
            throw error;
        }
        await this.recordChange(scope, id, data.data);
        return data.data;
    }
    async deleteScenario(id) {
        const scope = scenarioCatalogScope();
        if (!this.isAuthenticated) {
            const authenticated = await this.checkAuthStatus();
            if (!authenticated)
                throw new Error("请先登录");
        }
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/${id}`, {
            method: "DELETE",
            body: {
                user_id: this.userId,
            },
        });
        if (!response.ok || !data.success) {
            throw new Error(data.message || data.error || `API 请求失败: ${response.status}`);
        }
        await this.recordChange(scope, id);
        // 仍有房间占用时后端只归档（剧本仍存在于磁盘，知识库需保留给房间使用），
        // 调用方据此给出准确提示，而不是让用户误以为知识库没删干净。
        const payload = (data.data || {});
        return { deleted: payload.archived !== true, archived: payload.archived === true, activeRooms: Number(payload.active_rooms || 0) };
    }
    getScenario(id) {
        return this.scenarios.find((scenario) => scenario.id === id);
    }
    getScenarios() {
        return this.scenarios;
    }
    saveScenarios() {
        this.snapshotScope = scenarioCatalogScope();
        try {
            localStorage.setItem("trpg_scenarios", JSON.stringify({ scope: this.snapshotScope, rows: this.scenarios }));
        }
        catch {
            // 禁用本地存储或配额不足不影响已成功的读取、发布和编辑。
        }
    }
    /** Convert source text on the server without creating a scenario. */
    async convertScript(text, title = "Imported scenario") {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/import`, { method: "POST", body: { text, title } });
        if (!response.ok || !data.success || !data.data) {
            throw new Error(data.message || data.error || `Script import failed: ${response.status}`);
        }
        return data.data;
    }
    /**
     * 文档 → 审核草稿。`ruleset` 是导入弹窗里选好的规则集：后端该接口读表单字段
     * `ruleset_id`（不是 `ruleset`），空串表示不指定、由创建接口补站点默认值。
     */
    async convertScriptFile(file, title = "Imported scenario", ruleset = "") {
        const formData = new FormData();
        formData.append("file", file, file.name);
        formData.append("title", title);
        if (ruleset)
            formData.append("ruleset_id", ruleset);
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/import`, { method: "POST", body: formData });
        if (!response.ok || !data.success || !data.data) {
            throw new Error(data.message || data.error || `Script import failed: ${response.status}`);
        }
        return data.data;
    }
    async getKnowledgeStats(id) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/${id}/knowledge`);
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || "无法加载知识库信息");
        return data.data;
    }
    // 使用 XMLHttpRequest 而非 fetch：需要 upload.onprogress 上报上传百分比，
    // 同时手动补上 CSRF 头（与 api-client 保持一致）。
    // supplements / supplementRoles 为主剧本之外的补充材料（KP 笔记、时间线、标注地图、
    // 玩家 handout…）：不传时请求体与旧版逐字节一致，传了才追加这两个表单字段。
    // `vision` 为 false 时额外传 `vision=off`：本次导入不调视觉模型（只做 OCR）。
    async createImportJob(formData, onProgress, supplements, supplementRoles, vision) {
        appendSupplementUploads(formData, supplements, supplementRoles, vision);
        const xhr = new XMLHttpRequest();
        xhr.onreadystatechange = () => {
            if (xhr.readyState === XMLHttpRequest.OPENED) {
                xhr.setRequestHeader("Accept", "application/json");
                const csrf = window.currentUser?.csrf_token;
                if (csrf)
                    xhr.setRequestHeader("X-CSRF-Token", csrf);
            }
        };
        const result = await new Promise((resolve, reject) => { xhr.open("POST", "/api/scripts/import"); xhr.upload.onprogress = (e) => { if (e.lengthComputable)
            onProgress?.(e.loaded / e.total * 100); }; xhr.onload = () => { try {
            const data = JSON.parse(xhr.responseText);
            if (xhr.status >= 200 && xhr.status < 300 && data.success && data.data?.jobId)
                resolve(data.data);
            else
                reject(new Error(data.message || "导入失败"));
        }
        catch {
            reject(new Error("导入响应无效"));
        } }; xhr.onerror = () => reject(new Error("导入请求失败")); xhr.send(formData); });
        return result;
    }
    /**
     * 素材包（zip/7z）导入。两步共用同一段 XHR，只是提交的内容不同：
     *
     * 1. `selectArchivePackage`：带 `select=1` 只解压并回候选，**不**开始导入；
     * 2. `startArchiveImport`：带 `job` + `main` + 补充材料清单，复用同一个任务提交。
     *
     * 之所以要两步而不是先传文件再选：主文档候选只有解压后才知道，而模式/标题等
     * 参数又必须在提交流水线前定下来；`job` 让几百 MB 的压缩包只上传一次。
     */
    postArchiveForm(formData, onProgress, ruleset = "") {
        // 导入前选定的规则集：后端写进任务 metadata，流水线建房时按它挑插件。
        // 空串表示「不指定」，此时请求体与旧版逐字节一致。
        if (ruleset)
            formData.append("ruleset", ruleset);
        const xhr = new XMLHttpRequest();
        xhr.onreadystatechange = () => {
            if (xhr.readyState === XMLHttpRequest.OPENED) {
                xhr.setRequestHeader("Accept", "application/json");
                const csrf = window.currentUser?.csrf_token;
                if (csrf)
                    xhr.setRequestHeader("X-CSRF-Token", csrf);
            }
        };
        return new Promise((resolve, reject) => {
            xhr.open("POST", "/api/scripts/import/archive");
            xhr.upload.onprogress = (e) => { if (e.lengthComputable)
                onProgress?.(e.loaded / e.total * 100); };
            xhr.onload = () => {
                try {
                    const data = JSON.parse(xhr.responseText);
                    const payload = data.data;
                    if (xhr.status >= 200 && xhr.status < 300 && data.success && payload?.jobId)
                        resolve(payload);
                    else
                        reject(new Error(data.message || "素材包导入失败"));
                }
                catch {
                    reject(new Error("导入响应无效"));
                }
            };
            xhr.onerror = () => reject(new Error("导入请求失败"));
            xhr.send(formData);
        });
    }
    /** `ruleset` 为空表示不指定（后端落到默认规则集），非空则作为 `ruleset` 表单字段上传。 */
    async selectArchivePackage(formData, onProgress, ruleset = "") {
        return this.postArchiveForm(formData, onProgress, ruleset);
    }
    async startArchiveImport(formData, onProgress, ruleset = "") {
        return this.postArchiveForm(formData, onProgress, ruleset);
    }
    /**
     * 续上一个停在 `needs_main` 的素材包任务：不带压缩包，只带 `job` + `select=1`，
     * 后端从任务目录里已解压的文件重新回候选与清单（同一个任务，不重复上传）。
     */
    async resumeArchiveSelection(jobId) {
        const formData = new FormData();
        formData.append("job", jobId);
        // 显式只要候选：否则单候选的包会因为「已经知道主文档」而被后端直接开跑。
        formData.append("select", "1");
        return this.postArchiveForm(formData);
    }
    /** 删除一条还没开始的导入任务（needs_main / failed）；进行中的任务后端返回 409。 */
    async deleteImportJob(id) {
        const { response, data } = await TrpgApi.requestWithResponse(`/api/scripts/import/jobs/${encodeURIComponent(id)}`, { method: "DELETE" });
        if (!response.ok || !data.success)
            throw new Error(data.message || data.error || "删除导入任务失败");
    }
    /**
     * 剧本包导入可选的规则集：只需要「规则集」，不像角色卡导入还要选格式。
     * 后端只列已注册的插件，前端不硬编码任何规则集 id。
     */
    async listScenarioImportRulesets() {
        const { response, data } = await TrpgApi.requestWithResponse("/api/scenario-import/rulesets");
        if (!response.ok || !data.success || !Array.isArray(data.data)) {
            throw new Error(data.message || data.error || "无法读取可用的规则集");
        }
        return data.data
            .filter((entry) => entry && entry.id)
            .map((entry) => ({
            id: String(entry.id),
            label: String(entry.label || entry.id),
            available: entry.available !== false,
        }));
    }
    /**
     * 导入剧本包。`ruleset` 是导入前选定的规则集：包里声明的规则集与它冲突时
     * 后端返回 400 并说明双方，这里把原因原样抛给调用方显示。
     */
    async importBundle(file, ruleset = "") {
        const formData = new FormData();
        formData.append("file", file, file.name);
        if (ruleset)
            formData.append("ruleset", ruleset);
        const { response, data } = await TrpgApi.requestWithResponse("/api/scripts/import/bundle", { method: "POST", body: formData });
        if (!response.ok || !data.success || !data.data) {
            throw new Error(data.message || data.error || `剧本包导入失败：${response.status}`);
        }
        return data.data;
    }
    /**
     * 下载剧本包（zip）：由后端一次性生成，前端只负责触发浏览器下载。
     * 导出接口返回二进制流而不是 JSON，因此这里直接走 fetch 取 blob。
     */
    async downloadScenarioPackage(id) {
        const response = await fetch(`${this.apiBaseUrl}/scenarios/${encodeURIComponent(String(id))}/export`, {
            method: "GET",
            credentials: "same-origin",
            cache: "no-store",
        });
        if (!response.ok) {
            let message = `导出剧本包失败（HTTP ${response.status}）`;
            try {
                const data = await response.json();
                message = data.message || data.error || message;
            }
            catch {
                // 非 JSON 响应（例如网关错误页）时沿用状态码提示。
            }
            throw new Error(message);
        }
        return { blob: await response.blob(), filename: this.parseDownloadFilename(response.headers.get("content-disposition")) };
    }
    /** 从 Content-Disposition 取文件名：优先 RFC 5987 的 filename*，其次 filename。 */
    parseDownloadFilename(disposition) {
        if (!disposition)
            return "";
        const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
        if (encoded) {
            try {
                return decodeURIComponent(encoded[1] ?? "");
            }
            catch {
                // 非法百分号编码时退回普通 filename。
            }
        }
        const plain = /filename="?([^";]+)"?/i.exec(disposition);
        return plain?.[1]?.trim() ?? "";
    }
    async getImportJob(id, watch = false) {
        const url = "/api/scripts/import/" + encodeURIComponent(id) + (watch ? "?view=watch" : "");
        const { response, data } = await TrpgApi.requestWithResponse(url);
        if (!response.ok || !data.success || !data.data) throw new Error(data.message || "任务不存在");
        return data.data;
    }
    async listImportJobs() {
        const { response, data } = await TrpgApi.requestWithResponse("/api/scripts/import/jobs?view=progress");
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || data.error || "无法读取导入任务");
        return data.data;
    }
    async saveImportPreview(jobId, payload) {
        const { response, data } = await TrpgApi.requestWithResponse(`/api/scripts/import/${encodeURIComponent(jobId)}/preview`, { method: "PUT", body: payload });
        if (!response.ok || !data.success)
            throw new Error(data.message || data.error || "保存审核结果失败");
        return data.data || payload;
    }
    async retryImportJob(id, stage) { const { data } = await TrpgApi.requestWithResponse(`/api/scripts/import/${encodeURIComponent(id)}/retry`, { method: "POST", body: stage ? { stage } : {} }); if (!data.success || !data.data)
        throw new Error(data.message || "重试失败"); return data.data; }
    async abandonImportJob(id) { const { response, data } = await TrpgApi.requestWithResponse(`/api/scripts/import/${encodeURIComponent(id)}`, { method: "DELETE" }); if (!response.ok || !data.success)
        throw new Error(data.message || data.error || "放弃导入失败"); }
    async cancelImportJob(id) { const { data } = await TrpgApi.requestWithResponse(`/api/scripts/import/${encodeURIComponent(id)}/cancel`, { method: "POST" }); if (!data.success || !data.data)
        throw new Error(data.message || "取消失败"); return data.data; }
    async publishImport(scriptId, jobId, routeEdits) {
        const scope = scenarioCatalogScope();
        const { response, data } = await TrpgApi.requestWithResponse(`/api/scripts/${scriptId}/publish`, { method: "POST", body: routeEdits ? { jobId, routeEdits } : { jobId } });
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || data.error || "Import publish failed");
        await this.recordChange(scope, data.data.id, data.data);
        return data.data;
    }
    // 轮询导入任务直到进入终态（done/failed/cancelled/published）；
    // done 与 published（后台已自动发布）都视为成功，其余终态抛出任务自身错误。
    // 间隔 1.2 秒：超长剧本可能跑十几分钟，350ms 轮询会累积上千次请求。
    async waitForImportJob(id, onProgress, active = () => true) {
        while (active()) {
            const job = await this.getImportJob(id, true);
            if (!active()) break;
            onProgress?.(job);
            if (["done", "published", "failed", "cancelled"].includes(job.status)) {
                if (job.status !== "done" && job.status !== "published")
                    throw new Error(job.error || "Import job failed");
                return job;
            }
            await new Promise((resolve) => window.setTimeout(resolve, 1200));
        }
        throw new DOMException("已切换账号", "AbortError");
    }
    async loadDraft() {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/draft`);
        if (!response.ok || !data.success)
            throw new Error(data.message || data.error || "加载草稿失败");
        return data.data || null;
    }
    async saveDraft(scenarioData) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/draft`, { method: "POST", body: scenarioData });
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || data.error || "保存草稿失败");
        return data.data;
    }
    async discardDraft() {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scenarios/draft`, { method: "DELETE" });
        if (!response.ok || !data.success)
            throw new Error(data.message || data.error || "舍弃草稿失败");
    }
    async listTriggerAssets(id) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scripts/${id}/assets`);
        if (!response.ok || !data.success || !Array.isArray(data.data))
            throw new Error(data.message || "无法加载资源");
        return data.data;
    }
    async uploadTriggerAssets(id, files, alt) {
        const form = new FormData();
        files.forEach((file) => form.append("files", file, file.name));
        alt.forEach((value) => form.append("alt", value));
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scripts/${id}/assets`, { method: "POST", body: form });
        if (!response.ok || !data.success || !Array.isArray(data.data))
            throw new Error(data.message || "资源上传失败");
        return data.data;
    }
    async updateTriggerAsset(id, assetId, patch) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scripts/${id}/assets/${encodeURIComponent(assetId)}`, { method: "PUT", body: patch });
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || "资源更新失败");
        return data.data;
    }
    async deleteTriggerAsset(id, assetId) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scripts/${id}/assets/${encodeURIComponent(assetId)}`, { method: "DELETE" });
        if (!response.ok || !data.success)
            throw new Error(data.message || "资源删除失败");
    }
    async createTriggerCard(id, card) {
        const { response, data } = await TrpgApi.requestWithResponse(`${this.apiBaseUrl}/scripts/${id}/triggers`, { method: "POST", body: card });
        if (!response.ok || !data.success || !data.data)
            throw new Error(data.message || "触发器创建失败");
        return data.data;
    }
    loadCachedScenarios(scope) {
        try {
            const parsed = JSON.parse(localStorage.getItem("trpg_scenarios") || "null");
            // 旧缓存没有账号标记且包含全文，不跨账号或版本回退。
            if (!isRecord(parsed) || parsed.scope !== scope || !Array.isArray(parsed.rows))
                return [];
            return parsed.rows.filter(isScenario).map(scenarioSummary);
        }
        catch (error) {
            console.warn("本地剧本缓存解析失败:", error);
            return [];
        }
    }
}
function isRecord(value) {
    return typeof value === "object" && value !== null;
}
/**
 * 把补充材料挂到导入表单上。
 *
 * 后端用重复的同名字段接收多份文件（`supplements`），角色则用一个 JSON 数组字符串
 * （`supplement_roles`）与文件按顺序一一对应。没有补充材料时**一个字段都不加**，
 * 保证旧请求体逐字节不变。
 *
 * `vision` 为 false 时追加 `vision=off`：这是**本次导入**的取图开关，与补不补材料
 * 无关（没选材料但勾了「不启用识图」也照传），后端只把它写进任务 metadata。
 */
function appendSupplementUploads(formData, supplements, supplementRoles, vision) {
    if (vision === true) formData.append("deepseek_images", "1");
    if (vision === false)
        formData.append("vision", "off");
    if (!supplements || supplements.length === 0)
        return;
    supplements.forEach((file) => formData.append("supplements", file, file.name));
    if (supplementRoles && supplementRoles.length > 0) {
        formData.append("supplement_roles", JSON.stringify(supplementRoles));
    }
}
function isScenarioModule(value) {
    if (!isRecord(value))
        return false;
    return typeof value.id === "string"
        && typeof value.module_type === "string"
        && typeof value.title === "string"
        && typeof value.summary === "string";
}
function normalizeModuleList(value) {
    if (!Array.isArray(value))
        return [];
    return value.filter(isScenarioModule);
}
function isScenarioInput(data) {
    if (!isRecord(data))
        return false;
    if (typeof data.title !== "string" || !data.title.trim())
        return false;
    if (typeof data.author !== "string" || !data.author.trim())
        return false;
    const playerCount = data.playerCount;
    if (typeof playerCount !== "number" || !Number.isFinite(playerCount))
        return false;
    if (data.modules !== undefined && !Array.isArray(data.modules))
        return false;
    return true;
}
function isScenario(data) {
    if (!isScenarioInput(data) || !isRecord(data))
        return false;
    if (typeof data.id !== "number")
        return false;
    const modules = normalizeModuleList(data.modules);
    if (Array.isArray(data.modules) && modules.length !== data.modules.length)
        return false;
    return true;
}
window.ScenarioModel = ScenarioModel;
