/* 仅接收后端为当前玩家裁过的地点与目击记录。地图浏览和建议行动不写房间状态。 */
(function () {
    "use strict";

    const icons = {
        place: "M4 21V8l8-5 8 5v13M2 21h20M9 21v-7h6v7M8 10h1m6 0h1",
        street: "M4 20L8 4m12 16L16 4M12 4v3m0 4v3m0 4v2",
        mail: "M3 5h18v14H3z M3 6l9 7 9-7",
        press: "M5 4h16v15q0 2-2 2H5q-2 0-2-2V8h2m0 0v9m4-9h8m-8 4h8m-8 4h4",
        room: "M5 21V4l10-1v18m0-16h4v16m-17 0h20m-11-8h1",
        here: "M12 22C10 19 4 14 4 9a8 8 0 1 1 16 0c0 5-6 10-8 13ZM15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z",
        focus: "M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 1v6m0 10v6M1 12h6m10 0h6",
        grid: "M3 3h18v18H3ZM9 3v18m6-18v18M3 9h18M3 15h18",
        overview: "M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3ZM9 3v15m6-12v15",
        back: "M15 5l-7 7 7 7",
        open: "M5 15l7-7 7 7",
        close: "M5 5l14 14M19 5L5 19",
    };

    function add(parent, tag, cls, text) {
        const element = document.createElement(tag);
        element.className = cls;
        if (text) element.textContent = text;
        parent.appendChild(element);
        return element;
    }

    function symbol(parent, key) {
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        const path = document.createElementNS(ns, "path");
        path.setAttribute("d", icons[key]);
        svg.appendChild(path);
        parent.appendChild(svg);
    }

    function button(parent, label, fn, cls = "", icon = "", compact = false) {
        const b = add(parent, "button", cls);
        b.type = "button";
        b.title = label;
        b.setAttribute("aria-label", label);
        if (icon) symbol(b, icon);
        if (!compact) add(b, "span", "vmj-truncate", label);
        b.addEventListener("click", fn);
        return b;
    }

    function placeIcon(p) {
        if (p.parent) return "room";
        if (/邮局|邮政/.test(p.title)) return "mail";
        if (/报社|公报/.test(p.title)) return "press";
        return /街|路口|小路|小巷/.test(p.title) ? "street" : "place";
    }

    const statuses = { visible: "在场", fleeing: "正在逃离", last_seen: "脱离视野", lost: "失去踪迹" };
    function sighting(p) {
        const age = Number(p.age);
        return [statuses[p.state], p.direction, age > 0 && p.state !== "visible" ? age + " 轮前" : ""]
            .filter(Boolean).join(" · ");
    }

    function createJourney(host, ctx, redraw) {
        const root = add(host, "section", "vmj");
        root.hidden = true;
        root.setAttribute("aria-label", "调查位置");
        let model, places, members, npcs;
        let background = "", signature = "", mode = "auto", inside = "", panel = "";
        let pins = [], covered = new Set(), readOnly = false, suspended = false;
        let selection = "", oldLayer = "";
        let narrow = host.clientWidth < 248;
        let unavailable = false;
        const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

        function fill(text) {
            const input = document.getElementById("chatInput");
            const room = window.currentRoom;
            if (!input || input.disabled || !room || room.archived || room.ai_kp_enabled === false ||
                (window.currentUser?.user_id != null && String(window.currentUser.user_id) !== model.self) ||
                String(room.id) !== String(ctx.room.id)) {
                ctx.notify("请在可向 KP 发言的原房间里使用。", "info");
                return;
            }
            if (input.value.trim()) {
                ctx.notify("输入框已有草稿，请先发送或清空。", "info");
                input.focus();
                return;
            }
            if (typeof window.setChatSendTarget === "function") window.setChatSendTarget("kp");
            input.value = String(text).replace(/[\r\n]+/g, " ");
            input.dispatchEvent(new Event("input", { bubbles: true }));
            const expand = host.closest("#wsMapBox.is-large")?.querySelector("#wsMiniExpand");
            if (expand) expand.click();
            input.focus();
            closePanel();
        }

        function path(id, detail) {
            const spot = places.get(id);
            const parent = places.get(spot?.parent)?.title;
            return [parent?.replace(/(?:大堂|大厅)$/, "") || parent, spot?.title, detail].filter(Boolean).join(" › ") || "位置待确认";
        }

        function showPanel(view, id = "") {
            panel = view;
            selection = id;
            render();
        }

        function closePanel() {
            if (panel) showPanel("");
        }

        function layer() {
            if (mode === "manual") return "manual";
            if ((mode === "auto" && !narrow || mode === "real") && background && !unavailable) return "real";
            return inside ? "interior" : "overview";
        }

        function switchTo(next, building = "") {
            mode = next;
            inside = building;
            panel = "";
            render(true);
        }

        function home() {
            const self = members.find(p => p.id === model.self);
            return path(model.location, self?.detail);
        }

        function anchor(p) {
            for (const candidate of [p, p?.overview]) {
                if (Number.isFinite(candidate?.x) && Number.isFinite(candidate?.y) &&
                    (!candidate.area_id || candidate.area_id === model.area_id)) return candidate;
            }
            return null;
        }

        function position() {
            if (!pins.length) return;
            const zoom = ctx.getCamera().zoom;
            for (const { node, point, minZoom } of pins) {
                const screen = ctx.worldToScreen(point.x, point.y);
                node.classList.toggle("vmj-compact", zoom < minZoom);
                const lift = Math.max(10, Math.min(24, 6 + 27 * zoom));
                node.style.transform = "translate(" + Math.round(screen.x) + "px," + Math.round(screen.y - lift) + "px) translate(-50%,-100%)";
            }
        }

        function focus(board, view) {
            if (mode !== "auto" && !inside) return;
            if (view === "real") {
                const p = pins.find(pin => pin.node.classList.contains("is-current"))?.point;
                if (!p) return;
                const camera = ctx.getCamera();
                const spot = ctx.worldToScreen(p.x, p.y), size = ctx.getViewport();
                if (spot.x < 40 || spot.x > size.width - 40 || spot.y < 70 || spot.y > size.height - 60) {
                    ctx.setCamera({ x: -p.x * camera.zoom, y: -p.y * camera.zoom, zoom: camera.zoom });
                }
            } else {
                const active = board.querySelector(".is-current");
                if (active) {
                    board.scrollTop = active.offsetTop - (board.clientHeight - active.clientHeight) / 2;
                    board.scrollLeft = active.offsetLeft - (board.clientWidth - active.clientWidth) / 2;
                }
            }
        }

        function drawBadge(pin, person, npc) {
            const badge = add(pin, "span", "vmj-badge", Array.from(person.name)[0]);
            badge.dataset.actor = (npc ? "npc:" : "pc:") + person.id;
            badge.title = [person.name, npc ? sighting(person) : "", path(person.location, person.detail)].filter(Boolean).join(" · ");
            if (npc) badge.dataset.state = person.state;
            else if (person.id === model.self) badge.classList.add("is-self");
        }

        function drawPlaces(board, view) {
            const real = view === "real";
            const shown = Array.from(places.values()).filter(p => {
                if (real) return anchor(p);
                if (view === "interior") return p.parent === inside || p.id === inside;
                return !places.has(p.parent);
            });
            const ids = new Set(shown.map(p => p.id));
            function target(id) {
                const seen = new Set();
                while (id && !ids.has(id) && !seen.has(id)) {
                    seen.add(id);
                    id = places.get(id)?.parent;
                }
                return ids.has(id) ? id : undefined;
            }
            const at = person => target(person.anchor) || target(person.location);
            const buckets = new Map(shown.map(p => [p.id, []]));
            members.forEach(p => {
                const group = buckets.get(at(p));
                if (!group) return;
                group.push([p, false]);
                if (real) covered.add(p.id);
            });
            npcs.forEach(p => {
                if (p.state !== "lost") buckets.get(at(p))?.push([p, true]);
            });
            const current = at(members.find(p => p.id === model.self) || {location: model.location});
            for (const place of shown) {
                const list = buckets.get(place.id);
                const label = place.title + (list.length ? " · " + list.map(([p]) => p.name).join("、") : "");
                const pin = button(board, label, () => showPanel("place", place.id), "vmj-pin", "", true);
                if (current === place.id) pin.classList.add("is-current");
                if (real) pins.push({node: pin, point: anchor(place), minZoom: 0});
                const heading = add(pin, "span", "vmj-sign");
                symbol(heading, placeIcon(place));
                add(heading, "span", "vmj-truncate", place.title);
                if (!list.length) continue;
                const crowd = add(pin, "span", "vmj-crowd");
                list.slice(0, 5).forEach(([p, npc]) => drawBadge(crowd, p, npc));
                if (list.length > 5) add(crowd, "span", "vmj-more", "+" + (list.length - 5));
                if (real && list.length > 1) {
                    const count = list.filter(([p]) => p.state !== "last_seen").length;
                    add(pin, "span", "vmj-count", count ? String(count) : "？");
                    pin.classList.add("vmj-group");
                }
                if (list.some(([p]) => p.state === "fleeing")) pin.classList.add("is-fleeing");
                if (list.some(([p]) => p.state === "last_seen")) pin.classList.add("has-ghost");
            }
            if (real) {
                // Calibrated maps already have labels. Compact overlapping crowds
                // to a single count at small scales, keeping each anchor fixed.
                for (const pin of pins) pin.width = pin.node.offsetWidth;
                for (const pin of pins) {
                    if (!pin.node.classList.contains("vmj-group")) continue;
                    for (const other of pins) {
                        if (pin === other) continue;
                        const distance = Math.hypot(other.point.x - pin.point.x, other.point.y - pin.point.y);
                        pin.minZoom = Math.max(pin.minZoom, (pin.width + other.width + 6) / (2 * distance));
                    }
                }
                position();
            }
        }

        function drawTools(bar, view) {
            if (view === "manual") {
                add(bar, "span", "vmj-sandbox-note", "仅供推演，不改变剧情位置");
                button(bar, "跟随剧情", () => switchTo("auto"), "", "focus");
                return;
            }
            if (view === "interior" || view === "real") {
                button(bar, "返回大图", () => switchTo("overview"), "", "back");
            } else {
                add(bar, "span", "vmj-caption", "地点示意");
            }
            if (view === "interior") add(bar, "span", "vmj-truncate vmj-inside", places.get(inside).title);
            add(bar, "span", "vmj-spacer");
            if (narrow && view === "overview" && background && !unavailable) button(bar, "底图", () => switchTo("real"));
            if (!readOnly) {
                const sandbox = button(bar, "战术沙盘", () => switchTo("manual"), "vmj-sandbox", "grid");
                sandbox.title = "战术沙盘 · 拖动棋子会同步到房间沙盘，不改变剧情位置";
            }
            const follow = button(bar, "跟随我的位置", () => switchTo("auto"), "", "focus", true);
            follow.setAttribute("aria-pressed", String(mode === "auto"));
        }

        function drawFooter(footer) {
            const main = button(footer, home(), () => showPanel("team"), "vmj-home", "here");
            symbol(main, "open");
            const nearby = members.filter(p => p.location === model.location);
            const names = nearby.map(p => p.name).join("、");
            const split = members.length - nearby.length;
            button(footer, [names || "队伍位置", split ? "另 " + split + " 人" : ""].filter(Boolean).join(" · "),
                () => showPanel("team"), "vmj-team");
            const chase = npcs.find(p => p.state === "fleeing" || p.state === "last_seen");
            if (npcs.length) {
                button(footer, chase ? chase.name + " · " + statuses[chase.state] : "人物 " + npcs.length,
                    () => showPanel("contacts"), "vmj-contacts" + (chase ? " is-urgent" : ""));
            }
        }

        function drawPeople(list, people) {
            for (const person of people) {
                const row = add(list, "div", "vmj-row");
                drawBadge(row, person, false);
                add(row, "b", "", person.name);
                add(row, "span", "", path(person.location, person.detail));
            }
        }

        function drawNPCs(list, contacts, hints = false) {
            for (const person of contacts) {
                const row = add(list, "div", "vmj-row vmj-npc");
                drawBadge(row, person, true);
                add(row, "b", "", person.name);
                add(row, "span", "", sighting(person));
                const lost = person.state === "last_seen" || person.state === "lost";
                add(row, "small", "", (lost ? "最后目击 · " : "") + path(person.location, person.detail));
                if (!hints) continue;
                const actions = add(row, "div", "vmj-actions");
                if (person.state !== "visible") {
                    button(actions, "追赶", () => fill("追赶" + person.name));
                    button(actions, "侦查", () => fill("侦查" + person.name + "的行踪"));
                    button(actions, "打听", () => fill("向附近的人打听" + person.name + "的去向"));
                } else {
                    button(actions, "交谈", () => fill("对" + person.name + "说，"));
                }
            }
        }

        function drawPanel() {
            const sheet = add(root, "section", "vmj-sheet");
            const head = add(sheet, "div", "vmj-heading");
            const place = places.get(selection);
            add(head, "b", "vmj-truncate", place ? place.title : panel === "contacts" ? "人物行踪" : "调查员位置");
            if (panel === "contacts") {
                // Open-ended play is the default. This opt-in lasts only as long as
                // the current panel and never unlocks information or sends a turn.
                const hints = button(head, "行动提示", () => {
                    const show = hints.getAttribute("aria-pressed") !== "true";
                    hints.setAttribute("aria-pressed", String(show));
                    list.replaceChildren();
                    drawNPCs(list, npcs, show);
                }, "vmj-hints");
                hints.setAttribute("aria-pressed", "false");
            }
            button(head, "收起", closePanel, "", "close", true);
            const list = add(sheet, "div", "vmj-list");
            if (place) {
                const rooms = Array.from(places.values()).filter(p => p.parent === place.id);
                const nearby = p => (p.anchor || p.location) === place.id ||
                    rooms.some(r => (p.anchor || p.location) === r.id);
                const locals = members.filter(nearby);
                const contacts = npcs.filter(p => nearby(p) && p.state !== "lost");
                const actions = add(list, "div", "vmj-actions");
                if (place.action && place.id !== model.location) {
                    const go = button(actions, "前往这里", () => fill(place.action));
                    go.title = "只填入聊天框，确认后请手动发送给 KP";
                }
                if (rooms.length) button(actions, "室内示意", () => switchTo("overview", place.id));
                drawPeople(list, locals);
                drawNPCs(list, contacts);
                if (!locals.length && !contacts.length) add(list, "p", "vmj-empty", "暂无目击记录");
            } else if (panel === "team") {
                drawPeople(list, members);
                if (npcs.length) button(list, "查看人物行踪", () => showPanel("contacts"), "vmj-link");
            } else {
                drawNPCs(list, npcs);
            }
        }

        function markers() {
            return new Map(Array.from(root.querySelectorAll(".vmj-board [data-actor]"),
                el => [el.dataset.actor, el.getBoundingClientRect()]));
        }

        function render(recenter = false) {
            const enabled = model && !suspended;
            const view = enabled ? layer() : "";
            const animate = view && view === oldLayer && !reduced.matches && !panel;
            const from = animate ? markers() : null;
            const top = root.querySelector(".vmj-board")?.scrollTop || 0;
            const left = root.querySelector(".vmj-board")?.scrollLeft || 0;
            const listTop = root.querySelector(".vmj-list")?.scrollTop || 0;
            oldLayer = view;
            pins = [];
            covered.clear();
            root.replaceChildren();
            root.hidden = !enabled;
            host.classList.toggle("vmj-follow", !!enabled && view !== "manual");
            redraw();
            if (!enabled) return;
            root.dataset.view = view;
            const bar = add(root, "div", "vmj-tools");
            drawTools(bar, view);
            if (view === "manual") return;
            const board = add(root, "div", "vmj-board");
            drawPlaces(board, view);
            drawFooter(add(root, "div", "vmj-footer"));
            if (panel) drawPanel();
            if (recenter) focus(board, view);
            else { board.scrollTop = top; board.scrollLeft = left; }
            if (panel) root.querySelector(".vmj-list").scrollTop = listTop;
            if (!from) return;
            for (const el of board.querySelectorAll("[data-actor]")) {
                const before = from.get(el.dataset.actor);
                if (!before || !el.animate) continue;
                const rect = el.getBoundingClientRect();
                const dx = before.left - rect.left, dy = before.top - rect.top;
                if (Math.abs(dx) + Math.abs(dy) < 1) continue;
                el.animate([{ transform: "translate(" + dx + "px," + dy + "px)" }, { transform: "none" }],
                    { duration: el.dataset.state === "fleeing" ? 270 : 480, easing: "ease-in-out" });
            }
        }

        function update(data, blocked) {
            const next = data?.journey;
            const valid = next && String(next.self) === String(ctx.user.id) && next.places?.length &&
                Array.isArray(next.members) && Array.isArray(next.npcs);
            readOnly = !!next?.read_only;
            suspended = blocked;
            const fingerprint = JSON.stringify([valid ? next : null, data?.map?.background, suspended]);
            if (signature === fingerprint) return;
            signature = fingerprint;
            const moved = next?.location !== model?.location || next?.area_id !== model?.area_id;
            model = valid ? next : null;
            places = new Map((model?.places || []).map(p => [p.id, p]));
            members = model?.members || [];
            npcs = model?.npcs || [];
            if (background !== data?.map?.background) unavailable = false;
            background = data?.map?.background || "";
            if (!model || (mode === "manual" && readOnly)) mode = "auto";
            if (!places.has(inside)) inside = "";
            if ((selection && !places.has(selection)) || (panel === "contacts" && !npcs.length) || !model) panel = "";
            render(moved && mode === "auto");
        }

        return {
            update, position, closePanel,
            backgroundReady(url, size) {
                if (!model || background !== url || suspended) return;
                if (unavailable !== !size) {
                    unavailable = !size;
                    render();
                }
                if (!size || mode !== "auto" || !host.closest("[data-mini-map]")) return;
                const viewport = ctx.getViewport();
                if (viewport.width > 1 && viewport.height > 1 && size.width > 1 && size.height > 1) {
                    const zoom = Math.min(viewport.width / size.width, viewport.height / size.height, 1.6);
                    ctx.setCamera({x: 0, y: 0, zoom});
                }
            },
            resize() {
                const nextNarrow = host.clientWidth < 248;
                if (nextNarrow === narrow || !host.clientWidth) return;
                narrow = nextNarrow;
                if (model) render(true);
            },
            readOnly: () => readOnly,
            active: () => !root.hidden,
            manual: () => layer() === "manual",
            hideToken: token => !root.hidden && mode !== "manual" && (readOnly || layer() !== "real" ||
                !!token.owner_user_id && covered.has(String(token.owner_user_id))),
            destroy() {
                root.remove();
                host.classList.remove("vmj-follow");
            },
        };
    }

    window.VeilJourney = { create: createJourney };
})();
