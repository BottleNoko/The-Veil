// 剧本通用助手：国际化、HTML 转义、权限判断、弹窗与通用表单工具。

// 剧本封面地址：合法的上传封面直接用，否则回退为「剧本名」文字封面。
function safeScenarioCover(title: string, cover?: string): string {
    if (cover && (cover.startsWith("/assets/scenarios/") || cover.startsWith("/assets/scenario_covers/"))) {
        return cover;
    }
    return TrpgAvatar.scenarioCoverTextDataUri(title);
}

// 剧本卡封面 HTML：模板引擎不支持条件分支，因此在这里预先拼好再整段注入。
function scenarioCoverHtml(title: string, cover?: string): string {
    return `<img src="${scenarioEscapeHtml(safeScenarioCover(title, cover))}" alt="${scenarioEscapeHtml(title)}" data-user-content="true">`;
}

/**
 * 保存并发布按钮的冷却保护：触发后立即禁用按钮并在冷却期内忽略后续点击，
 * 避免连点导致短时间内重复创建 / 发布剧本。
 */
function runSaveButtonCooldown(button: HTMLElement | null, action: () => Promise<void>, cooldownMs = 3000): Promise<void> {
    if (!button) return action();
    if (button.dataset.saveCooldown === "true") return Promise.resolve();
    button.dataset.saveCooldown = "true";
    const control = button as HTMLButtonElement;
    const wasDisabled = control.disabled;
    control.disabled = true;
    return (async () => {
        try {
            await action();
        } finally {
            window.setTimeout(() => {
                control.disabled = wasDisabled;
                button.dataset.saveCooldown = "false";
            }, cooldownMs);
        }
    })();
}

function updateScenarioModalTitle(key: string, fallback: string): void {
    const label = document.getElementById("scenarioModalLabel");
    if (label) label.textContent = scenarioT(key, fallback);
}

function scenarioT(key: string, fallback: string, values: Record<string, string | number> = {}): string {
    return window.TrpgI18n?.t(key, fallback, values) || fallback;
}

function input(id: string): HTMLInputElement {
    return requiredElement(id) as HTMLInputElement;
}

function textarea(id: string): HTMLTextAreaElement {
    return requiredElement(id) as HTMLTextAreaElement;
}

function checkbox(id: string): HTMLInputElement {
    return requiredElement(id) as HTMLInputElement;
}

function image(id: string): HTMLImageElement {
    return requiredElement(id) as HTMLImageElement;
}

function requiredElement(id: string): HTMLElement {
    const element = document.getElementById(id);
    if (!element) throw new Error(`missing DOM element: ${id}`);
    return element;
}

