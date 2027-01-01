"use strict";
// 头像 / 剧本封面的「文字化」渲染工具。
//
// 项目已不再使用任何内置默认图片：
// - 头像：取名称首字，按名称哈希分配稳定色相，生成 SVG data URI，供现有 <img> 直接使用。
// - 剧本封面：直接用剧本名渲染，自动换行、按长度自适应字号，填充封面区域。
//
// 之所以输出为 data URI 而不是改造成 DOM 结构，是因为前端各处头像/封面都是给
// <img>.src 赋值或写进模板字符串，data URI 可以零侵入替换；后端 CSP 的 img-src
// 已包含 data:，因此无需额外放宽策略。
const TrpgAvatar = (() => {
    function escapeXml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&apos;");
    }
    // 取首个字符作为头像文字：中英文都取第一个字符，英文统一转大写。
    function initial(name) {
        const text = (name || "").trim();
        return text ? text.charAt(0).toUpperCase() : "?";
    }
    // 由名称推导稳定色相，让不同名称的文字头像/封面色调互相区分。
    function hue(name) {
        const text = name || "?";
        let hash = 0;
        for (let index = 0; index < text.length; index += 1) {
            hash = (hash * 31 + text.charCodeAt(index)) % 360;
        }
        return hash;
    }
    function toDataUri(svg) {
        return `data:image/svg+xml,${encodeURIComponent(svg)}`;
    }
    // 正方形文字头像：与容器等比，容器自身的 border-radius 负责裁成圆形。
    function avatarTextDataUri(name) {
        const label = escapeXml(initial(name));
        const background = `hsl(${hue(name)}, 27%, 30%)`;
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">`
            + `<rect width="100" height="100" fill="${background}"/>`
            + `<text x="50" y="50" text-anchor="middle" dominant-baseline="central"`
            + ` font-size="52" font-family="system-ui, 'Segoe UI', 'Microsoft YaHei', sans-serif"`
            + ` fill="#ffffff">${label}</text></svg>`;
        return toDataUri(svg);
    }
    // 有头像地址就用地址，否则回退到「名称首字」文字头像。
    function resolveAvatarSrc(name, avatar) {
        const value = (avatar || "").trim();
        return value || avatarTextDataUri(name);
    }
    const COVER_WIDTH = 300;
    const COVER_HEIGHT = 150;
    const COVER_PADDING_X = 30;
    // 剧本卡的封面容器固定高 150px，但卡片宽度会随栅格变化：容器长宽比最宽时
    // 会裁掉上下各约 20px，因此文字只占垂直方向中间 70px，保证不被裁切。
    const COVER_TEXT_HEIGHT = 70;
    const COVER_FONT_SIZES = [26, 22, 18, 16, 14, 12];
    // 全部字号都放不下时的兜底字号（与 COVER_FONT_SIZES 的最小值一致）。
    const COVER_MIN_FONT_SIZE = 12;
    // 封面最多显示 3 行，超出部分在最后一行用省略号截断，避免长标题挤满封面。
    const COVER_MAX_LINES = 3;
    // 估算单字宽度：中日韩等全角字符约等于字号，其余按 0.55 字号估算。
    function charWidth(character, fontSize) {
        const code = character.codePointAt(0) ?? 0;
        const wide = (code >= 0x1100 && code <= 0x115f)
            || (code >= 0x2e80 && code <= 0xa4cf)
            || (code >= 0xac00 && code <= 0xd7a3)
            || (code >= 0xf900 && code <= 0xfaff)
            || (code >= 0xfe30 && code <= 0xfe6f)
            || (code >= 0xff00 && code <= 0xff60)
            || (code >= 0xffe0 && code <= 0xffe6);
        return wide ? fontSize : fontSize * 0.55;
    }
    // 按估算宽度贪心换行：逐字符累加，超出可用宽度就换行（中文按字断开，
    // 英文长单词也会在需要时按字符断开，避免溢出封面）。
    function wrapCoverTitle(text, fontSize) {
        const maxWidth = COVER_WIDTH - COVER_PADDING_X * 2;
        const lines = [];
        let current = "";
        let width = 0;
        for (const character of Array.from(text)) {
            const nextWidth = charWidth(character, fontSize);
            if (current && width + nextWidth > maxWidth) {
                lines.push(current);
                current = "";
                width = 0;
            }
            current += character;
            width += nextWidth;
        }
        if (current)
            lines.push(current);
        return lines.length ? lines : [text];
    }
    // 把最后一行截断到可用宽度内并补上省略号，保证不会溢出封面。
    function truncateCoverLine(text, fontSize) {
        const maxWidth = COVER_WIDTH - COVER_PADDING_X * 2;
        const suffix = "…";
        let width = charWidth(suffix, fontSize);
        let result = "";
        for (const character of Array.from(text)) {
            const nextWidth = charWidth(character, fontSize);
            if (width + nextWidth > maxWidth)
                break;
            result += character;
            width += nextWidth;
        }
        return `${result}${suffix}`;
    }
    // 剧本名文字封面：自动换行并挑选能放进安全区的最大字号。
    // 只从打包的本地图中选封面，不把标题拼进地址。
    const illustrations = [
            "/art/canal.06ef3daff0cfb1bd.webp",
            "/art/tower.7b68cace89d91b27.webp",
            "/art/ship.c45d3f6948c44009.webp",
            "/art/manor.2a10ac00f13c8bc1.webp"
        ];
    function sceneArt(title) {
        const name = String(title || "");
        if (/雪|冬|霜|寒|庄园|宅邸|别墅|古堡|山庄|manor|snow/i.test(name)) return illustrations[3];
        if (/钟|时计|教堂|城堡|黄昏|伦敦|clock|tower/i.test(name)) return illustrations[1];
        if (/海|航|洋|孤岛|深渊|船|ocean|ship/i.test(name)) return illustrations[2];
        if (/镇|桥|江|灯|巷|港|村|庙|河|长安/.test(name)) return illustrations[0];
        return illustrations[hue(name) % illustrations.length];
    }
    function scenarioCoverTextDataUri(title) {
        const text = (title || "").trim() || "未命名剧本";
        let fontSize = COVER_MIN_FONT_SIZE;
        let lines = wrapCoverTitle(text, fontSize);
        for (const candidateSize of COVER_FONT_SIZES) {
            const candidateLines = wrapCoverTitle(text, candidateSize);
            if (candidateLines.length <= COVER_MAX_LINES
                && candidateLines.length * candidateSize * 1.3 <= COVER_TEXT_HEIGHT) {
                fontSize = candidateSize;
                lines = candidateLines;
                break;
            }
        }
        if (lines.length > COVER_MAX_LINES) {
            lines = lines.slice(0, COVER_MAX_LINES);
            lines[COVER_MAX_LINES - 1] = truncateCoverLine(lines[COVER_MAX_LINES - 1] || "", fontSize);
        }
        const lineHeight = fontSize * 1.3;
        const firstBaseline = COVER_HEIGHT / 2 - ((lines.length - 1) * lineHeight) / 2;
        const tspans = lines
            .map((line, index) => `<tspan x="${COVER_WIDTH / 2}" y="${Number((firstBaseline + index * lineHeight).toFixed(1))}">${escapeXml(line)}</tspan>`)
            .join("");
        const background = `hsl(${hue(text)}, 30%, 21%)`;
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${COVER_WIDTH} ${COVER_HEIGHT}" width="${COVER_WIDTH}" height="${COVER_HEIGHT}">`
            + `<rect width="${COVER_WIDTH}" height="${COVER_HEIGHT}" fill="${background}"/>`
            + `<path fill="none" stroke="#ebcd91" opacity=".54" d="M19 9h262l10 10v112l-10 10H19L9 131V19zM99 24h38m26 0h38m-102 102h38m26 0h38"/><path fill="#ebcd91" d="m150 15 2 7 7 2-7 2-2 7-2-7-7-2 7-2zm0 106 5 5-5 5-5-5z"/><text text-anchor="middle" dominant-baseline="central" font-size="${fontSize}"`
            + ` font-family="system-ui, 'Segoe UI', 'Microsoft YaHei', sans-serif" fill="#ffefcf">${tspans}</text></svg>`;
        return toDataUri(svg);
    }
    return {
        initial,
        hue,
        avatarTextDataUri,
        resolveAvatarSrc,
        sceneArt,
        scenarioCoverTextDataUri,
    };
})();
