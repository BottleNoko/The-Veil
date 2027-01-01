"use strict";
var AuthModule;
(function (AuthModule) {
    AuthModule.currentEditingScenarioId = null;
    function setCurrentEditingScenarioId(id) {
        AuthModule.currentEditingScenarioId = id;
    }
    AuthModule.setCurrentEditingScenarioId = setCurrentEditingScenarioId;
    function setCurrentUser(user) {
        window.currentUser = user;
        const limited = user?.role === "USER" && user.access;
        for (const id of ["createScenario", "importScenarioEntry", "scenarioBatchToggle"]) {
            document.getElementById(id)?.toggleAttribute("hidden", !!limited);
        }
        if (user?.access) {
            for (const id of ["joinRoom", "roomCodeInput"]) {
                document.getElementById(id)?.removeAttribute("hidden");
            }
        }
        const name = document.getElementById("userName");
        const avatar = document.querySelector(".user-avatar img");
        const cardName = document.getElementById("userCardName");
        const cardRole = document.getElementById("userCardRole");
        const cardImpersonation = document.getElementById("userCardImpersonation");
        const cardImpersonationText = document.getElementById("userCardImpersonationText");
        const cardAvatar = document.getElementById("userCardAvatar");
        const homeAvatar = document.getElementById("personalHomeAvatar");
        const homeName = document.getElementById("personalHomeName");
        const homeMeta = document.getElementById("personalHomeMeta");
        const homeRole = document.getElementById("personalHomeRole");
        const homePresence = document.getElementById("personalHomePresence");
        const homePresenceDot = document.getElementById("personalHomePresenceDot");
        const presenceButtonLabel = document.querySelector("#presence-menu-button .presence-current-label");
        if (user) {
            if (name)
                name.textContent = user.nickname || user.username;
            if (avatar)
                avatar.src = TrpgAvatar.resolveAvatarSrc(user.username, user.avatar);
            if (cardName)
                cardName.textContent = user.nickname || user.username;
            if (cardRole)
                cardRole.textContent = user.role === "USER" && user.access ? "玩家" : user.role;
            if (cardImpersonation)
                cardImpersonation.hidden = !user.impersonation_mode;
            if (cardImpersonationText) {
                cardImpersonationText.textContent = user.impersonation_mode
                    ? `${authText("auth.status.impersonating", "模拟登录中")}${user.impersonated_by_username ? ` · ${authText("auth.status.original_account", "原账号 {name}", { name: user.impersonated_by_username })}` : ""}`
                    : "";
            }
            if (cardAvatar)
                cardAvatar.src = TrpgAvatar.resolveAvatarSrc(user.username, user.avatar);
            if (homeAvatar)
                homeAvatar.src = TrpgAvatar.resolveAvatarSrc(user.username, user.avatar);
            if (homeName)
                homeName.textContent = user.nickname || user.username;
            if (homeRole)
                homeRole.textContent = user.role || "USER";
            if (homeMeta) {
                const baseMeta = user.email || authText("auth.status.email_missing", "未设置邮箱");
                homeMeta.textContent = user.impersonation_mode
                    ? `${baseMeta} · ${authText("auth.status.impersonating", "模拟登录中")}`
                    : baseMeta;
            }
            if (presenceButtonLabel)
                presenceButtonLabel.textContent = presenceLabel(user.presence || "online");
        }
        else {
            if (name)
                name.textContent = authText("auth.status.guest", "未登录");
            if (avatar)
                avatar.src = TrpgAvatar.avatarTextDataUri("?");
            if (cardName)
                cardName.textContent = authText("auth.status.guest", "未登录");
            if (cardRole)
                cardRole.textContent = "USER";
            if (cardImpersonation)
                cardImpersonation.hidden = true;
            if (cardImpersonationText)
                cardImpersonationText.textContent = "";
            if (cardAvatar)
                cardAvatar.src = TrpgAvatar.avatarTextDataUri("?");
            if (homeAvatar)
                homeAvatar.src = TrpgAvatar.avatarTextDataUri("?");
            if (homeName)
                homeName.textContent = authText("auth.status.guest", "未登录");
            if (homeRole)
                homeRole.textContent = "USER";
            if (homeMeta)
                homeMeta.textContent = authText("auth.status.guest", "未登录");
            if (presenceButtonLabel)
                presenceButtonLabel.textContent = authText("presence.status", "在线状态");
        }
        const presence = window.currentUser?.presence || "online";
        if (homePresence)
            homePresence.textContent = window.currentUser ? presenceLabel(presence) : authText("presence.status", "在线状态");
        if (homePresenceDot)
            homePresenceDot.className = window.currentUser ? `fa ${presenceIconClass(presence)} presence-dot ${presence}` : "fa fa-circle presence-dot";
        document.querySelectorAll("#user-settings .settings-presence-option[data-presence]").forEach((button) => {
            button.classList.toggle("active", button.dataset.presence === presence);
        });
        window.refreshAdminNavigation?.();
        window.refreshScenarioManagement?.();
        // 未登录时标记 body，供剧本/角色卡页的「登录后可创建」提示条显隐（CSS 控制）。
        document.body.classList.toggle("is-guest", !user);
        if (user && document.querySelector("#settings.active #play-settings-content.active")) {
            window.TrpgAdminDiceTextures?.init();
        }
        // 放在最后派发：监听方（如设置页深链接）需要看到已完成角色同步的导航状态，
        // 否则普通用户升级为管理员时，管理员标签仍是 hidden，深链接会被误判为不可用。
        window.dispatchEvent(new CustomEvent("trpg:user-changed", { detail: user }));
    }
    AuthModule.setCurrentUser = setCurrentUser;
    function presenceLabel(presence) {
        switch (presence) {
            case "dnd":
                return authText("presence.dnd", "请勿打扰");
            case "invisible":
                return authText("presence.invisible", "隐身");
            default:
                return authText("presence.online", "在线");
        }
    }
    function presenceIconClass(presence) {
        switch (presence) {
            case "dnd":
                return "fa-minus-circle";
            case "invisible":
                return "fa-circle-o";
            default:
                return "fa-circle";
        }
    }
    function authText(key, fallback, values = {}) {
        return window.TrpgI18n?.t(key, fallback, values) || fallback;
    }
    AuthModule.authText = authText;
    function showAuthModal() {
        const modal = document.getElementById("auth-modal");
        if (modal)
            modal.style.display = "flex";
    }
    AuthModule.showAuthModal = showAuthModal;
    function closeAuthModal() {
        const modal = document.getElementById("auth-modal");
        if (modal)
            modal.style.display = "none";
    }
    AuthModule.closeAuthModal = closeAuthModal;
    function showMessage(elementId, message, isError = false) {
        const element = document.getElementById(elementId);
        if (!element)
            return;
        element.textContent = message;
        element.style.color = isError ? "red" : "green";
    }
    AuthModule.showMessage = showMessage;
})(AuthModule || (AuthModule = {}));
window.addEventListener("trpg:locale-changed", () => {
    // 配置可能比登录结果先返回。未确认身份时不要广播退出并清空设备缓存。
    if (window.currentUser !== undefined)
        AuthModule.setCurrentUser(window.currentUser);
});
