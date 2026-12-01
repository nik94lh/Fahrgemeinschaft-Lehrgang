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
