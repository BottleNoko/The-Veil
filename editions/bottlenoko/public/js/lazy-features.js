"use strict";
// Optional bundles contain code only. Never retain a room, account or API response here.
const loadVeilFeature = (() => {
    const loading = new Map();
    return (name, ready, message) => {
        if (ready()) return Promise.resolve();
        const src = document.querySelector('meta[name="veil-' + name + '"]')?.content;
        if (!src) return Promise.reject(new Error(message));
        if (!loading.has(src)) {
            const task = new Promise((resolve, reject) => {
                const script = document.createElement("script");
                const fail = () => {
                    script.remove();
                    reject(new Error(message));
                };
                script.src = src;
                script.onload = () => ready() ? resolve() : fail();
                script.onerror = fail;
                document.head.appendChild(script);
            });
            loading.set(src, task.finally(() => loading.delete(src)));
        }
        return loading.get(src);
    };
})();
