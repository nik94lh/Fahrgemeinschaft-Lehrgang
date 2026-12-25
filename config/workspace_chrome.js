(() => {
    "use strict";

    const menuSelector = 'details[name="workspace-menu"]';
    const errors = document.getElementById("form-errors-title");
    if (errors) {
        window.addEventListener("pageshow", () => errors.focus(), { once: true });
    }

    const selectMailApprovals = document.querySelector("[data-select-mail-approval]");
    if (selectMailApprovals?.form) {
        selectMailApprovals.hidden = false;
        selectMailApprovals.addEventListener("click", () => {
            for (const field of selectMailApprovals.form.elements) {
                if (field.name === "receipt_ids") {
                    field.checked = true;
                }
            }
        });
    }

    const bookingSortSelector = "[data-ride-booking-sort]";
    const bookingSortPanel = document.querySelector(bookingSortSelector);
    if (bookingSortPanel) {
        enableBookingSort(bookingSortPanel);
    }

    function enableBookingSort(panel) {
        const collator = new Intl.Collator("de", { numeric: true, sensitivity: "base" });
        const originalRows = new WeakMap();
        let column = "";
        let descending = false;

        function applySort(section) {
            const body = section?.querySelector("tbody");
            if (!body) {
                return;
            }
            if (!originalRows.has(body)) {
                originalRows.set(body, Array.from(body.rows));
            }
            const rows = originalRows.get(body);
            const headers = Array.from(section.querySelectorAll("th[data-sort-column]"));
            const active = headers.find((header) => header.dataset.sortColumn === column);
            for (const header of headers) {
                const button = header.querySelector("button");
                const arrow = button.querySelector("span");
                button.disabled = false;
                if (header === active) {
                    header.setAttribute("aria-sort", descending ? "descending" : "ascending");
                    arrow.textContent = descending ? "↓" : "↑";
                } else {
                    header.removeAttribute("aria-sort");
                    arrow.textContent = "↕";
                }
            }
            if (!active) {
                body.append(...rows);
                return;
            }
            const index = active.cellIndex;
            const order = descending ? -1 : 1;
            body.append(...rows.slice().sort((left, right) => {
                const a = left.cells[index];
                const b = right.cells[index];
                const result = column === "period"
                    ? (Number(a.dataset.periodStart) - Number(b.dataset.periodStart))
                        || (Number(a.dataset.periodEnd) - Number(b.dataset.periodEnd))
                    : collator.compare(a.textContent.trim(), b.textContent.trim());
                return order * result;
            }));
        }

        document.addEventListener("click", (event) => {
            const button = event.target.closest?.(`${bookingSortSelector} .ride-booking-sort`);
            if (!button) {
                return;
            }
            const selected = button.closest("th").dataset.sortColumn;
            if (column !== selected) {
                column = selected;
                descending = false;
            } else if (descending) {
                column = "";
            } else {
                descending = true;
            }
            applySort(button.closest(bookingSortSelector));
        });
        document.addEventListener("bms:prepare-live-content", (event) => {
            applySort(event.detail.querySelector(bookingSortSelector));
        });
        applySort(panel);
    }

    // Only insert the expected, server-rendered fragment. Never follow a login redirect.
    async function fragment(url, header, selector, options) {
        const response = await fetch(url, {
            mode: "same-origin", credentials: "same-origin", cache: "no-store", redirect: "error",
            headers: { "X-BMS-Live": "1", [header]: "1" }, ...options,
        });
        if (!response.ok) throw new Error("Portal nicht erreichbar");
        const template = document.createElement("template");
        template.innerHTML = await response.text();
        const root = template.content.firstElementChild;
        if (template.content.childElementCount !== 1 || !root.matches(selector)) {
            throw new Error("Unerwartete Antwort");
        }
        return root;
    }

    function closeOutside(panel, close) {
        function check(event) {
            if (!panel.contains(event.target)) close();
        }
        document.addEventListener("pointerdown", check);
        document.addEventListener("focusin", check);
        window.addEventListener("pagehide", close);
    }

    function enableSearch(form) {
        const input = form.elements.q;
        const hits = form.querySelector("#portal-hits");
        const announcement = form.querySelector('[role="status"]');
        const shortcut = form.querySelector("kbd");
        if (/Mac|iPhone|iPad/.test(navigator.platform)) shortcut.textContent = "⌘ K";
        shortcut.hidden = false;
        input.setAttribute("aria-controls", hits.id);
        input.setAttribute("aria-keyshortcuts", "Control+k Meta+k");
        let timer, pending;

        function close() {
            clearTimeout(timer);
            pending?.abort();
            hits.hidden = true;
            hits.replaceChildren();
            announcement.textContent = "";
        }

        async function suggest() {
            const controller = new AbortController();
            pending = controller;
            try {
                const results = await fragment(form.action, "X-BMS-Search", "[data-search-results]", {
                    method: "POST", body: new URLSearchParams(new FormData(form)), signal: controller.signal,
                });
                if (controller.signal.aborted) return;
                hits.replaceChildren(results);
                const count = results.querySelectorAll("a").length;
                announcement.textContent = count ? count + " Treffer in der Vorschau" : results.textContent.trim();
            } catch {
                if (controller.signal.aborted) return;
                hits.textContent = "Vorschau nicht verfügbar. Mit der Eingabetaste suchen.";
                announcement.textContent = hits.textContent;
            }
            hits.hidden = false;
            hits.scrollTop = 0;
        }

        function schedule() {
            close();
            const value = input.value.trim();
            if (value.length >= 2 || /^[1-9]$/.test(value)) timer = setTimeout(suggest, 250);
        }

        input.addEventListener("input", schedule);
        input.addEventListener("focus", () => { if (hits.hidden) schedule(); });
        closeOutside(form, close);
        document.addEventListener("visibilitychange", () => { if (document.hidden) close(); });
        form.addEventListener("keydown", (event) => {
            if (event.isComposing) return;
            if (event.key === "Escape") {
                if (!hits.hidden) {
                    event.preventDefault();
                    input.focus();
                }
                close();
            } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
                const links = [input, ...hits.querySelectorAll("a")];
                if (links.length < 2) return;
                event.preventDefault();
                const next = links.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1);
                links[(next + links.length) % links.length].focus();
            }
        });
        document.addEventListener("keydown", (event) => {
            if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k") {
                event.preventDefault();
                input.focus();
                input.select();
            }
        });
    }

    function enableStatus(wrapper) {
        const link = wrapper.querySelector("a");
        const panel = wrapper.querySelector("#portal-status");
        link.setAttribute("role", "button");
        link.setAttribute("aria-controls", panel.id);
        link.setAttribute("aria-expanded", "false");
        let pending;

        function label(state, message) {
            link.dataset.state = state;
            link.querySelector("span").textContent = message;
            link.setAttribute("aria-label", "Systemstatus – " + message);
        }

        async function refresh() {
            if (document.hidden || pending) return;
            const controller = new AbortController();
            pending = controller;
            const timeout = setTimeout(() => controller.abort(), 12000);
            try {
                const status = await fragment(link.href, "X-BMS-Status", "[data-system-status]", {
                    signal: controller.signal,
                });
                const active = panel.contains(document.activeElement) ? document.activeElement : null;
                const index = Array.from(panel.querySelectorAll("a")).indexOf(active);
                panel.replaceChildren(status);
                label(status.dataset.systemStatus, status.dataset.statusLabel);
                if (active) (panel.querySelectorAll("a")[index] || link).focus({preventScroll: true});
            } catch {
                panel.textContent = "Systemstatus nicht verfügbar. Bitte später erneut versuchen.";
                label("unknown", "Status offen");
            } finally {
                clearTimeout(timeout);
                pending = undefined;
            }
        }

        function close() {
            panel.hidden = true;
            link.setAttribute("aria-expanded", "false");
        }
        closeOutside(wrapper, close);
        link.addEventListener("click", (event) => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (!panel.hidden) return close();
            if (!panel.hasChildNodes()) panel.textContent = "Systemstatus wird geladen …";
            panel.hidden = false;
            link.setAttribute("aria-expanded", "true");
            refresh();
        });
        wrapper.addEventListener("keydown", (event) => {
            if (event.key === " " && event.target === link) {
                event.preventDefault();
                link.click();
            } else if (event.key === "Escape" && !panel.hidden) {
                close();
                link.focus();
            }
        });
        function reset() {
            pending?.abort();
            close();
            panel.replaceChildren();
            label("unknown", "Status offen");
        }
        document.addEventListener("visibilitychange", () => document.hidden ? reset() : refresh());
        window.addEventListener("offline", reset);
        window.addEventListener("online", refresh);
        refresh();
        setInterval(refresh, 60000);
    }

    const searchForm = document.querySelector(".portal-search");
    if (searchForm) enableSearch(searchForm);
    const statusControl = document.querySelector(".portal-health");
    if (statusControl) enableStatus(statusControl);
    const currentTab = document.querySelector(".workspace-nav-primary [aria-current]");
    if (currentTab) {
        const rail = currentTab.parentElement;
        rail.scrollLeft = currentTab.getBoundingClientRect().left - rail.getBoundingClientRect().left
            - (rail.clientWidth - currentTab.offsetWidth) / 2;
    }

    function closeOtherMenus(event) {
        for (const menu of document.querySelectorAll(`${menuSelector}[open]`)) {
            if (!menu.contains(event.target)) {
                menu.open = false;
            }
        }
    }

    document.addEventListener("focusin", closeOtherMenus);
    document.addEventListener("pointerdown", closeOtherMenus);
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || event.defaultPrevented || !(event.target instanceof Element)) {
            return;
        }
        const menu = event.target.closest(`${menuSelector}[open]`);
        if (menu) {
            event.preventDefault();
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });
})();
