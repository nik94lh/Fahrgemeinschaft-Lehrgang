(() => {
    "use strict";

    function openCode() {
        const code = window.location.hash.slice(1);
        if (!code) {
            return;
        }
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
        const form = document.getElementById("ride-portal-code");
        const legacyCode = /^[A-Za-z0-9_-]{43}$/;
        const shortCode = /^(?:[0-9A-HJKMNP-TV-Z]{4}-){3}[0-9A-HJKMNP-TV-Z]{4}$/i;
        if (form && (shortCode.test(code) || legacyCode.test(code))) {
            form.elements.namedItem("code").value = code;
            form.hidden = false;
            const instructions = document.getElementById("portal-code-instructions");
            if (instructions) {
                instructions.textContent = "Dein Code ist eingetragen.";
            }
            form.querySelector('button[type="submit"]').focus();
        }
    }

    window.addEventListener("hashchange", openCode);
    openCode();

    const live = document.getElementById("portal-live");
    if (!live) {
        return;
    }

    const message = document.getElementById("portal-live-message");
    const interval = 15_000;
    let timer;
    let activeRequest;
    let refreshImmediately = false;
    let suspended = false;
    let accessEnded = false;

    function showMessage(text, visible = false) {
        message.classList.toggle("visually-hidden", !visible);
        if (message.textContent !== text) {
            message.textContent = text;
        }
    }

    function hideContacts() {
        for (const element of live.querySelectorAll("[data-portal-contact-info]")) {
            element.hidden = true;
        }
    }

    function endAccess() {
        accessEnded = true;
        document.getElementById("portal-access-content").remove();
        document.getElementById("portal-reopen").hidden = false;
        showMessage("Dein Teilnahmezugang ist nicht mehr gültig.", true);
    }

    function applyOverview(html) {
        const template = document.createElement("template");
        template.innerHTML = html;
        const incoming = template.content.firstElementChild;
        if (template.content.childElementCount !== 1 || !incoming?.matches("[data-portal-overview]") || template.content.querySelector("script")) {
            throw new Error("Invalid participation overview");
        }
        if (!live.firstElementChild.isEqualNode(incoming)) {
            live.replaceChildren(incoming);
            const count = Number(incoming.dataset.contactCount);
            const status = count === 1 ? "Ein Kontakt ist freigegeben."
                : count > 1 ? `${count} Kontakte sind freigegeben.`
                : "Der Stand deiner Fahrgemeinschaft wurde aktualisiert.";
            showMessage(status);
        } else if (!message.classList.contains("visually-hidden")) {
            showMessage("");
        }
    }

    function canRefresh() {
        return !accessEnded && !suspended && document.visibilityState === "visible";
    }

    function schedule(immediate = false) {
        refreshImmediately ||= immediate;
        window.clearTimeout(timer);
        if (canRefresh() && !activeRequest) {
            timer = window.setTimeout(refresh, refreshImmediately ? 0 : interval);
        }
    }

    function cancel() {
        window.clearTimeout(timer);
        activeRequest?.abort();
    }

    async function refresh() {
        if (!canRefresh() || activeRequest) {
            return;
        }
        refreshImmediately = false;
        const request = new AbortController();
        activeRequest = request;
        const isCurrent = () => !request.signal.aborted && canRefresh();
        const timeout = window.setTimeout(() => request.abort("timeout"), 10_000);

        try {
            const response = await fetch(live.dataset.liveUrl, {
                headers: {"X-BMS-Live": "1", "X-BMS-Portal-View": live.dataset.portalView},
                mode: "same-origin",
                credentials: "same-origin",
                cache: "no-store",
                redirect: "error",
                signal: request.signal,
            });
            if (!isCurrent()) {
                return;
            }
            if (response.status === 401 || response.status === 403) {
                endAccess();
                return;
            }
            if (!response.ok || !response.headers.get("Content-Type")?.startsWith("text/html")) {
                throw new Error("Invalid participation response");
            }
            const html = await response.text();
            if (isCurrent()) {
                applyOverview(html);
            }
        } catch {
            if (isCurrent() || (request.signal.reason === "timeout" && canRefresh())) {
                hideContacts();
                showMessage("Kontakte werden erneut geprüft, sobald die Verbindung wieder verfügbar ist.", true);
            }
        } finally {
            window.clearTimeout(timeout);
            activeRequest = undefined;
            schedule();
        }
    }

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            schedule(true);
        } else {
            cancel();
            hideContacts();
        }
    });
    document.addEventListener("submit", (event) => {
        // A calendar attachment leaves the page open. Keep checking contact permissions.
        if (event.target.id === "ride-calendar-export") {
            return;
        }
        suspended = true;
        cancel();
        queueMicrotask(() => {
            if (event.defaultPrevented) {
                suspended = false;
                schedule(true);
            }
        });
    }, true);
    window.addEventListener("pagehide", () => {
        suspended = true;
        cancel();
        hideContacts();
    });
    window.addEventListener("pageshow", (event) => {
        if (event.persisted) {
            suspended = false;
            schedule(true);
        }
    });
    window.addEventListener("online", () => schedule(true));
    schedule();
})();