function scenarioEscapeHtml(value: unknown): string {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function scenarioViewErrorMessage(error: unknown): string {
    return error instanceof Error ? error.message : String(error);
}

/**
 * 补充材料的角色与上限：与后端 ``scenario_supplements`` 保持一致。
 * 上限在前端先拦一次，避免用户传完几百 MB 才收到 400。
 */
const SCENARIO_SUPPLEMENT_MAX_FILES = 10;
const SCENARIO_SUPPLEMENT_MAX_BYTES = 20 * 1024 * 1024;
const SCENARIO_SUPPLEMENT_TOTAL_BYTES = 100 * 1024 * 1024;
/** 文件名里出现这些词按 KP 侧材料处理（中文提示词按子串匹配）。 */
const SCENARIO_KP_NAME_HINTS = ["主持人", "带标注", "答案", "真相", "时间线"];
/** 拉丁缩写要求词边界：``gm_mail.png`` 命中，``gmail.png`` 不命中。 */
const SCENARIO_KP_LATIN_RE = /(?<![a-z])(?:kp|dm|gm)(?![a-z])/i;

/**
 * 按文件名推断补充材料给谁看：含 KP/DM/GM/主持人/带标注/答案/真相/时间线 → ``kp``，其余 ``player``。
 *
 * 这里刻意与后端 :func:`infer_supplement_role` 用同一套规则，让弹窗里的默认值和
 * 服务端实际行为一致；用户仍可逐行改。
 */
function scenarioSupplementRoleFromName(filename: string): ScenarioSupplementRole {
    const raw = String(filename ?? "").trim();
    if (!raw) return "player";
    if (SCENARIO_KP_NAME_HINTS.some((hint) => raw.includes(hint))) return "kp";
    return SCENARIO_KP_LATIN_RE.test(raw) ? "kp" : "player";
}

function renderKnowledgeSection(section: KnowledgeSectionInfo): string {
    const option = (value: string, label: string, current: string): string =>
        `<option value="${value}"${value === current ? " selected" : ""}>${label}</option>`;
    const numberField = (label: string, field: string, value: number): string =>
        `<label class="form-group"><span>${label}</span><input type="number" class="form-control" data-field="${field}" value="${value}"></label>`;
    return `
        <details class="scenario-knowledge-item" data-section-key="${scenarioEscapeHtml(section.section_key)}">
            <summary>
                <span class="scenario-knowledge-title">${scenarioEscapeHtml(section.title)}</span>
                <span class="scenario-knowledge-meta">${section.chunk_ids.length} 块 · ${scenarioEscapeHtml(section.tier)}${section.is_constant ? " · 常驻" : ""}</span>
            </summary>
            <div class="scenario-knowledge-body">
                <p class="text-muted small">${scenarioEscapeHtml(section.preview)}</p>
                ${section.keyword_spoiler ? `<p class="scenario-knowledge-warning small">检测到可能剧透的关键词；玩家侧命中会泄露信息，建议把「关键词可见性」设为仅 KP。</p>` : ""}
                <div class="scenario-knowledge-grid">
                    <label class="form-group"><span>触发词（逗号分隔）</span><textarea class="form-control" rows="2" data-field="keywords">${scenarioEscapeHtml(section.keywords.join("、"))}</textarea></label>
                    <label class="form-group"><span>副键（逗号分隔）</span><textarea class="form-control" rows="2" data-field="secondary_keywords">${scenarioEscapeHtml(section.secondary_keywords.join("、"))}</textarea></label>
                    <label class="form-group"><span>副键逻辑</span><select class="form-select" data-field="secondary_logic">
                        ${option("and_any", "任一命中", section.secondary_logic)}
                        ${option("and_all", "全部命中", section.secondary_logic)}
                        ${option("not_any", "全不命中", section.secondary_logic)}
                        ${option("not_all", "非全命中", section.secondary_logic)}
                    </select></label>
                    <label class="form-group"><span>条目可见性</span><select class="form-select" data-field="visibility">
                        ${option("public", "公开", section.visibility)}
                        ${option("hidden", "隐藏", section.visibility)}
                        ${option("kp_only", "仅 KP", section.visibility)}
                    </select></label>
                    <label class="form-group"><span>关键词可见性</span><select class="form-select" data-field="keywords_visibility">
                        ${option("public", "公开", section.keywords_visibility)}
                        ${option("hidden", "隐藏", section.keywords_visibility)}
                        ${option("kp_only", "仅 KP", section.keywords_visibility)}
                    </select></label>
                    <label class="form-group"><span>分层</span><select class="form-select" data-field="tier">
                        ${option("core", "core（优先）", section.tier)}
                        ${option("background", "background", section.tier)}
                        ${option("archived", "archived（排除）", section.tier)}
                    </select></label>
                    <label class="form-group"><span>分组</span><input type="text" class="form-control" data-field="group" value="${scenarioEscapeHtml(section.group)}"></label>
                    ${numberField("分组权重", "group_weight", section.group_weight)}
                    ${numberField("优先级", "priority", section.priority)}
                    ${numberField("顺序", "order", section.order)}
                    ${numberField("概率 %", "probability", section.probability)}
                    ${numberField("粘滞轮", "sticky_rounds", section.sticky_rounds)}
                    ${numberField("冷却轮", "cooldown_rounds", section.cooldown_rounds)}
                    ${numberField("延迟轮", "delay_rounds", section.delay_rounds)}
                </div>
                <div class="scenario-knowledge-flags">
                    <label class="form-check"><input class="form-check-input" type="checkbox" data-field="is_constant"${section.is_constant ? " checked" : ""}><span>常驻注入</span></label>
                    <label class="form-check"><input class="form-check-input" type="checkbox" data-field="trigger_chunks"${section.trigger_chunks ? " checked" : ""}><span>允许递归触发</span></label>
                </div>
                <button type="button" class="btn btn-sm btn-primary" data-save-knowledge>保存本章节</button>
            </div>
        </details>`;
}

function canUseScenarioPermission(nodeId: string): boolean {
    const role = window.currentUser?.role || "USER";
    if (role === "OWNER" || role === "ADMIN") return true;
    return ["scenarios.preview", "scenarios.edit", "scenarios.delete"].includes(nodeId);
}

function canModifyScenario(scenario: Scenario): boolean {
    const role = window.currentUser?.role || "USER";
    if (role === "ADMIN" || role === "OWNER") return true;
    return String(scenario.owner_id ?? scenario.user_id ?? "") === String(window.currentUser?.user_id ?? "");
}

async function confirmScenarioSpoilerAccess(scenarioId: number): Promise<boolean> {
    const currentRoom = window.currentRoom;
    const playing = Boolean(
        currentRoom
        && !currentRoom.invisible_view
        && String(currentRoom.scenario_id || "") === String(scenarioId),
    );
    if (!playing) return true;
    return showLongPressConfirm("你正在进行这个剧本，继续查看可能会看到剧透。");
}

function showLongPressConfirm(message: string): Promise<boolean> {
    return new Promise((resolve) => {
        const modal = document.createElement("div");
        modal.className = "modal fade";
        modal.tabIndex = -1;
        modal.innerHTML = `
            <div class="modal-dialog">
                <div class="modal-content">
                    <div class="modal-header">
                        <h5 class="modal-title">${scenarioT("scenario.preview.warning_title", "防剧透提示")}</h5>
                        <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="关闭"></button>
                    </div>
                    <div class="modal-body"><p>${scenarioEscapeHtml(message)}</p></div>
                    <div class="modal-footer">
                        <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">${scenarioT("scenario.preview.cancel", "取消")}</button>
                        <button type="button" class="btn btn-danger long-press-confirm">${scenarioT("scenario.preview.confirm", "长按确认")}</button>
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(modal);
        const instance = new bootstrap.Modal(modal);
        let timer: number | null = null;
        let completed = false;
        const button = modal.querySelector<HTMLButtonElement>(".long-press-confirm");
        const clearTimer = () => {
            if (timer !== null) window.clearTimeout(timer);
            timer = null;
            button?.classList.remove("holding");
        };
        button?.addEventListener("pointerdown", () => {
            button.classList.add("holding");
            timer = window.setTimeout(() => {
                completed = true;
                instance.hide();
            }, 1200);
        });
        ["pointerup", "pointerleave", "pointercancel"].forEach((eventName) => {
            button?.addEventListener(eventName, clearTimer);
        });
        modal.addEventListener("hidden.bs.modal", () => {
            clearTimer();
            modal.remove();
            resolve(completed);
        });
        instance.show();
    });
}

/** 展示导入任务中的实际数据。所有图片只走本人当前任务的附件清单。 */
function scenarioImportReviewHtml(preview: ScenarioInput, job: ScenarioImportJob): string {
    const esc = scenarioEscapeHtml;
    const details = job.review;
    const info = preview as ScenarioInput & {
        conversion?: { warnings?: unknown[] };
        import_report?: { warnings?: unknown[] };
        narrative_summary?: { nodes?: number; edges?: number; repair_count?: number };
    };
    const modules = Array.isArray(preview.modules) ? preview.modules.filter((m) => m && typeof m === "object") : [];
    const scenes = modules.filter((m) => m.module_type === "scene");
    const endings = modules.filter((m) => m.module_type === "ending");
    const names = new Map(details?.nodes.map((node) => [String(node.id), node.title]));
    const conclusions = new Map(details?.nodes.filter((n) => n.kind === "ending").map((n) => [String(n.id), n.completion]));
    const routes = details?.routes || [];
    const assets = details?.assets || [];
    const assetIndices = new Map(assets.map((path, i) => [path, i]));
    const title = (key: unknown) => names.get(String(key)) || String(key || "未指定");
    const introLines = details?.start.public_intro;
    const intro = (Array.isArray(introLines) ? introLines.join("\n") : introLines)
        || modules.find((m) => m.module_type === "opening" && m.visibility === "public")?.content;
    const warnings = new Set<string>();
    for (const group of [info.conversion?.warnings, info.import_report?.warnings]) {
        if (Array.isArray(group)) group.filter(Boolean).forEach((w) => warnings.add(String((w as {message?: string}).message || w)));
    }
    if (!scenes.length) warnings.add("未识别出可调查的场景。请核对原文是否只被存成检索片段。");
    if (scenes.length === 1) warnings.add("只拆出一个场景。如果原作有多个地点，请重新分场。");
    if (!endings.length && !preview.allow_open_ending) warnings.add("没有独立结局，请核对收束方式。");
    if (endings.some((m) => !m.visibility || m.visibility === "public")) warnings.add("结局正文可能公开，请将含真相的模块设为仅主持人可见。");
    if (info.narrative_summary?.repair_count) {
        const changes = (details?.repairs || []).slice(0, 4).map((r) => `「${title(r.target)}」${r.action}`);
        warnings.add(`系统修复了 ${info.narrative_summary.repair_count} 处图谱结构，请核对路线与门槛。${changes.join("、")}`);
    }
    if (details && scenes.length > 1) {
        const places = new Set(details.nodes.filter((n) => n.kind !== "ending").map((n) => String(n.id)));
        const links = routes.filter((r) => places.has(String(r.from)) && places.has(String(r.to)));
        if (!links.length) warnings.add("不同场景之间没有移动路线，请检查地点连接。");
        else {
            const connected = new Set(links.flatMap((r) => [String(r.from), String(r.to)]));
            for (const scene of scenes) {
                if (!connected.has(String(scene.scene_id || scene.id))) warnings.add(`「${scene.title}」未连接其他场景，请核对路线。`);
            }
        }
    }
    const condition = (raw: unknown, depth = 0): string => {
        if (!raw || depth > 10) return "";
        if (typeof raw !== "object") return String(raw);
        const item = raw as Record<string, unknown>;
        if (item.note) return String(item.note);
        if (item.clue) return `已确认「${title(item.clue)}」`;
        if (item.item) return `持有「${title(item.item)}」`;
        if (item.not) return `不满足（${condition(item.not, depth + 1)}）`;
        for (const key of ["all", "any"]) {
            const values = item[key];
            if (Array.isArray(values)) return "（" + values.map((v) => condition(v, depth + 1)).join(key === "all" ? " 且 " : " 或 ") + "）";
        }
        return JSON.stringify(raw);
    };
    const file = (value: unknown, label: string): string => {
        const path = String(value || "").replace(`/assets/scenarios/scenario-${job.script_id}/`, "").replace(/^\.\//, "");
        const index = assetIndices.get(path);
        if (index === undefined) {
            if (job.metadata?.mode === "package" && details) warnings.add(`「${label}」缺少附件 · ${path || "未指定文件"}`);
            return `<small>${esc(path || "未找到附件")}</small>`;
        }
        const image = /\.(png|gif|jpe?g|webp)$/i.test(path)
            ? `<img loading="lazy" alt="${esc(label)}" src="/api/scripts/import/${encodeURIComponent(job.id)}/images/${index}">` : "";
        return `${image}<small>${esc(path)}</small>`;
    };
    const handouts: string[] = [];
    const maps = new Map<string, string[]>();
    const cards = { scenes: [] as string[], endings: [] as string[], other: [] as string[] };
    for (const m of modules) {
        const section = m.module_type === "scene" ? "scenes" : m.module_type === "ending" ? "endings" : "other";
        const source = (m as ScenarioModule & { source_ref?: { pdf_pages?: string; line_start?: number; line_end?: number } }).source_ref;
        const ref = source?.pdf_pages ? `PDF 第 ${source.pdf_pages} 页` : source?.line_start ? `原文 ${source.line_start}–${source.line_end || source.line_start} 行` : "";
        const access = m.visibility === "public" ? "公开" : m.visibility === "kp" || String(m.visibility) === "kp_only" ? "仅主持人" : m.visibility ? "隐藏" : "未标记";
        const caption = m.title || m.id;
        const triggers = Array.isArray(m.triggers) ? m.triggers.filter(Boolean) : [];
        for (const trigger of triggers) {
            const label = trigger.display_name || trigger.keyword || "未命名资料";
            const asset = (trigger as ScenarioTrigger & {asset?: string}).asset || trigger.asset_path || trigger.asset_url;
            const media = ["image", "file"].includes(trigger.content_mode) ? file(asset, label) : "";
            handouts.push(`<article><small>${esc(caption)} · ${trigger.visibility === "kp_only" ? "仅主持人" : "玩家资料"}</small>
                <h6>${esc(label)}</h6><p>${esc(condition(trigger.condition) || "未标明发放条件")}</p>${media}
                ${trigger.content ? `<p>${esc(trigger.content)}</p>` : ""}</article>`);
        }
        const map = preview.map_config?.[String(m.scene_id || m.id)];
        if (map?.background_url) {
            const rooms = maps.get(map.background_url) || [];
            rooms.push(caption);
            maps.set(map.background_url, rooms);
        }
        const completion = condition(conclusions.get(String(m.scene_id || m.id)));
        cards[section].push(`<details data-review-card="${section}"><summary>${esc(caption)}<small>${esc(access)}${triggers.length ? ` · ${triggers.length} 份资料` : ""}</small></summary>
            ${ref ? `<small>${esc(ref)}</small>` : ""}${completion ? `<small>达成条件 · ${esc(completion)}</small>` : ""}<p>${esc(m.content || m.summary || "正文为空")}</p></details>`);
    }
    const triggerCount = handouts.length;
    for (const [path, rooms] of maps) {
        handouts.push(`<article><h6>场景底图 · ${esc(rooms.join("、"))}</h6>${file(path, "场景底图")}</article>`);
    }
    const cover = preview.cover && job.metadata?.mode === "package" ? file(preview.cover, "封面") : "";
    if (cover) handouts.unshift(`<article><h6>封面</h6>${cover}</article>`);
    const routeRows = routes.map((r) => `<article><b>${esc(title(r.from))} ${r.bidirectional ? "↔" : "→"} ${esc(title(r.to))}</b>
        <small>${esc(condition(r.condition) || "无附加条件")}</small></article>`);
    const first = details?.start.location_id;
    const checks = [...warnings];
    const stats = [
        [scenes.length, "场景"], [details?.nodes.length ?? info.narrative_summary?.nodes ?? 0, "图谱节点"],
        [routes.length, "路线"], [triggerCount, "触发器"], [endings.length, "结局"],
    ].map(([count, label]) => `<div><b>${count}</b>${label}</div>`).join("");
    const tabs = [
        ["intro", "开场"], ["scenes", "场景"], ["routes", "路线"], ["handouts", "资料与发放"],
        ["endings", "结局"], ["other", "其他模块"], ["meta", "基本信息"],
    ].map(([key, label]) => `<button type="button" class="btn btn-sm" data-review-tab="${key}" aria-pressed="${key === "intro"}">${label}</button>`).join("");
    const modulePanel = (key: keyof typeof cards) => cards[key].join("") || "<p>没有这类模块</p>";
    return `<div class="scenario-review-stats">${stats}</div>
        ${checks.length ? `<details class="alert alert-warning" data-review-warnings open><summary>有 ${checks.length} 项需要核对</summary>
            <ul class="mb-0">${checks.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>
            <button type="button" class="btn btn-sm btn-outline-dark mt-2" data-review-copy>复制给 AI 复核</button>
            <textarea class="form-control mt-2" rows="4" aria-label="复核提示词" data-review-prompt readonly hidden></textarea></details>` : ""}
        <nav class="scenario-review-tabs" aria-label="预览内容">${tabs}</nav>
        <section data-review-panel="intro"><small>玩家开场${first ? ` · ${esc(title(first))}` : ""}</small>
            <p class="scenario-review-intro">${esc(intro || "未指定固定开场。请核对首幕是否说明玩家的目标。")}</p>
            <small>共 ${modules.length} 个模块 · ${details?.edges ?? info.narrative_summary?.edges ?? 0} 条图谱关系 · ${assets.length} 个包内附件</small></section>
        <section data-review-panel="scenes" hidden>${modulePanel("scenes")}</section>
        <section data-review-panel="routes" hidden>${routeRows.join("") || "没有移动路线"}</section>
        <section data-review-panel="handouts" hidden>${handouts.join("") || "没有登记可发放的资料"}</section>
        <section data-review-panel="endings" hidden>${modulePanel("endings")}</section>
        <section data-review-panel="other" hidden>${modulePanel("other")}</section>`;
}
