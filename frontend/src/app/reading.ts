// Per-viewer status. Only the server clock can release queued actions.
interface ReadingState {
    active: boolean;
    team: string;
    id: string;
    ms: number;
    ready: boolean;
    submitted: boolean;
    extended: boolean;
    members: { name: string; ready: boolean; self: boolean }[];
}

const readingPanel = (() => {
    let timer = 0;
    let refreshTimer = 0;
    let revision = 0;
    let current = "";
    let deadline = 0;
    let pending = false;
    const waiting = new Set<() => void>();

    function waitForChange(ms: number): Promise<void> {
        // Socket invalidations usually release the queue immediately. On a lost
        // event use a bounded fallback instead of polling every half second.
        return new Promise(resolve => {
            const done = () => {
                window.clearTimeout(timeout);
                waiting.delete(done);
                resolve();
            };
            const timeout = window.setTimeout(done, Math.min(ms, 4000));
            waiting.add(done);
        });
    }

    function changed(): void {
        waiting.forEach(done => done());
        schedule();
    }

    function scope(): string {
        const room = getCurrentRoom();
        return room && !room.archived && !room.invisible_view && room.ai_kp_enabled !== false
            ? String(room.id) + "/" + String(getCurrentUserId()) : "";
    }

    function clear(): void {
        ++revision;
        current = "";
        pending = false;
        window.clearInterval(timer);
        window.clearTimeout(refreshTimer);
        const bar = document.getElementById("chatReading");
        if (bar) bar.hidden = true;
        document.getElementById("readingMembers")?.replaceChildren();
    }

    function schedule(delay = 90): void {
        window.clearTimeout(refreshTimer);
        refreshTimer = window.setTimeout(() => void sync(), delay);
    }

    function render(state: ReadingState): void {
        const bar = document.getElementById("chatReading");
        if (!bar || !state.active) return clear();
        const clock = bar.querySelector<HTMLElement>("#readingClock")!;
        const names = bar.querySelector<HTMLElement>("#readingMembers")!;
        const ready = bar.querySelector<HTMLButtonElement>("#readingReady")!;
        const extend = bar.querySelector<HTMLButtonElement>("#readingExtend")!;
        const label = bar.querySelector<HTMLElement>("#readingLabel")!;
        const history = document.getElementById("chatHistory");
        const follow = history && followsChatTail(history);
        label.textContent = state.submitted ? "行动已排队" : state.ready ? "等待队友" :
            state.team && state.team !== "默认队" ? state.team + " · 阅读中" : "阅读剧情";
        label.title = state.team + " · 同场阅读";
        names.replaceChildren(...state.members.map(member => {
            const name = document.createElement("span");
            name.className = member.ready ? "is-ready" : "is-reading";
            name.textContent = member.name + (member.self ? "（我）" : "");
            name.title = name.textContent + (member.ready ? " · 已准备" : " · 阅读中");
            name.setAttribute("aria-label", name.title);
            return name;
        }));
        ready.textContent = state.ready ? "已准备" : "我看完了";
        ready.disabled = state.ready;
        extend.textContent = state.extended ? "已延长 15 秒" : "再等 15 秒";
        extend.disabled = state.extended || state.ready;
        ready.onclick = () => void sync("ready", state.id);
        extend.onclick = () => void sync("extend", state.id);
        deadline = performance.now() + state.ms;
        const tick = () => {
            if (!current || current !== scope()) return clear();
            const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
            const text = seconds ? seconds + " 秒" : "同步中";
            if (clock.textContent !== text) clock.textContent = text;
        };
        window.clearInterval(timer);
        timer = window.setInterval(tick, 250);
        tick();
        bar.hidden = false;
        if (follow && history) history.scrollTop = history.scrollHeight;
        // Event-driven in normal use. Resync after a lost socket event or background tab.
        schedule(Math.min(5000, state.ms + 50));
    }

    async function sync(action?: "ready" | "extend", id?: string): Promise<void> {
        const owner = scope();
        if (!owner || !document.getElementById("chatReading")) return clear();
        if (current !== owner) clear();
        if (pending) { schedule(200); return; }
        current = owner;
        pending = Boolean(action);
        const seq = ++revision;
        const url = "/api/rooms/" + encodeURIComponent(String(getCurrentRoom()!.id)) + "/reading";
        try {
            const result = action
                ? await TrpgApi.post<ApiResponse<ReadingState>>(url, {id, action})
                : await TrpgApi.get<ApiResponse<ReadingState>>(url);
            if (seq !== revision || owner !== scope()) return;
            if (result.success && result.data) render(result.data);
            else clear();
        } catch {
            if (seq !== revision || owner !== scope()) return;
            if (action) showNotification("正在重新核对本轮阅读状态", "info");
            if (deadline < performance.now() - 3000) clear();
            else schedule(1000);
        } finally {
            if (seq === revision) pending = false;
        }
    }

    function submitted(batch: NonNullable<ChatMessage["joint_window"]>): void {
        // The last submission closes the round before the socket refresh. Never
        // leave an actionable button bound to the previous round during a reply.
        if (batch.ms <= 0) return clear();
        const ready = document.querySelector<HTMLButtonElement>("#readingReady");
        const extend = document.querySelector<HTMLButtonElement>("#readingExtend");
        if (ready && extend) ready.disabled = extend.disabled = true;
        schedule();
    }
    return {clear, schedule, submitted, changed, waitForChange};
})();

