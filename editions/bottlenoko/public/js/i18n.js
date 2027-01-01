"use strict";
(function initializeI18n(global) {
    const FALLBACK_LOCALE = "zh_cn";
    const LOCALE_STORAGE_KEY = "trpg_locale";
    const catalogs = new Map();
    const sourceText = new WeakMap();
    const sourceAttributes = new WeakMap();
    function readStoredLocale() {
        try {
            return localStorage.getItem(LOCALE_STORAGE_KEY) || "zh_cn";
        }
        catch {
            return "zh_cn";
        }
    }
    let activeLocale = normalizeLocale(readStoredLocale());
    function normalizeLocale(locale) {
        const normalized = locale.replace("-", "_").toLowerCase();
        return normalized === "zh" || normalized === "zh_cn" ? "zh_cn" : "en_us";
    }
    async function loadCatalog(locale) {
        const cached = catalogs.get(locale);
        if (cached)
            return cached;
        const path = "/locales/" + locale + ".json";
        const asset = document.querySelector('meta[name="veil-locale-' + locale + '"]')?.content;
        const response = await fetch(asset?.startsWith(path + "?v=") ? asset : path);
        if (!response.ok)
            throw new Error(`Unable to load locale catalog: ${locale}`);
        const catalog = await response.json();
        catalogs.set(locale, catalog);
        return catalog;
    }
    function replaceValues(value, values = {}) {
        return value.replace(/\{([\w.-]+)\}/g, (_, name) => String(values[name] ?? `{${name}}`));
    }
    function lookup(key, fallback) {
        const active = catalogs.get(activeLocale);
        const base = catalogs.get(FALLBACK_LOCALE);
        return active?.translations?.[key]
            || base?.translations?.[key]
            || active?.legacy?.[fallback]
            || base?.legacy?.[fallback]
            || fallback
            || key;
    }
    function translateLegacy(value) {
        const active = catalogs.get(activeLocale);
        const direct = active?.legacy?.[value];
        if (direct)
            return direct;
        for (const item of active?.patterns || []) {
            const match = value.match(new RegExp(item.pattern));
            if (match)
                return item.replace.replace(/\{(\d+)\}/g, (_, index) => match[Number(index)] || "");
        }
        return value;
    }
    function t(key, fallback = "", values = {}) {
        return replaceValues(lookup(key, fallback), values);
    }
    /**
     * 把译文写进元素，但**保留元素子节点**。
     *
     * 按钮常见写法是 `<i class="fa fa-plus"></i> 创建剧本`，直接赋 `textContent`
     * 会把那个 `<i>` 一起冲掉，图标就再也不显示了。这里只改文本节点：
     * 有元素子节点时替换第一个文本节点（补一个空格做间隔），没有才退化成整体赋值。
     */
    function applyTranslatedText(element, text) {
        const hasElementChild = Array.from(element.childNodes).some((node) => node.nodeType === Node.ELEMENT_NODE);
        if (!hasElementChild) {
            element.textContent = text;
            return;
        }
        const textNodes = Array.from(element.childNodes).filter((node) => node.nodeType === Node.TEXT_NODE);
        const first = textNodes[0];
        if (!first) {
            element.appendChild(document.createTextNode(` ${text}`));
            return;
        }
        first.nodeValue = ` ${text}`;
        textNodes.slice(1).forEach((node) => node.remove());
    }
    function translateElement(element) {
        const htmlElement = element;
        const attributes = sourceAttributes.get(element) || {};
        if (htmlElement.dataset.i18n) {
            if (!attributes.i18n)
                attributes.i18n = htmlElement.textContent || "";
            sourceAttributes.set(element, attributes);
            applyTranslatedText(htmlElement, t(htmlElement.dataset.i18n, attributes.i18n));
        }
        const input = element;
        if (input.dataset.i18nPlaceholder) {
            if (!attributes.placeholder)
                attributes.placeholder = input.placeholder || "";
            sourceAttributes.set(element, attributes);
            input.placeholder = t(input.dataset.i18nPlaceholder, attributes.placeholder);
        }
        else if (input.placeholder) {
            if (!attributes.placeholder)
                attributes.placeholder = input.placeholder;
            sourceAttributes.set(element, attributes);
            input.placeholder = translateLegacy(attributes.placeholder);
        }
        if (htmlElement.dataset.i18nTitle) {
            if (!attributes.title)
                attributes.title = htmlElement.title || "";
            sourceAttributes.set(element, attributes);
            htmlElement.title = t(htmlElement.dataset.i18nTitle, attributes.title);
        }
        else if (htmlElement.title) {
            if (!attributes.title)
                attributes.title = htmlElement.title;
            sourceAttributes.set(element, attributes);
            htmlElement.title = translateLegacy(attributes.title);
        }
        if (htmlElement.dataset.i18nAriaLabel) {
            if (!attributes.ariaLabel)
                attributes.ariaLabel = htmlElement.getAttribute("aria-label") || "";
            sourceAttributes.set(element, attributes);
            htmlElement.setAttribute("aria-label", t(htmlElement.dataset.i18nAriaLabel, attributes.ariaLabel));
        }
        else if (htmlElement.getAttribute("aria-label")) {
            if (!attributes.ariaLabel)
                attributes.ariaLabel = htmlElement.getAttribute("aria-label") || "";
            sourceAttributes.set(element, attributes);
            htmlElement.setAttribute("aria-label", translateLegacy(attributes.ariaLabel));
        }
        const image = element;
        if (image.dataset.i18nAlt) {
            if (!attributes.alt)
                attributes.alt = image.alt || "";
            sourceAttributes.set(element, attributes);
            image.alt = t(image.dataset.i18nAlt, attributes.alt);
        }
        else if (image.alt) {
            if (!attributes.alt)
                attributes.alt = image.alt;
            sourceAttributes.set(element, attributes);
            image.alt = translateLegacy(attributes.alt);
        }
    }
    function applyLegacyText(root) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const textNodes = [];
        let current;
        while ((current = walker.nextNode()))
            textNodes.push(current);
        textNodes.forEach((node) => {
            const parent = node.parentElement;
            if (!parent || ["SCRIPT", "STYLE", "TEXTAREA", "INPUT"].includes(parent.tagName))
                return;
            if (parent.closest("[data-user-content], [data-i18n-dynamic]"))
                return;
            const source = sourceText.get(node) || node.nodeValue || "";
            sourceText.set(node, source);
            const trimmed = source.trim();
            if (!trimmed)
                return;
            const translated = translateLegacy(trimmed);
            if (translated !== trimmed) {
                const current = node.nodeValue || "";
                const start = current.indexOf(current.trim());
                node.nodeValue = `${current.slice(0, Math.max(0, start))}${translated}${current.slice(Math.max(0, start) + current.trim().length)}`;
            }
            else if (node.nodeValue !== source) {
                const current = node.nodeValue || "";
                const start = current.indexOf(current.trim());
                node.nodeValue = `${current.slice(0, Math.max(0, start))}${source}${current.slice(Math.max(0, start) + current.trim().length)}`;
            }
        });
    }
    function apply(root = document) {
        if (root instanceof Element)
            translateElement(root);
        root.querySelectorAll("[data-i18n], [data-i18n-placeholder], [data-i18n-title], [data-i18n-aria-label], [data-i18n-alt], input, textarea, select, option, button, img").forEach(translateElement);
        applyLegacyText(root);
    }
    async function setLocale(locale) {
        const nextLocale = normalizeLocale(locale);
        await loadCatalog(nextLocale);
        activeLocale = nextLocale;
        try {
            localStorage.setItem(LOCALE_STORAGE_KEY, nextLocale);
        }
        catch {
            // Locale switching still works when storage is unavailable.
        }
        document.documentElement.lang = nextLocale === "en_us" ? "en-US" : "zh-CN";
        const select = document.getElementById("languageSelect");
        if (select)
            select.value = nextLocale === "en_us" ? "en-US" : "zh-CN";
        apply();
        global.dispatchEvent(new CustomEvent("trpg:locale-changed", { detail: nextLocale }));
    }
    function bindLanguageSelector() {
        const select = document.getElementById("languageSelect");
        if (!select || select.dataset.i18nBound === "true")
            return;
        select.dataset.i18nBound = "true";
        select.value = activeLocale === "en_us" ? "en-US" : "zh-CN";
        select.addEventListener("change", () => void setLocale(select.value));
    }
    const ready = (async () => {
        try {
            await Promise.all([...new Set([FALLBACK_LOCALE, activeLocale])].map(loadCatalog));
        }
        catch (error) {
            console.error("Failed to load localization catalogs", error);
        }
        document.documentElement.lang = activeLocale === "en_us" ? "en-US" : "zh-CN";
        bindLanguageSelector();
        apply();
        const observer = new MutationObserver((records) => {
            // The same inserted tree may appear in multiple mutation records.
            const roots = new Set();
            for (const record of records) {
                for (const node of record.addedNodes) {
                    if (node.nodeType === Node.ELEMENT_NODE && node.isConnected)
                        roots.add(node);
                }
            }
            for (const node of roots) {
                let parent = node.parentElement;
                while (parent && !roots.has(parent))
                    parent = parent.parentElement;
                if (!parent && node.isConnected)
                    apply(node);
            }
        });
        if (document.body)
            observer.observe(document.body, { childList: true, subtree: true });
    })();
    global.TrpgI18n = { t, apply, setLocale, getLocale: () => activeLocale, ready };
})(window);
