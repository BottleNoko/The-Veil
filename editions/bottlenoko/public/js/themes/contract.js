"use strict";
/**
 * 主题能力契约（ThemeDefinition）
 *
 * 所有主题（浅色、深色、赛博档案、深渊帷幕、秘典）都通过这一份接口注册，
 * 设置面板由 schema 生成控件，主题模块只负责把值落到自己的 CSS 变量或运行时上。
 *
 * 层叠上下文约定（重要）：
 * 1. 所有浮层（头像上拉窗、世界意志弹窗、配图灯箱、通知等）统一挂到 document.body；
 * 2. 主题不得在浮层的祖先元素上建立会困住浮层的层叠上下文，
 *    包括 transform / filter / backdrop-filter / perspective / contain: paint /
 *    isolation: isolate / will-change / z-index。
 *
 * 数据优先级：字段默认值 < 站点默认（管理员） < 个人覆盖。
 * 管理员可以在站点默认里用 __locked 锁定字段，此时个人值被忽略。
 */
var ThemeRegistry;
(function (ThemeRegistry) {
    ThemeRegistry.OVERLAY_POLICY = {
        host: "body",
        forbiddenAncestorStyles: [
            "transform",
            "filter",
            "backdrop-filter",
            "perspective",
            "contain: paint",
            "isolation: isolate",
            "will-change",
            "z-index",
        ],
        note: "所有浮层挂载到 document.body；主题不得在浮层祖先上建立层叠上下文，否则 fixed 浮层会被困住（如早期 .col-10 的 z-index 问题）。",
    };
    const STORE_KEY = "trpg_theme_settings_v1";
    const BACKUP_KEY = "trpg_theme_settings_legacy_backup";
    const LEGACY_ABYSS_KEY = "trpg_abyss_fx_settings";
    const LEGACY_CYBER_KEY = "trpg_cyber_fx_settings";
    const TOKEN_VARS = [
        ["bg", "--theme-bg-page"],
        ["bgPage", "--theme-bg-page"],
        ["panel", "--theme-bg-panel"],
        ["bgPanel", "--theme-bg-panel"],
        ["text", "--theme-text-primary"],
        ["textPrimary", "--theme-text-primary"],
        ["accent", "--theme-accent-primary"],
        ["accentPrimary", "--theme-accent-primary"],
        ["border", "--theme-border-subtle"],
        ["borderSubtle", "--theme-border-subtle"],
    ];
    function clampNumber(value, min, max, fallback) {
        const parsed = typeof value === "number" ? value : Number(value);
        if (!Number.isFinite(parsed)) {
            return fallback;
        }
        return Math.min(max, Math.max(min, parsed));
    }
    function normalizeHex(value) {
        if (typeof value !== "string") {
            return null;
        }
        const raw = value.trim().toLowerCase();
        if (/^#[0-9a-f]{6}$/.test(raw)) {
            return raw;
        }
        if (/^#[0-9a-f]{3}$/.test(raw)) {
            return `#${raw[1]}${raw[1]}${raw[2]}${raw[2]}${raw[3]}${raw[3]}`;
        }
        return null;
    }
    function hexToRgb(hex) {
        return [
            parseInt(hex.slice(1, 3), 16),
            parseInt(hex.slice(3, 5), 16),
            parseInt(hex.slice(5, 7), 16),
        ];
    }
    function shadeHex(hex, amount) {
        const [r, g, b] = hexToRgb(hex);
        const mix = (channel) => {
            const target = amount < 0 ? 0 : 255;
            return Math.round(channel + (target - channel) * Math.abs(amount));
        };
        return `#${mix(r).toString(16).padStart(2, "0")}${mix(g).toString(16).padStart(2, "0")}${mix(b).toString(16).padStart(2, "0")}`;
    }
    function setBodyVar(name, value) {
        if (document.body !== null) {
            document.body.style.setProperty(name, value);
        }
    }
    function clearBodyVars(names) {
        if (document.body === null) {
            return;
        }
        for (const name of names) {
            document.body.style.removeProperty(name);
        }
    }
    function applyTokenValues(values) {
        for (const [key, variable] of TOKEN_VARS) {
            const value = normalizeHex(values[key]);
            if (value !== null) {
                setBodyVar(variable, value);
            }
        }
        const accent = normalizeHex(values.accentPrimary);
        if (accent !== null) {
            setBodyVar("--theme-accent-primary-hover", shadeHex(accent, -0.14));
        }
        const border = normalizeHex(values.borderSubtle);
        if (border !== null) {
            setBodyVar("--theme-border-strong", shadeHex(border, -0.16));
        }
        const panel = normalizeHex(values.bgPanel);
        if (panel !== null) {
            setBodyVar("--theme-bg-panel-muted", shadeHex(panel, -0.05));
        }
        const textSecondary = normalizeHex(values.textSecondary);
        if (textSecondary !== null) {
            setBodyVar("--theme-text-secondary", textSecondary);
            setBodyVar("--theme-text-muted", shadeHex(textSecondary, 0.18));
        }
    }
    function clearTokenValues() {
        clearBodyVars([
            "--theme-bg-page",
            "--theme-bg-panel",
            "--theme-bg-panel-muted",
            "--theme-text-primary",
            "--theme-text-secondary",
            "--theme-text-muted",
            "--theme-accent-primary",
            "--theme-accent-primary-hover",
            "--theme-border-subtle",
            "--theme-border-strong",
        ]);
    }
    const CYBER_VARS = [
        "--cyber-ink",
        "--cyber-phosphor",
        "--theme-bg-page",
        "--theme-text-primary",
        "--theme-text-secondary",
        "--theme-accent-primary",
        "--theme-accent-primary-hover",
        "--theme-cyber-grain",
    ];
    const ABYSS_VARS = [
        "--theme-chat-alpha",
        "--theme-chat-panel-alpha",
        "--theme-sidebar-alpha",
        "--theme-rail-alpha",
        "--theme-veil-alpha",
        "--theme-veil-blur",
        "--theme-abyss-grain",
    ];
    function applyCyberColors(values) {
        clearBodyVars(CYBER_VARS);
        const primary = normalizeHex(values.primaryColor);
        const background = normalizeHex(values.backgroundColor);
        const text = normalizeHex(values.textColor);
        if (primary !== null && primary !== cyberDarkTokens.accent.toLowerCase()) {
            setBodyVar("--cyber-phosphor", primary);
            setBodyVar("--theme-accent-primary", primary);
            setBodyVar("--theme-accent-primary-hover", shadeHex(primary, -0.14));
        }
        if (background !== null && background !== cyberDarkTokens.bg.toLowerCase()) {
            setBodyVar("--cyber-ink", background);
            setBodyVar("--theme-bg-page", background);
        }
        if (text !== null && text !== cyberDarkTokens.text.toLowerCase()) {
            setBodyVar("--theme-text-primary", text);
            setBodyVar("--theme-text-secondary", shadeHex(text, 0.2));
        }
    }
    function noop() {
        // 主题模块自行监听 theme-settings-change 事件，这里无需额外动作。
    }
    function tokenDefinition(config) {
        return {
            ...config,
            animated: false,
            reducedMotion: "none",
            overlayPolicy: ThemeRegistry.OVERLAY_POLICY,
            mount: noop,
            unmount: clearTokenValues,
            apply(values) {
                applyTokenValues(values);
            },
        };
    }
    const lightTokens = {
        bg: "#eef2f6",
        panel: "#ffffff",
        text: "#1f2933",
        accent: "#2f6fed",
        border: "#c9d4df",
    };
    const darkTokens = {
        bg: "#131313",
        panel: "#211d19",
        text: "#f3e8d6",
        accent: "#efbb70",
        border: "#483e32",
    };
    const cyberDarkTokens = {
        bg: "#04090d",
        panel: "#071117",
        text: "#def5ee",
        accent: "#4ef2c2",
        border: "#1d4b41",
    };
    const cyberLightTokens = {
        bg: "#e4f7f0",
        panel: "#f2fffb",
        text: "#0c2b23",
        accent: "#0b8f74",
        border: "#9fd8c9",
    };
    const abyssTokens = {
        bg: "#06070c",
        panel: "#0e0c14",
        text: "#ece4d3",
        accent: "#c8a45e",
        border: "#3f3328",
    };
    const abyssLightTokens = {
        bg: "#e9e3ef",
        panel: "#f7f2fa",
        text: "#241a2f",
        accent: "#6d3fd1",
        border: "#c2b4d6",
    };
    const tomeTokens = {
        bg: "#ece3d1",
        panel: "#faf5e9",
        text: "#3c2b1e",
        accent: "#a6543c",
        border: "#d8c9a8",
    };
    const tomeDarkTokens = {
        bg: "#19140e",
        panel: "#231c13",
        text: "#ede0c4",
        accent: "#d4a85d",
        border: "#4d3d29",
    };
    const colorField = (key, defaultValue) => ({
        key,
        type: "color",
        labelKey: `theme.field.${key}`,
        defaultValue,
    });
    const sliderField = (key, defaultValue, min, max, step, display = "plain") => ({
        key,
        type: "slider",
        labelKey: `theme.field.${key}`,
        defaultValue,
        min,
        max,
        step,
        display,
    });
    const toggleField = (key, defaultValue) => ({
        key,
        type: "toggle",
        labelKey: `theme.field.${key}`,
        defaultValue,
    });
    const selectField = (key, defaultValue, options) => ({
        key,
        type: "select",
        labelKey: `theme.field.${key}`,
        defaultValue,
        options,
    });
    const performanceModeField = () => selectField("performanceMode", "balanced", [
        { value: "high", labelKey: "theme.perf.high" },
        { value: "balanced", labelKey: "theme.perf.balanced" },
        { value: "static", labelKey: "theme.perf.static" },
    ]);
    const paletteFields = (tokens, textSecondary) => [
        colorField("bgPage", tokens.bg),
        colorField("bgPanel", tokens.panel),
        colorField("textPrimary", tokens.text),
        colorField("textSecondary", textSecondary),
        colorField("accentPrimary", tokens.accent),
        colorField("borderSubtle", tokens.border),
    ];
    const TOME_DEFAULT_SECONDARY = "#58442f";
    function applyTomeValues(values) {
        const body = document.body;
        const night = values.tomeTone === "night";
        if (body !== null && body.classList.contains("theme-tome-night") !== night) {
            body.classList.toggle("theme-tome-night", night);
        }
        // 只在用户实际自定义了非默认色板时写内联覆盖，避免日间默认值盖住夜间烛光 token。
        const defaults = {
            bgPage: tomeTokens.bg,
            bgPanel: tomeTokens.panel,
            textPrimary: tomeTokens.text,
            textSecondary: TOME_DEFAULT_SECONDARY,
            accentPrimary: tomeTokens.accent,
            borderSubtle: tomeTokens.border,
        };
        const customColors = {};
        let hasCustomColor = false;
        for (const [key, fallback] of Object.entries(defaults)) {
            const hex = normalizeHex(values[key]);
            if (hex !== null && hex !== fallback.toLowerCase()) {
                customColors[key] = hex;
                hasCustomColor = true;
            }
        }
        clearTokenValues();
        if (hasCustomColor) {
            applyTokenValues(customColors);
        }
    }
    function clearTomeValues() {
        if (document.body !== null) {
            document.body.classList.remove("theme-tome-night");
        }
        clearTokenValues();
        clearBodyVars([
            "--theme-tome-candle-alpha",
            "--theme-tome-grain",
        ]);
    }
    const DEFINITIONS = {
        light: tokenDefinition({
            id: "light",
            bodyClass: "theme-light",
            labelKey: "profile.theme.light",
            descriptionKey: "theme.detail.light",
            preview: lightTokens,
            tokens: { light: lightTokens, dark: darkTokens },
            supportsLightAndDark: true,
            settings: paletteFields(lightTokens, "#5b6773"),
        }),
        dark: tokenDefinition({
            id: "dark",
            bodyClass: "theme-dark",
            labelKey: "profile.theme.dark",
            descriptionKey: "theme.detail.dark",
            preview: darkTokens,
            tokens: { light: lightTokens, dark: darkTokens },
            supportsLightAndDark: true,
            settings: paletteFields(darkTokens, "#c5b7a4"),
        }),
        system: {
            id: "system",
            bodyClass: "system",
            labelKey: "profile.theme.system",
            descriptionKey: "theme.detail.system",
            preview: darkTokens,
            tokens: { light: lightTokens, dark: darkTokens },
            supportsLightAndDark: true,
            animated: false,
            reducedMotion: "none",
            overlayPolicy: ThemeRegistry.OVERLAY_POLICY,
            settings: [],
            mount: noop,
            unmount: noop,
            apply: noop,
        },
        pattern_cyber_2: {
            id: "pattern_cyber_2",
            bodyClass: "theme-cyber-2",
            labelKey: "profile.theme.cyber",
            descriptionKey: "theme.detail.cyber",
            preview: cyberDarkTokens,
            tokens: { light: cyberLightTokens, dark: cyberDarkTokens },
            supportsLightAndDark: false,
            animated: true,
            reducedMotion: "freeze",
            overlayPolicy: ThemeRegistry.OVERLAY_POLICY,
            settings: [
                toggleField("simplified", false),
                performanceModeField(),
                toggleField("enabled", true),
                sliderField("intensity", 0.68, 0.2, 1, 0.01, "percent"),
                sliderField("rainDensity", 0.8, 0.3, 1, 0.01, "percent"),
                sliderField("rainSpeed", 1, 0.5, 2, 0.05),
                selectField("charset", "mixed", [
                    { value: "katakana", labelKey: "theme.charset.katakana" },
                    { value: "symbols", labelKey: "theme.charset.symbols" },
                    { value: "hex", labelKey: "theme.charset.hex" },
                    { value: "binary", labelKey: "theme.charset.binary" },
                    { value: "mixed", labelKey: "theme.charset.mixed" },
                ]),
                colorField("primaryColor", cyberDarkTokens.accent),
                colorField("backgroundColor", cyberDarkTokens.bg),
                colorField("textColor", cyberDarkTokens.text),
                toggleField("reticle", true),
            ],
            mount: noop,
            unmount() {
                clearBodyVars(CYBER_VARS);
            },
            apply(values) {
                applyCyberColors(values);
            },
        },
        pattern_coc: {
            id: "pattern_coc",
            bodyClass: "theme-coc",
            labelKey: "profile.theme.coc",
            descriptionKey: "theme.detail.abyss",
            preview: abyssTokens,
            tokens: { light: abyssLightTokens, dark: abyssTokens },
            supportsLightAndDark: false,
            animated: true,
            reducedMotion: "freeze",
            overlayPolicy: ThemeRegistry.OVERLAY_POLICY,
            settings: [
                toggleField("simplified", false),
                performanceModeField(),
                sliderField("chatAlpha", 0.6, 0.3, 1, 0.01, "percent"),
                sliderField("sidebarAlpha", 0.5, 0.3, 1, 0.01, "percent"),
                sliderField("railAlpha", 0.7, 0.3, 1, 0.01, "percent"),
                sliderField("veilAlpha", 0.55, 0.25, 0.95, 0.01, "percent"),
                sliderField("veilBlur", 10, 0, 24, 1, "px"),
                toggleField("trail", true),
                sliderField("trailStrength", 0.55, 0.15, 1, 0.01, "percent"),
                sliderField("trailDensity", 0.55, 0.2, 1.5, 0.05),
                toggleField("driftRunes", true),
                sliderField("tentacleDensity", 1, 0.4, 1.4, 0.05),
                sliderField("tentacleSize", 1, 0.7, 1.3, 0.05),
                sliderField("tentacleHeight", 1, 0.6, 1.4, 0.05),
                sliderField("tentacleHeightVariance", 0.2, 0, 0.5, 0.05),
                sliderField("swaySpeed", 1, 0.4, 1.6, 0.05),
                sliderField("sigilScale", 1, 0.7, 1.3, 0.05),
            ],
            mount: noop,
            unmount() {
                clearBodyVars(ABYSS_VARS);
            },
            apply: noop,
        },
        pattern_tome: {
            id: "pattern_tome",
            bodyClass: "theme-tome",
            labelKey: "profile.theme.tome",
            descriptionKey: "theme.detail.tome",
            preview: tomeTokens,
            tokens: { light: tomeTokens, dark: tomeDarkTokens },
            supportsLightAndDark: true,
            animated: true,
            reducedMotion: "freeze",
            overlayPolicy: ThemeRegistry.OVERLAY_POLICY,
            settings: [
                toggleField("simplified", false),
                performanceModeField(),
                selectField("tomeTone", "night", [
                    { value: "day", labelKey: "theme.tomeTone.day" },
                    { value: "night", labelKey: "theme.tomeTone.night" },
                ]),
                sliderField("candlelight", 0.65, 0, 1, 0.05, "percent"),
                sliderField("dustDensity", 0.7, 0, 1, 0.05, "percent"),
                toggleField("lanternFollow", true),
                ...paletteFields(tomeTokens, TOME_DEFAULT_SECONDARY),
            ],
            mount: noop,
            unmount: clearTomeValues,
            apply(values) {
                applyTomeValues(values);
            },
        },
    };
    const ORDER = ["light", "dark", "system", "pattern_cyber_2", "pattern_coc", "pattern_tome"];
    function definitions() {
        return ORDER.map((id) => DEFINITIONS[id]);
    }
    ThemeRegistry.definitions = definitions;
    function getDefinition(id) {
        return DEFINITIONS[id] || null;
    }
    ThemeRegistry.getDefinition = getDefinition;
    function defaultValues(themeId) {
        const definition = DEFINITIONS[themeId];
        const values = {};
        if (!definition) {
            return values;
        }
        for (const field of definition.settings) {
            values[field.key] = field.defaultValue;
        }
        return values;
    }
    ThemeRegistry.defaultValues = defaultValues;
    function coerceValue(field, value) {
        if (field.type === "slider") {
            return clampNumber(value, field.min ?? 0, field.max ?? 1, Number(field.defaultValue));
        }
        if (field.type === "toggle") {
            return typeof value === "boolean" ? value : Boolean(field.defaultValue);
        }
        if (field.type === "color") {
            return normalizeHex(value) ?? String(field.defaultValue);
        }
        if (field.type === "select") {
            const allowed = (field.options || []).map((option) => option.value);
            return typeof value === "string" && allowed.includes(value) ? value : String(field.defaultValue);
        }
        return field.defaultValue;
    }
    ThemeRegistry.coerceValue = coerceValue;
    /** 只保留实际出现过的键：避免保存时把站点默认值整份复制成个人覆盖。 */
    function normalizeOverrides(themeId, input) {
        const definition = DEFINITIONS[themeId];
        const values = {};
        if (!definition || typeof input !== "object" || input === null) {
            return values;
        }
        const source = input;
        for (const field of definition.settings) {
            if (Object.prototype.hasOwnProperty.call(source, field.key)) {
                values[field.key] = coerceValue(field, source[field.key]);
            }
        }
        return values;
    }
    let siteEnabled = ORDER.slice();
    let siteOverrides = {};
    let personalTheme = "";
    let personalValues = {};
    function readJson(key) {
        try {
            const raw = window.localStorage.getItem(key);
            return raw === null ? null : JSON.parse(raw);
        }
        catch {
            return null;
        }
    }
    function writeJson(key, value) {
        try {
            window.localStorage.setItem(key, JSON.stringify(value));
        }
        catch {
            // 隐私模式写入失败：本次会话仍然生效，只是下次打开不再记忆。
        }
    }
    function initPersonalStore() {
        const raw = readJson(STORE_KEY);
        if (raw !== null && typeof raw === "object") {
            const data = raw;
            personalTheme = typeof data.theme === "string" ? data.theme : "";
            if (typeof data.values === "object" && data.values !== null) {
                const source = data.values;
                for (const id of ORDER) {
                    personalValues[id] = normalizeOverrides(id, source[id]);
                }
            }
            return;
        }
        migrateLegacySettings();
    }
    function migrateLegacySettings() {
        const legacyAbyss = readJson(LEGACY_ABYSS_KEY);
        const legacyCyber = readJson(LEGACY_CYBER_KEY);
        if (legacyAbyss === null && legacyCyber === null) {
            return;
        }
        const migrated = {};
        if (legacyAbyss !== null && typeof legacyAbyss === "object") {
            migrated.pattern_coc = normalizeOverrides("pattern_coc", legacyAbyss);
        }
        if (legacyCyber !== null && typeof legacyCyber === "object") {
            migrated.pattern_cyber_2 = normalizeOverrides("pattern_cyber_2", legacyCyber);
        }
        writeJson(STORE_KEY, { version: 2, theme: "", values: migrated });
        writeJson(BACKUP_KEY, {
            migratedAt: new Date().toISOString(),
            abyss: legacyAbyss,
            cyber: legacyCyber,
        });
        try {
            window.localStorage.removeItem(LEGACY_ABYSS_KEY);
            window.localStorage.removeItem(LEGACY_CYBER_KEY);
        }
        catch {
            // 删除失败也不影响新配置读取，旧键只作为备份存在。
        }
        personalTheme = "";
        personalValues = migrated;
    }
    initPersonalStore();
    function parseEnabled(raw) {
        const list = [];
        const push = (value) => {
            const id = value.trim();
            if (id !== "" && DEFINITIONS[id] && !list.includes(id)) {
                list.push(id);
            }
        };
        if (Array.isArray(raw)) {
            raw.forEach((item) => {
                if (typeof item === "string") {
                    push(item);
                }
            });
        }
        else if (typeof raw === "string") {
            raw.split(",").forEach(push);
        }
        return list.length > 0 ? list : ORDER.slice();
    }
    function parseSiteOverrides(raw) {
        let source = raw;
        if (typeof raw === "string") {
            if (raw.trim() === "") {
                return {};
            }
            try {
                source = JSON.parse(raw);
            }
            catch {
                return {};
            }
        }
        const result = {};
        if (typeof source !== "object" || source === null) {
            return result;
        }
        const table = source;
        for (const id of ORDER) {
            const entry = table[id];
            if (typeof entry !== "object" || entry === null) {
                continue;
            }
            const record = entry;
            const locked = Array.isArray(record.__locked)
                ? record.__locked.filter((key) => typeof key === "string")
                : [];
            result[id] = {
                values: normalizeOverrides(id, record),
                locked,
            };
        }
        return result;
    }
    function setSiteConfig(enabledRaw, overridesRaw) {
        siteEnabled = parseEnabled(enabledRaw);
        siteOverrides = parseSiteOverrides(overridesRaw);
    }
    ThemeRegistry.setSiteConfig = setSiteConfig;
    function getEnabledThemes() {
        return siteEnabled.slice();
    }
    ThemeRegistry.getEnabledThemes = getEnabledThemes;
    function isThemeEnabled(themeId) {
        return siteEnabled.includes(themeId);
    }
    ThemeRegistry.isThemeEnabled = isThemeEnabled;
    function getSiteLockedKeys(themeId) {
        return siteOverrides[themeId]?.locked.slice() || [];
    }
    ThemeRegistry.getSiteLockedKeys = getSiteLockedKeys;
    function getSiteValue(themeId, key) {
        const override = siteOverrides[themeId];
        if (!override || !Object.prototype.hasOwnProperty.call(override.values, key)) {
            return null;
        }
        return override.values[key] ?? null;
    }
    ThemeRegistry.getSiteValue = getSiteValue;
    function getValues(themeId) {
        const definition = DEFINITIONS[themeId];
        const values = defaultValues(themeId);
        if (!definition) {
            return values;
        }
        const site = siteOverrides[themeId];
        const personal = personalValues[themeId];
        const locked = site?.locked || [];
        for (const field of definition.settings) {
            let next = null;
            if (site && Object.prototype.hasOwnProperty.call(site.values, field.key)) {
                next = site.values[field.key] ?? null;
            }
            if (personal !== undefined
                && Object.prototype.hasOwnProperty.call(personal, field.key)
                && !locked.includes(field.key)) {
                next = personal[field.key] ?? null;
            }
            if (next !== null && next !== undefined) {
                values[field.key] = coerceValue(field, next);
            }
        }
        // 未保存的即时预览优先，保证拖动滑杆时动画模块读到的是预览值。
        if (previewState !== null && previewState.themeId === themeId) {
            for (const field of definition.settings) {
                const previewValue = previewState.values[field.key];
                if (previewValue !== undefined) {
                    values[field.key] = coerceValue(field, previewValue);
                }
            }
        }
        return values;
    }
    ThemeRegistry.getValues = getValues;
    function getPersonalTheme() {
        return personalTheme;
    }
    ThemeRegistry.getPersonalTheme = getPersonalTheme;
    function getPersonalValues(themeId) {
        return getValues(themeId);
    }
    ThemeRegistry.getPersonalValues = getPersonalValues;
    /** 只返回用户显式覆盖过的键，保存时不会把站点默认值整份复制成个人值。 */
    function getPersonalOverrideValues(themeId) {
        return { ...(personalValues[themeId] || {}) };
    }
    ThemeRegistry.getPersonalOverrideValues = getPersonalOverrideValues;
    function savePersonal(themeId, values) {
        const sanitized = {};
        for (const id of ORDER) {
            sanitized[id] = normalizeOverrides(id, values[id]);
        }
        personalTheme = themeId;
        personalValues = sanitized;
        writeJson(STORE_KEY, {
            version: 2,
            theme: themeId,
            values: sanitized,
            updatedAt: new Date().toISOString(),
        });
    }
    ThemeRegistry.savePersonal = savePersonal;
    let activeThemeId = "";
    let activeResolvedId = "";
    /** 未保存的即时预览值：只在内存里生效，保存或取消时清空。 */
    let previewState = null;
    function resolveSystemTheme() {
        try {
            return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
        }
        catch {
            return "light";
        }
    }
    ThemeRegistry.resolveSystemTheme = resolveSystemTheme;
    // 打包版只载入当前主题的动效。引擎注册时会重新核对页面主题，切换期间不会误挂载。
    const requestedEffects = new Set();
    function requestEffects(id) {
        if (requestedEffects.has(id))
            return;
        const src = document.querySelector(`meta[name="veil-fx-${id}"]`)?.content;
        if (!src)
            return;
        requestedEffects.add(id);
        const script = document.createElement("script");
        script.src = src;
        script.async = true;
        script.onerror = () => { requestedEffects.delete(id); script.remove(); };
        document.head.appendChild(script);
    }
    function activate(themeId, overrideValues, preview = false) {
        const resolved = themeId === "system" ? resolveSystemTheme() : themeId;
        const definition = DEFINITIONS[resolved];
        if (!definition) {
            return;
        }
        if (activeResolvedId !== "" && activeResolvedId !== resolved) {
            DEFINITIONS[activeResolvedId]?.unmount();
        }
        activeThemeId = themeId;
        activeResolvedId = resolved;
        requestEffects(resolved);
        definition.mount();
        if (!preview) {
            previewState = null;
        }
        const values = overrideValues ?? getValues(resolved);
        if (preview) {
            previewState = { themeId: resolved, values };
        }
        definition.apply(values);
        window.dispatchEvent(new CustomEvent("theme-settings-change", {
            detail: { themeId: resolved, requestedThemeId: themeId, preview },
        }));
    }
    ThemeRegistry.activate = activate;
    function applyPreview(themeId, values) {
        const resolved = themeId === "system" ? resolveSystemTheme() : themeId;
        previewState = { themeId: resolved, values };
        DEFINITIONS[resolved]?.apply(values);
        window.dispatchEvent(new CustomEvent("theme-settings-change", {
            detail: { themeId: resolved, requestedThemeId: themeId, preview: true },
        }));
    }
    ThemeRegistry.applyPreview = applyPreview;
    function active() {
        return activeThemeId;
    }
    ThemeRegistry.active = active;
})(ThemeRegistry || (ThemeRegistry = {}));