function teamBadge(team: string): string {
    return '<span class="message-team" title="发言时的编队"><i class="fa fa-flag" aria-hidden="true"></i> '
        + chatEscapeHtml(team) + '</span>';
}

// Keep the user's draft and the open picker across room presence updates.
function renderTeamPicker(room: Room | null, members: RoomMember[]): void {
    const picker = document.querySelector<HTMLDetailsElement>("#roomTeam");
    if (!picker) return;
    const selfId = String(window.currentUser?.user_id || "");
    const self = members.find(m => String(m.user_id) === selfId);
    const input = picker.querySelector<HTMLInputElement>("#teamName")!;
    const error = picker.querySelector<HTMLElement>("#teamError")!;
    const choices = picker.querySelector<HTMLElement>("#teamChoices")!;
    const key = room ? room.id + "/" + selfId : "";
    const visible = !!room && !room.archived && room.ai_kp_enabled !== false && !!self?.character_card?.name
        && !self.is_ai_player && self.control_mode !== "ai" && window.currentUser?.access !== "SPECTATOR";
    if (picker.dataset.scope !== key || !visible) {
        picker.open = false;
        picker.dataset.scope = key;
        input.value = "";
        error.textContent = "";
        choices.replaceChildren();
        picker.removeAttribute("aria-busy");
    }
    picker.hidden = !visible;
    if (!visible || !self || !room) return;
    const rid = room.id;
    const selected = self.team_name || "默认队";
    picker.querySelector<HTMLElement>("#teamCurrent")!.textContent = selected;
    const groups = new Map<string, string[]>([["默认队", []]]);
    for (const member of members) {
        const name = member.character_card?.name;
        const team = member.team_name || "默认队";
        if (!name || member.is_ai_player || member.control_mode === "ai" || team === "单独行动") continue;
        if (!groups.has(team)) groups.set(team, []);
        groups.get(team)!.push(name);
    }
    const here = () => picker.dataset.scope === key && getCurrentRoom()?.id === rid
        && String(window.currentUser?.user_id) === selfId;
    async function change(action: string, name?: string): Promise<void> {
        if (!here() || picker!.hasAttribute("aria-busy")) return;
        picker!.setAttribute("aria-busy", "true");
        error.textContent = "";
        try {
            const response = await TrpgApi.put<ApiResponse<{name: string}>>(
                "/api/rooms/" + encodeURIComponent(rid) + "/team", {action, name});
            if (!here()) return;
            if (!response.success || !response.data) throw new Error(response.message || "调整编队失败");
            input.value = "";
            picker!.open = false;
            showNotification(response.data.name === "单独行动" ? "已切换为单独行动" : "当前编队 · " + response.data.name, "success");
            readingPanel.schedule();
            await window.refreshCurrentRoomMembers?.();
        } catch (err) {
            if (here()) error.textContent = err instanceof Error ? err.message : "调整编队失败，请重试。";
        } finally {
            if (here()) picker!.removeAttribute("aria-busy");
        }
    }
    groups.set("单独行动", []);
    choices.replaceChildren(...Array.from(groups, ([team, names]) => {
        const button = document.createElement("button");
        button.type = "button";
        const title = document.createElement("strong");
        title.textContent = team;
        const hint = document.createElement("small");
        hint.textContent = team === "单独行动" ? "无需等候，不合并行动" : names.join("、") || "暂时无人";
        hint.title = hint.textContent;
        const state = document.createElement("span");
        state.textContent = selected === team ? "✓ 当前" : team === "默认队" ? "归队" : team === "单独行动" ? "切换" : "加入";
        button.append(title, hint, state);
        button.disabled = selected === team;
        button.onclick = () => {
            if (team === "默认队") void change("leave");
            else if (team === "单独行动") void change("solo");
            else void change("join", team);
        };
        return button;
    }));
    picker.querySelector<HTMLFormElement>("#teamCreate")!.onsubmit = e => {
        e.preventDefault();
        if (input.value.trim()) void change("create", input.value.trim());
    };
}
