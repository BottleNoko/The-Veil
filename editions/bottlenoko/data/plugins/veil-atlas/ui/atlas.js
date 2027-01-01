/* The Veil · investigation atlas. No tabletop imports and no automatic travel. */
(() => {
    "use strict";
    const glyphs = {
        pin: "M12 22S4.5 14 4.5 9.5a7.5 7.5 0 1 1 15 0C19.5 14 12 22 12 22Z M14.5 9.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
        graph: "M7 12h5V5h5 M12 12v7h5 M2 10h5v4H2z M17 3h5v4h-5z M17 17h5v4h-5z",
        map: "M3 5l6-2 6 3 6-2v15l-6 2-6-3-6 2V5Z M9 3v15 M15 6v15",
        user: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21a8 8 0 1 1 16 0",
        target: "M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M12 1v5m0 12v5M1 12h5m12 0h5M13 12a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
        plus: "M5 12h14M12 5v14", minus: "M5 12h14", x: "M6 6l12 12M6 18 18 6",
        arrow: "M4 12h16m-6-6 6 6-6 6", back: "M20 12H4m6-6-6 6 6 6",
        pencil: "M4 16 16 4l4 4L8 20H4v-4Z M13 7l4 4",
        eye: "M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
        list: "M8 6h13M8 12h13M8 18h13M3 6h.4M3 12h.4M3 18h.4",
        compass: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M16 8l-3 6-5 2 3-6 5-2Z"
    };
    function node(tag, cls, text) {
        const el = document.createElement(tag);
        el.className = cls ? "iva-" + cls : "";
        if (text != null) el.textContent = text;
        return el;
    }
    function icon(name) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
        svg.setAttribute("viewBox","0 0 24 24");
        svg.setAttribute("aria-hidden","true");
        const path = document.createElementNS(svg.namespaceURI,"path");
        path.setAttribute("d",glyphs[name]);
        svg.append(path);
        return svg;
    }
    function button(cls, title, fn, symbol, show = true) {
        const el = node("button", cls, show ? title : "");
        el.type = "button";
        el.setAttribute("aria-label", title);
        el.title = title;
        if (symbol) el.prepend(icon(symbol));
        el.addEventListener("click",fn);
        return el;
    }
    const tool = (name, title, fn) => button("tool",title,fn,name,false);
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const emptyReason = {
        split:"队伍已分开，等待公开位置",
        unknown:"等待主持人确认地点",
        unavailable:"当前版本没有可用的玩家地图",
        unbound:"房间还没有绑定剧本",
        tabletop:"当前使用手动场景，请查看画布"
    };
    const observations = {visible:"在场", last_seen:"最后目击", fleeing:"离开时", lost:"已失去踪迹"};

    // A live view owns its <img>. On a new mount even a warm copy needs both
    // a fresh atlas snapshot and the asset endpoint's conditional permission check.
    const warm = new Map();
    const day = 86400000, MiB = 1024*1024;
    const fresh = at => at <= Date.now() && at > Date.now()-7*day;
    function remember(key, record) {
        warm.delete(key);
        warm.set(key,record);
        let bytes=0, count=0;
        for (const [k,v] of [...warm].reverse()) {
            bytes+=v.blob.size;
            if (++count>3 || bytes>24*MiB || !fresh(v.at)) warm.delete(k);
        }
    }
    window.addEventListener("pagehide",()=>warm.clear());
    window.addEventListener("trpg:user-changed",()=>warm.clear());

    // Only read a small directory and the requested ciphertext, never all map blobs.
    // Eviction and writes share one transaction, including across tabs.
    function disk({read,write,remove,touch}={}) {
        return new Promise((resolve,reject)=>{
            const req=indexedDB.open("veil-atlas-v1",1);
            let tx, result, late=false;
            const timeout=setTimeout(()=>{
                late=true; reject(new Error("atlas storage timeout"));
                try { tx?.abort(); } catch {}
            },1800);
            const failed=()=>{clearTimeout(timeout); reject(new Error("atlas storage unavailable"));};
            req.onerror=failed;
            req.onupgradeneeded=()=>req.result.createObjectStore("images");
            req.onsuccess=()=>{
                const db=req.result;
                if (late) { db.close(); return; }
                try { tx=db.transaction("images","readwrite"); }
                catch { db.close();failed();return; }
                db.close();
                tx.onabort=failed;
                tx.oncomplete=()=>{clearTimeout(timeout);resolve(result?.result);};
                const store=tx.objectStore("images"), list=store.get("index");
                list.onsuccess=()=>{
                    let rows=list.result || [];
                    if (write) {
                        if (!write.allowed()) return;
                        const {meta,value}=write;
                        store.put(value,meta.key);
                        rows=[meta,...rows.filter(r=>r.key!==meta.key)];
                    }
                    if (touch) rows.sort((a,b)=>Number(touch(b))-Number(touch(a)));
                    const rooms=new Set(), keep=[];
                    let bytes=0;
                    for (const row of rows) {
                        const group=JSON.stringify([row.uid,row.room]);
                        if (!fresh(row.at) || remove?.(row) || keep.length>=32 ||
                            (!rooms.has(group) && rooms.size>=3) || bytes+row.size>48*MiB) {
                            store.delete(row.key);
                            continue;
                        }
                        rooms.add(group); bytes+=row.size; keep.push(row);
                        if (row.key===read) result=store.get(read);
                    }
                    store.put(keep,"index");
                };
            };
        });
    }
    async function cipher(secret) {
        const bytes=Uint8Array.from(atob(secret),c=>c.charCodeAt(0));
        return crypto.subtle.importKey("raw",bytes,"AES-GCM",false,["encrypt","decrypt"]);
    }
    const algorithm = (iv,etag) => ({name:"AES-GCM",iv,additionalData:new TextEncoder().encode(etag)});
    async function seal(record,secret) {
        const iv=crypto.getRandomValues(new Uint8Array(12)), {etag,blob}=record;
        const body=await crypto.subtle.encrypt(algorithm(iv,etag),await cipher(secret),await blob.arrayBuffer());
        return {iv,etag,body,type:blob.type,at:record.at};
    }
    async function unseal({iv,etag,body,type,at},secret) {
        const plain=await crypto.subtle.decrypt(algorithm(iv,etag),await cipher(secret),body);
        return {etag,blob:new Blob([plain],{type}),at,saved:true};
    }

    function mountAtlas(host,ctx) {
        const id = String(ctx.room.id), uid = String(ctx.user.id);
        const api = "/api/plugins/veil-atlas/rooms/" + encodeURIComponent(id);
        const root = node("section","root");
        root.setAttribute("aria-label","调查地图");
        host.append(root);
        const life = new AbortController();
        let socket;
        const off = [], pins = new Map(), failures = new Set();
        let data, places, selected, mode, sheet, open = false, editing = "", draft = null;
        let zoom = 1, dx = 0, dy = 0, photo, paper, frame, seq = 0, timer, pending, busy = false;
        let previous = "", atlasTag = "", lastLarge = false, lastTall = false, collapsed = false;
        const large = () => root.clientWidth >= 752;
        const tall = () => !large() && root.clientHeight >= 480 && root.clientHeight > 1.24*root.clientWidth;
        const valid = () => !life.signal.aborted && root.isConnected &&
            String(window.currentUser?.user_id) === uid && String(window.currentRoom?.id) === id &&
            !window.currentRoom?.archived;
        const listen = (el, ev, fn) => el?.addEventListener(ev, fn, {signal:life.signal});
        const title = key => places?.get(key)?.title || "地点待确认";
        const nice = key => {
            const parent = places.get(key)?.parent;
            const base = (parent ? title(parent) + " › " : "") + title(key);
            const me = data.members.find(p=>p.id===uid && p.location===key);
            return base + (me?.detail ? " › " + me.detail : "");
        };
        const currentText = () => data.opening ? "开场" : data.personal ? "你在这里" : "当前场景";
        const label = key => key === data.location ? currentText() : "已知地点";
        const resetCamera = () => { zoom=1; dx=0; dy=0; };
        const selectedImage = key => data.sheets.find(s=>s.sites.includes(key)) ||
            data.sheets.find(s=>s.points[key]) || data.sheets.find(s=>s.sites.includes(places.get(key)?.parent));
        function resetInteraction() {
            draft=null; editing=""; open=false;
        }
        function clear() {
            ++seq;
            clearTimeout(timer);
            pending?.abort();
            releasePicture();
            dragged=data=places=sheet=photo=paper=frame=null;
            previous=atlasTag=""; collapsed=false;
            selected=mode="";
            pins.clear(); failures.clear();
            resetInteraction(); resetCamera(); root.replaceChildren();
        }
        const alert = message => ctx.notify?.(message,"info");
        const pref="veil:atlas:device:"+uid;
        const keyOf=s=>JSON.stringify([uid,id,s.id]);
        const ours=r=>r.uid===uid && r.room===id;
        let pictureState, warned=false;
        function optedIn() {
            try { return localStorage.getItem(pref)==="yes" && !!window.crypto?.subtle && !!window.indexedDB; }
            catch { return false; }
        }
        function storageUnavailable() {
            if (valid() && !warned) alert("本机存储不可用，本次仅在页面内复用底图。");
            warned=true;
        }
        async function toggleStorage() {
            const enable=!optedIn();
            if (!window.confirm(enable?
                "仅在个人设备开启。此浏览器将加密保存最近 3 个房间的玩家底图，最长 7 天。每次重开须联网核验权限。人物、线索和标记不会保存。":
                "关闭本机底图缓存，并清除此账号在本浏览器保存的全部底图？")) return;
            try {
                if (enable) {
                    if (!window.crypto?.subtle || !window.indexedDB) throw new Error("storage unavailable");
                    await disk();
                    if (!valid()) return;
                    localStorage.setItem(pref,"yes");
                    warned=false;
                } else {
                    localStorage.removeItem(pref);
                    for (const [k,r] of warm) if (r.uid===uid) warm.delete(k);
                    if (pictureState?.record) pictureState.record.saved=false;
                    await disk({remove:r=>r.uid===uid});
                }
            } catch {
                if (enable) storageUnavailable();
                else alert("无法确认清理完成，请在浏览器中清除此站点的数据。");
            }
            if (valid()) { previous=""; refresh(); }
        }
        function storageButton() {
            return button("link",optedIn()?"关闭并清除底图缓存":"在本机缓存底图",toggleStorage);
        }
        function forget(match,touch) {
            for (const [k,r] of warm) if (match(r)) warm.delete(k);
            if (optedIn()) disk({remove:match,touch}).catch(storageUnavailable);
        }
        function releasePicture() {
            if (!pictureState) return;
            const {controller,img,url}=pictureState;
            pictureState=null;
            controller.abort();
            img.onload=img.onerror=null;
            if (url) URL.revokeObjectURL(url);
        }
        async function persist(state) {
            const {record,key}=state;
            const secret=sheet?.cacheKey;
            const allowed=()=>valid() && optedIn() && state===pictureState && sheet?.cacheKey===secret && key===keyOf(sheet);
            if (!secret || !record?.etag || state.storing || record.saved || !allowed()) return;
            state.storing=true;
            try {
                const value=await seal(record,secret);
                if (!allowed()) return;
                await disk({write:{meta:{uid,room:id,key,at:record.at,size:value.body.byteLength},value,allowed}});
                record.saved=true;
            } catch { storageUnavailable(); }
            finally { state.storing=false; }
        }
        async function loadPhoto(state,item) {
            const {key,img,controller:{signal}}=state;
            const active=()=>valid() && !signal.aborted && state===pictureState;
            let cached=warm.get(key);
            if (!cached && item.cacheKey && optedIn()) {
                try { cached=await disk({read:key}); }
                catch { storageUnavailable(); }
            }
            if (!active()) return;
            const get=etag=>fetch(item.url,{signal,cache:"no-store",credentials:"same-origin",
                mode:"same-origin",redirect:"error",headers:{"X-Atlas-User":uid,...(etag?{"If-None-Match":etag}:{})}});
            if (!fresh(cached?.at) || !/^"[^"\r\n]+"$/.test(cached?.etag)) cached=null;
            let res=await get(cached?.etag);
            if (!active()) return;
            let record;
            if (cached && res.status===304) {
                try {
                    if (cached.blob instanceof Blob) record=cached;
                    else if (optedIn()) record=await unseal(cached,item.cacheKey);
                } catch { /* Local copy damaged or the server key changed. Fetch once without a validator. */ }
                if (!active()) return;
                if (!record) res=await get();
            }
            if (!record) {
                if (res.status!==200) throw new Error("map unavailable");
                const blob=await res.blob();
                if (!blob.size || blob.size>24*MiB || !/^image\/(png|jpeg|webp)$/i.test(blob.type))
                    throw new Error("invalid image");
                record={blob,etag:res.headers.get("ETag"),at:Date.now()};
            }
            if (!active()) return;
            Object.assign(record,{uid,room:id,key});
            state.record=record;
            state.url=URL.createObjectURL(record.blob);
            img.src=state.url;
        }

        function showMessage(titleText, retry=false) {
            const item=node("div","empty");
            item.append(icon("compass"),node("span","",titleText));
            if (retry) item.append(button("link","重新载入",refresh));
            if (optedIn()) item.append(storageButton());
            root.replaceChildren(item);
            if (data && !data.places.length || retry) window.roomArrival?.ready(id,"map",!!retry);
        }
        function renderIncoming(next) {
            const newer=JSON.stringify(next);
            if (previous===newer) return;
            const authorized=new Set(next.sheets.map(keyOf));
            if (pictureState && !authorized.has(pictureState.key)) releasePicture();
            if (!data || data.sheets.some(s=>!authorized.has(keyOf(s))))
                forget(r=>ours(r) && !authorized.has(r.key),ours);
            const changed=!data || data.location!==next.location || data.opening!==next.opening ||
                data.editor!==next.editor || data.personal!==next.personal;
            const oldId=sheet?.id, oldRevision=sheet?.revision;
            previous=newer;
            data=next;
            places=new Map(data.places.map(p=>[p.id,p]));
            if (changed || !places.has(selected)) selected=data.location || data.places[0]?.id;
            const stay=!changed && data.sheets.find(s=>s.id===oldId);
            sheet=stay || selectedImage(selected) || data.sheets[0];
            for (const key of pins.keys()) if (!data.sheets.some(s=>s.id===key)) pins.delete(key);
            if (!stay) {
                mode=sheet && !failures.has(sheet.id) ? "map" : "graph";
                resetCamera(); resetInteraction();
            } else if (editing==="confirm" && (!data.editor || oldRevision!==sheet.revision)) {
                resetInteraction();
                if (!busy) alert("定位已更新，请重新选择。");
            }
            if (!data.places.length) {
                showMessage(emptyReason[data.reason] || emptyReason.unknown);
                return;
            }
            render();
        }
        async function refresh() {
            clearTimeout(timer);
            if (!valid()) { clear(); return; }
            const turn=++seq;
            pending?.abort();
            pending=new AbortController();
            try {
                const headers={"X-Atlas-User":uid};
                if (optedIn()) headers["X-Atlas-Cache"]="1";
                if (previous && data && atlasTag) headers["If-None-Match"]=atlasTag;
                const response=await fetch(api,{headers,signal:pending.signal,
                    credentials:"same-origin",cache:"no-store"});
                if (turn!==seq || !valid()) return;
                if (response.status===304 && headers["If-None-Match"]) return;
                if ([401,403,404].includes(response.status)) forget(ours);
                if (!response.ok) throw new Error("no map");
                const result=await response.json();
                if (turn!==seq || !valid()) return;
                if (!result.success || result.data?.self!==uid || result.data?.room!==id) throw new Error("stale");
                atlasTag=response.headers.get("ETag");
                renderIncoming(result.data);
            } catch (e) {
                if (turn!==seq || e.name==="AbortError") return;
                clear();
                if (valid()) showMessage("当前无法读取地图",true);
            }
        }
        function schedule(msg) {
            if (!valid()) { clear(); return; }
            if (msg?.room_id && String(msg.room_id)!==id) return;
            clearTimeout(timer);
            timer=setTimeout(refresh,180);
        }
        function go(key, panel=true) {
            if (!places.has(key)) return;
            resetInteraction(); selected=key;
            open=panel && !large();
            if (mode==="map") {
                const target=selectedImage(key);
                if (target && target!==sheet && !sheet?.points[key]) { sheet=target; resetCamera(); }
            }
            render();
        }
        function choose(modeName, value=sheet) {
            resetInteraction();
            if (value!==sheet) resetCamera();
            sheet=value; mode=modeName; render();
        }
        function fill(text) {
            if (!valid() || !data.personal || busy) return;
            const input=document.getElementById("chatInput");
            if (!input || input.disabled || input.readOnly || input.closest("#chatComposer[data-kp-voice]")) {
                alert("请使用调查员的发言栏"); return;
            }
            if (input.value.trim()) { alert("已有草稿，未覆盖原文"); input.focus(); return; }
            if (window.currentRoom?.ai_kp_enabled!==false) window.setChatSendTarget?.("kp");
            input.value=text.replace(/[\r\n]+/g," ");
            input.dispatchEvent(new Event("input",{bubbles:true}));
            host.closest("#wsMapBox.is-large")?.querySelector("#wsMiniExpand")?.click();
            open=false;
            input.focus(); render();
        }
        function links(key) {
            const neighbors=new Map();
            for (const r of data.roads) {
                if (r.start!==key && r.end!==key) continue;
                const other=r.start===key ? r.end : r.start;
                if (!places.has(other)) continue;
                const direction=r.both ? "both" : r.start===key ? "out" : "in";
                neighbors.set(other,neighbors.has(other) && neighbors.get(other)!==direction ? "both" : direction);
            }
            return neighbors;
        }
        // A topology diagram, not a geographic approximation. Group by hops
        // from the selection and never invent intermediate paths.
        function network() {
            const columns=[[selected]], used=new Set([selected]);
            for (let level=0;level<3;level++) {
                const next=[];
                for (const id of columns[level]) for (const key of links(id).keys()) {
                    if (used.has(key)) continue;
                    used.add(key); next.push(key);
                }
                if (!next.length) break;
                if (next.length>6 || used.size>15) return null;
                columns.push(next);
            }
            if (used.size<=2) return null;
            const panel=node("div","network");
            const width=columns.length*185+24, height=Math.max(390, Math.max(...columns.map(v=>v.length))*110);
            const points=new Map();
            panel.style.minWidth=width+"px"; panel.style.height=height+"px";
            const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
            svg.setAttribute("id","iva-links"); svg.setAttribute("aria-hidden","true");
            svg.setAttribute("viewBox","0 0 "+width+" "+height);
            const arrow=document.createElementNS(svg.namespaceURI,"marker");
            arrow.setAttribute("id","iva-way"); arrow.setAttribute("markerWidth","7"); arrow.setAttribute("markerHeight","8");
            arrow.setAttribute("refX","6"); arrow.setAttribute("refY","4"); arrow.setAttribute("orient","auto");
            const head=document.createElementNS(svg.namespaceURI,"path");
            head.setAttribute("d","M0 0L7 4L0 8Z"); head.setAttribute("fill","#f2cf93");
            arrow.append(head);svg.append(arrow);panel.append(svg);
            columns.forEach((col,i)=>col.forEach((id,j)=>{
                const x=91+i*185, y=(j+.5)*height/col.length;
                const active=id===selected;
                const box=button("node",title(id),()=>go(id,false));
                box.classList.toggle("is-here",id===data.location);
                box.classList.toggle("is-selected",active);
                const tag=node("small","",id===data.location ? currentText() : active ? "正在查看" : i===1?"相邻地点":"已知地点");
                tag.prepend(icon(id===data.location?"pin":"compass"));
                box.prepend(tag);
                box.style.left=x+"px"; box.style.top=y+"px";
                points.set(id,{x,y,box}); panel.append(destination(box,id));
            }));
            for (const r of data.roads) {
                const a=points.get(r.start), b=points.get(r.end);
                if (!a || !b) continue;
                const p=document.createElementNS(svg.namespaceURI,"path"), d=Math.sign(b.x-a.x);
                const line=d ? ["M",a.x+d*65,a.y,"C",a.x+d*100,a.y,b.x-d*100,b.y,b.x-d*66,b.y] :
                    ["M",a.x+65,a.y,"C",a.x+103,a.y,a.x+103,b.y,b.x+66,b.y];
                p.setAttribute("d",line.join(" "));
                p.setAttribute("stroke-width","1.65");
                const primary=selected===r.start || selected===r.end;
                p.setAttribute("stroke",primary?"#86c7b9":"#b5bda384");
                if (!r.both) p.setAttribute("marker-end","url(#iva-way)");
                if (!primary) p.setAttribute("stroke-dasharray","4 3");
                svg.append(p);
            }
            return panel;
        }
        function graph() {
            const box=node("div","graph");
            const neighbors=links(selected);
            box.append(node("div","caption",data.roads.length ? "地点关系  ·  仅示连接" : "已知地点  ·  路线待确认"));
            const diagram=large() && neighbors.size ? network() : null;
            if (diagram) {
                const scroller=node("div","scroll");
                scroller.append(diagram); box.append(scroller);
                box.append(node("small","legend","实线连接所选地点　虚线为其他通路　箭头表示单向"));
                return box;
            }
            const tree=node("div","tree");
            const focus=button("focus",title(selected),()=>go(selected),selected===data.location ? "pin" : "compass");
            focus.prepend(node("small","",label(selected)));
            tree.append(destination(focus,selected));
            const group=node("div","branches");
            for (const [key,dir] of neighbors) {
                const b=button("branch",title(key),()=>go(key,!!data.moveRevision));
                b.prepend(node("i","path",dir==="both"?"↔":dir==="out"?"→":"←"));
                b.title=dir==="both" ? "两地互通" : dir==="out" ? "单向前往"+title(key) : "只能从"+title(key)+"进入";
                group.append(destination(b,key));
            }
            if (neighbors.size) {
                tree.append(group); box.append(tree);
            } else {
                box.append(tree);
                const list=node("div","plain");
                for (const p of places.values()) if (p.id!==selected) {
                    list.append(destination(button("place",p.title,()=>go(p.id,!!data.moveRevision)),p.id));
                }
                box.append(list);
            }
            if (data.location && selected!==data.location) box.append(button("link","回到当前位置",()=>go(data.location,false),"target"));
            return box;
        }
        function fit() {
            if (!frame || !paper?.isConnected || !photo?.naturalWidth) return;
            const w=frame.clientWidth, h=frame.clientHeight;
            const ratio=Math.min(w/photo.naturalWidth,h/photo.naturalHeight) * zoom;
            const iw=photo.naturalWidth*ratio, ih=photo.naturalHeight*ratio;
            dx=clamp(dx,-Math.max(0,(iw-w)/2),Math.max(0,(iw-w)/2));
            dy=clamp(dy,-Math.max(0,(ih-h)/2),Math.max(0,(ih-h)/2));
            Object.assign(paper.style,{width:iw+"px",height:ih+"px",
                left:((w-iw)/2+dx)+"px",top:((h-ih)/2+dy)+"px"});
            paper.dataset.zoomed=zoom>1?"yes":"no";
        }
        function scale(factor,cx,cy) {
            if (!photo || !frame) return;
            const box=frame.getBoundingClientRect();
            const x=cx==null ? 0 : cx-box.x-box.width/2;
            const y=cy==null ? 0 : cy-box.y-box.height/2;
            const old=zoom;
            zoom=clamp(zoom*factor,1,6);
            dx=x-(x-dx)*zoom/old; dy=y-(y-dy)*zoom/old;
            fit();
        }
        function marker(xy, key, note) {
            const self=key===data.location;
            const pin=button(note?"note":"dot",note||title(key),() => {
                if (note) {
                    if (window.confirm("移除这处临时标记？")) {
                        pins.set(sheet.id, pins.get(sheet.id).filter(p=>p.xy!==xy)); render();
                    }
                } else go(key);
            });
            pin.classList.toggle("is-here",self);
            pin.classList.toggle("is-selected",key===selected);
            pin.classList.toggle("is-guide",!!sheet.guide);
            pin.dataset.side=xy[1]<.15?"down":xy[0]<.12?"right":xy[0]>.87?"left":"up";
            pin.style.left=(100*xy[0])+"%";
            pin.style.top=(100*xy[1])+"%";
            if (!note) {
                pin.replaceChildren(node("span","dot-in"),node("span","tag",self?"当前位置":title(key)));
                destination(pin,key);
                pin.setAttribute("aria-label",(self?"当前位置，":"")+title(key));
            }
            paper.append(pin);
        }
        async function register(remove=false) {
            if (!valid() || !data.editor || !sheet || busy) return;
            if (!remove && !draft) return;
            if (!window.confirm(remove ? "撤销这个地点在本房间的定位？" :
                "把此点核准为「"+title(selected)+"」？只有已知该地点的成员能看到，角色不会移动。")) return;
            const body={sheet:sheet.id, revision:sheet.revision, location:selected, point:draft, remove};
            await submit(body,remove?"房间定位已撤销":"已核准地点，角色位置未变");
        }
        async function submit(body,success) {
            busy=true;
            try {
                const res=await fetch(api,{method:"POST",credentials:"same-origin",signal:life.signal,
                    headers:{"Content-Type":"application/json","X-Atlas-User":uid,"X-CSRF-Token":window.currentUser?.csrf_token||""},
                    body:JSON.stringify(body)});
                if (!valid()) return;
                if (!res.ok || !(await res.json()).success) {
                    alert(res.status===409 ? "地图或队伍有变化，请重新选择。" : "未能保存，请核对主持权限和选择。");
                } else alert(success);
            } catch (e) { if (valid()) alert("网络异常，请刷新核对"); }
            finally {
                busy=false;
                if (valid()) { resetInteraction(); previous=""; await refresh(); }
            }
        }
        function pointAt(e) {
            if (!editing || !valid() || !photo?.naturalWidth) return;
            const rect=paper.getBoundingClientRect();
            const xy=[(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height];
            if (!xy.every(n=>n>=0 && n<=1)) return;
            if (editing==="note") {
                const note=window.prompt("临时标记仅自己可见，关闭地图后清除。","");
                if (!valid()) return;
                if (note?.trim()) {
                    const list=pins.get(sheet.id)||[];
                    pins.set(sheet.id,[...list.slice(-19),{xy,text:note.trim().slice(0,30)}]);
                }
                resetInteraction(); render();
            } else {
                draft=xy;
                render();
            }
        }
        function gestures() {
            const drag=new Map();
            let start=null, moved=false, span=0;
            const distance=()=>{ const [p,q]=[...drag.values()];return Math.hypot(p.x-q.x,p.y-q.y); };
            frame.onwheel=e=>{
                e.preventDefault(); e.stopPropagation();
                scale(e.deltaY<0?1.18:1/1.18,e.clientX,e.clientY);
            };
            frame.onpointerdown=e=>{
                if (e.button!==0 || e.target.closest("button")) return;
                e.stopPropagation();
                frame.setPointerCapture(e.pointerId);
                drag.set(e.pointerId,{x:e.clientX,y:e.clientY});
                if (drag.size===1) { start=[e.clientX,e.clientY,dx,dy]; moved=false; }
                else if (drag.size===2) { span=distance(); moved=true; }
            };
            frame.onpointermove=e=>{
                if (!drag.has(e.pointerId)) return;
                drag.set(e.pointerId,{x:e.clientX,y:e.clientY});
                if (drag.size===2) {
                    const d=distance();
                    if (span>0 && d>0) scale(d/span);
                    span=d;
                } else if (start && drag.size===1) {
                    const x=e.clientX-start[0], y=e.clientY-start[1];
                    if (Math.hypot(x,y)>4) moved=true;
                    if (moved) { dx=start[2]+x; dy=start[3]+y; fit(); }
                }
            };
            frame.onpointercancel=frame.onlostpointercapture=e=>{ drag.delete(e.pointerId); start=null; };
            frame.onpointerup=e=>{
                if (!drag.delete(e.pointerId)) return;
                start=null;
                if (!moved && editing) pointAt(e);
            };
        }
        function paintPhoto() {
            const img=photo;
            if (!img || !valid() || !pictureState?.loaded || img!==pictureState.img || !paper?.isConnected) return;
            if ((img.naturalWidth===sheet.width && img.naturalHeight===sheet.height) || sheet.registered.length) {
                for (const [key,xy] of Object.entries(sheet.points)) {
                    if (places.has(key) && (sheet.registered.includes(key) ||
                            (sheet.width===img.naturalWidth && sheet.height===img.naturalHeight))) marker(xy,key);
                }
            }
            for (const p of pins.get(sheet.id)||[]) marker(p.xy,"",p.text);
            if (draft) {
                const cross=node("div","cross");
                cross.append(icon("target"));
                cross.style.left=draft[0]*100+"%"; cross.style.top=draft[1]*100+"%";
                paper.append(cross);
            }
            fit();
            window.roomArrival?.ready(id,"map");
        }
        function picture() {
            frame=node("div","frame");
            paper=node("div","paper");
            const key=keyOf(sheet);
            if (pictureState?.key!==key) {
                releasePicture();
                const img=node("img","photo");
                const state=pictureState={key,img,controller:new AbortController()};
                img.draggable=false;
                const failed=()=>{
                    if (!valid() || pictureState!==state) return;
                    forget(r=>r.key===key);
                    releasePicture();
                    if (mode==="map") { failures.add(sheet.id); choose("graph"); }
                };
                img.onerror=failed;
                img.onload=()=>{
                    if (!valid() || pictureState!==state) return;
                    state.loaded=true;
                    if (state.record.etag) remember(key,state.record);
                    paintPhoto();
                    persist(state);
                };
                loadPhoto(state,sheet).catch(failed);
            }
            photo=pictureState.img;
            photo.alt=sheet.label+" · 玩家地图";
            paper.append(photo); frame.append(paper); gestures();
            const zoomer=node("div","zoomer");
            zoomer.append(tool("plus","放大",()=>scale(1.35)),tool("minus","缩小",()=>scale(1/1.35)),
                tool("target","适应窗口",()=>{resetCamera();fit();}));
            frame.append(zoomer);
            if (editing) {
                const instructions=node("div","edit");
                instructions.append(node("span","",editing==="note"?"点图添加临时标记":"点选「"+title(selected)+"」的位置"));
                if (draft) instructions.append(button("action","确认",()=>register()));
                instructions.append(tool("x","取消",()=>{ resetInteraction(); render(); }));
                frame.append(instructions);
                paper.classList.add("is-editing");
            }
            return frame;
        }
        function togglePin(kind) {
            open=false; draft=null; editing=editing===kind?"":kind; render();
        }
        let dragged=null;
        function destination(el,key) {
            if (!data.moveRevision || editing) return el;
            const revision=data.moveRevision;
            const accept=()=>valid() && !busy && dragged && revision===dragged.revision && revision===data?.moveRevision;
            el.ondragover=e=>{
                if (!accept()) return;
                e.preventDefault();
                e.dataTransfer.dropEffect="move";
                el.classList.add("is-destination");
            };
            el.ondragleave=()=>el.classList.remove("is-destination");
            el.ondrop=e=>{
                e.preventDefault();
                el.classList.remove("is-destination");
                if (!accept()) return;
                const p=dragged.person;
                dragged=null;
                if (p.location===key) return alert(p.name+"已在此处");
                if (window.confirm("将「"+p.name+"」移动到「"+nice(key)+"」？"))
                    move(key,[p.id],false,revision);
            };
            return el;
        }
        function move(target,users,team,revision) {
            if (!valid() || editing || busy || !revision || data?.moveRevision!==revision || !users.length) return;
            return submit({action:"move",target,users,team,revision},
                (team?"全队":users.length+" 名调查员")+"已移至「"+nice(target)+"」");
        }
        function movePanel(key) {
            const box=node("section","move"), bar=node("div","heading"), choices=node("div","roster");
            const chosen=new Set(), rows=[], revision=data.moveRevision;
            let team=false;
            const all=button("link","全队",()=>{
                team=!team;
                chosen.clear();
                if (team) for (const p of data.members) chosen.add(p.id);
                update();
            });
            const submitMove=button("action","确认移动",()=>move(key,[...chosen],team,revision),"arrow");
            const note=node("small","hint");
            function update() {
                for (const [p,b] of rows) b.setAttribute("aria-pressed",String(chosen.has(p.id)));
                all.setAttribute("aria-pressed",String(team));
                all.textContent=team?"取消全队":"全队";
                const disabled=!chosen.size || (!team || data.location===key) &&
                    rows.every(([p])=>!chosen.has(p.id)||p.location===key);
                submitMove.disabled=busy || disabled;
                const text=!chosen.size?"请选择调查员":disabled?"已在此处":
                    "确认移动"+(team?"全队":" · "+chosen.size+" 人")+"至「"+title(key)+"」";
                submitMove.textContent=text;
                submitMove.setAttribute("aria-label",text);
                submitMove.title=text;
                note.textContent=team?"全队移动会同时切换主场景。":
                    large()?"可多选，也可拖动头像到地图地点。":"可多选，单独移动保留主场景。";
            }
            bar.append(node("strong","","移动至此"),all);
            for (const p of data.members) {
                const b=button("traveller",p.name,()=>{
                    team=false;
                    if (chosen.has(p.id)) chosen.delete(p.id); else chosen.add(p.id);
                    update();
                });
                const name=node("span","who",p.name);
                name.append(node("small","",title(p.location)));
                b.replaceChildren(node("span","portrait",Array.from(p.name)[0]),name);
                b.title=p.name+" · "+title(p.location);
                b.draggable=large();
                b.ondragstart=e=>{
                    if (!valid() || busy || data.moveRevision!==revision) { e.preventDefault(); return; }
                    dragged={person:p,revision};
                    e.dataTransfer.effectAllowed="move";
                    e.dataTransfer.setData("application/x-veil-travel","1");
                };
                b.ondragend=()=>{dragged=null;root.querySelectorAll(".is-destination").forEach(x=>x.classList.remove("is-destination"));};
                rows.push([p,b]); choices.append(b);
            }
            box.append(bar,choices,submitMove,note);
            update();
            return box;
        }
        function fieldNotes() {
            const side=node("section","side");
            const top=node("div","heading");
            const back=selected!==data.location && data.location;
            top.append(node("span","kicker",label(selected)));
            if (back) top.append(button("link","回到当前",()=>go(data.location,false),"back"));
            if (!large()) top.append(tool("x","收起地点信息",()=>{open=false; collapsed=true; render();}));
            side.append(top,node("h3","title",nice(selected)));
            if (data.moveRevision && data.members.length && !editing) side.append(movePanel(selected));
            const place=places.get(selected);
            const others=links(selected);
            if (place?.action && data.personal && window.currentRoom?.ai_kp_enabled!==false) {
                side.append(button("action","拟写前往行动",()=>fill(place.action),"pencil"),
                    node("small","hint","只填入发言栏，发送后由主持人裁定。"));
            }
            if (sheet && mode==="map" && !sheet.points[selected]) {
                side.append(node("small","hint","图上位置未核准，暂不显示定位。"));
            }
            const active=selectedImage(selected);
            if (active && (active!==sheet || mode==="graph")) {
                side.append(button("link","查看"+active.label,()=>{ failures.delete(active.id); choose("map",active); },"map"));
            }
            if (mode==="map" && sheet) {
                const tools=node("div","buttons");
                tools.append(button("link","临时标记",()=>togglePin("note"),"pencil"));
                if (data.editor) {
                    tools.append(button("link","核准位置",()=>togglePin("confirm"),"target"));
                    if (sheet.registered.includes(selected)) tools.append(button("link","撤销定位",()=>register(true)));
                }
                side.append(tools);
            }
            if (data.sheets.length || optedIn()) side.append(storageButton());
            const locationTitle=node("h4","section","已知去向");
            const roads=node("div","rows");
            for (const [key,dir] of others) {
                const b=button("row",title(key),()=>go(key));
                b.append(node("small","",dir==="both"?"往返":dir==="out"?"单向":"仅来路"),icon(dir==="in"?"back":"arrow"));
                roads.append(destination(b,key));
            }
            if (others.size) side.append(locationTitle,roads);
            else if (mode==="map") side.append(node("small","hint","没有明确的通行路线。"));
            const otherPlaces=[...places.values()].filter(p=>p.id!==selected && !others.has(p.id));
            if (otherPlaces.length) {
                const chips=node("div","plain");
                for (const p of otherPlaces) chips.append(destination(button("place",p.title,()=>go(p.id)),p.id));
                side.append(node("h4","section","其他已知地点"),chips);
            }
            for (const [caption,items] of [["调查员",data.members],["人物行踪",data.npcs]]) {
                if (!items.length || (data.moveRevision && items===data.members)) continue;
                side.append(node("h4","section",caption));
                for (const p of items) {
                    if (!places.has(p.location)) continue;
                    const line=node("div","person");
                    const focus=button("link",p.name+(p.id===uid?" · 你":""),()=>go(p.location),p.state?"eye":"user");
                    const loc=title(p.location)+(p.detail?" › "+p.detail:"");
                    const meta=(p.state ? observations[p.state] + (p.age?" · "+p.age+" 回合前":"") + " · " : "")+loc;
                    line.append(focus,node("small","",meta));
                    if (p.direction && p.state==="fleeing") line.append(node("small","",p.direction));
                    side.append(line);
                }
            }
            if (data.sheets.length>1) {
                side.append(node("h4","section","已公开的地图"));
                const options=node("div","plain");
                for (const s of data.sheets) options.append(button("place",s.label,()=>choose("map",s)));
                side.append(options);
            }
            return side;
        }
        function render() {
            if (!data?.places.length || !valid()) return;
            dragged=null;
            const wide=lastLarge=large();
            const stage=node("div","stage"), tools=node("div","switch");
            const hasImage=sheet && !failures.has(sheet.id);
            lastTall=tall();
            const stacked=lastTall && !editing && !collapsed && mode==="map" && hasImage &&
                sheet.width>0 && sheet.width>=sheet.height && root.clientHeight-root.clientWidth*sheet.height/sheet.width>218;
            root.classList.toggle("is-stacked",!!stacked);
            if (hasImage) {
                const swap=mode==="graph";
                tools.append(button("chip", swap?"底图":data.roads.length?"路线":"地点",
                    ()=>choose(swap?"map":"graph"),swap?"map":data.roads.length?"graph":"list"));
            } else if (sheet) tools.append(button("chip","重试底图",()=>{
                failures.delete(sheet.id); choose("map");
            },"map"));
            if (mode==="map" && hasImage) stage.append(picture());
            else { frame=photo=paper=null; stage.append(graph()); }
            stage.append(tools);
            if (!wide && !editing && !stacked) {
                const dock=node("div","dock");
                const here=button("here",data.location?nice(data.location):"已知地点",
                    ()=>go(data.location || selected), "pin");
                dock.append(here,button("more","详情",()=>{open=true;collapsed=false;render();},"list"));
                stage.append(dock);
            }
            root.replaceChildren(stage);
            if (!photo) window.roomArrival?.ready(id,"map");
            if (wide || stacked || (open && !editing)) root.append(fieldNotes());
            if (photo && pictureState.loaded) {
                paintPhoto();
                persist(pictureState);
            }
        }
        function layout() {
            if (!data?.places.length) return;
            if (lastLarge!==large() || lastTall!==tall()) { open=false; collapsed=false; render(); }
            else fit();
        }
        function recenter() {
            if (data?.places.length) { resetCamera(); go(data.location || selected,false); }
        }
        const observer=new ResizeObserver(layout);
        observer.observe(root);
        listen(document.getElementById("wsMiniFit"),"click",recenter);
        listen(window,"trpg:room-changed",()=>{clear(); schedule();});
        listen(window,"trpg:user-changed",()=>{ if (!valid()) clear(); else schedule(); });
        listen(window,"pagehide",clear);
        listen(window,"storage",e=>{
            if (e.key===pref || e.key===null) {
                if (!optedIn()) {
                    warm.clear();
                    if (pictureState?.record) pictureState.record.saved=false;
                }
                previous=""; schedule();
            }
        });
        listen(window,"pageshow",schedule);
        listen(document,"visibilitychange",()=>{ if (!document.hidden) schedule(); });
        listen(root,"keydown",e=>{
            if (e.key==="Escape" && (open || editing || root.classList.contains("is-stacked"))) {
                e.stopPropagation(); collapsed=true; resetInteraction(); render();
            }
        });
        const notices=["new_message","room_messages_changed","atlas_updated","connect","reconnect"];
        const guarded=["room_map_changed","kp_changed","room_evicted","room_deleted"];
        function invalidate(msg) {
            if (msg?.room_id && String(msg.room_id)!==id) return;
            clear(); schedule(msg);
        }
        function bindSocket(next) {
            if (socket===next) return;
            for (const event of notices) socket?.off?.(event,schedule);
            for (const event of guarded) socket?.off?.(event,invalidate);
            socket=next;
            for (const event of notices) socket?.on?.(event,schedule);
            for (const event of guarded) socket?.on?.(event,invalidate);
        }
        bindSocket(window.TrpgSocket);
        // The chat socket may be created after the stage, or replaced at login.
        // Only a changed connection causes a request.
        const reconnect=setInterval(()=>{
            if (document.hidden || socket===window.TrpgSocket) return;
            bindSocket(window.TrpgSocket); schedule();
        },2000);
        off.push(()=>{clearInterval(reconnect);bindSocket(null);});
        off.push(ctx.events.on("resize",layout), ctx.events.on("members",schedule),
            ctx.events.on("combat",schedule));
        showMessage("正在展开地图");
        // Coalesce the host's synchronous mount events without delaying the first request.
        queueMicrotask(()=>{if (valid()) refresh();});
        return {destroy(){
            life.abort(); clear(); observer.disconnect();
            for (const fn of off) if (typeof fn==="function") fn();
            root.remove();
        }};
    }
    window.TrpgStagePlugins=window.TrpgStagePlugins||{};
    window.TrpgStagePlugins["veil-atlas"]={mountAtlas};
})();
