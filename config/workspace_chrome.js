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
