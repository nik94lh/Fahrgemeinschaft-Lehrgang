(() => {
    "use strict";
    const form = document.getElementById("rights-form");
    if (!form) return;
    const {presets, requirements, bookingDependents, live} = JSON.parse(document.getElementById("rights-config").textContent);
    const fields = form.elements;
    const selection = document.getElementById("rights-selection");
    const notice = document.getElementById("rights-feedback");
    const next = document.getElementById("admin-next");
    const save = form.querySelector('button[type="submit"]');
    const actions = Array.from(selection.querySelectorAll('input[type="checkbox"]'));
    const levels = Array.from(selection.querySelectorAll("select"));
    const access = (key) => fields["access_" + key];
    const action = (key) => fields["action_" + key];
    const snapshot = () => Object.fromEntries([
        ...levels.map(field => [field.name, field.value]),
        ...actions.map(field => [field.name, field.checked]),
    ]);
    let custom = snapshot();

    function showStep() {
        const promoting = fields.role_template.value === "admin";
        selection.hidden = promoting;
        next.hidden = !promoting;
        save.textContent = promoting ? save.dataset.adminLabel : "Speichern";
    }

    function chooseTemplate(role) {
        showStep();
        notice.textContent = "";
        if (role === "admin") return;
        const values = role === "custom" ? custom : presets[role];
        for (const field of levels) field.value = values[field.name];
        for (const field of actions) field.checked = Boolean(values[field.name]);
        notice.textContent = role === "custom" ? "Individuelle Auswahl wiederhergestellt." : "Vorlage übernommen. Du kannst die Rechte noch anpassen.";
    }

    function updateDependencies(changed) {
        const updates = [];
        function setLevel(section, level) {
            const field = access(section);
            if (field.value === level) return;
            field.value = level;
            const label = field.labels[0].textContent.trim().replace(/:$/, "");
            updates.push(label + " auf „" + field.selectedOptions[0].text + "“ gesetzt");
        }

        function setAction(key, checked) {
            const field = action(key);
            if (field.checked === checked) return;
            field.checked = checked;
            const label = field.labels[0].querySelector("span").firstChild.textContent.trim();
            updates.push("„" + label + "“ " + (checked ? "aktiviert" : "deaktiviert"));
        }

        for (const [key, [parent, level]] of Object.entries(requirements)) {
            if ([level, "edit"].includes(access(parent).value)) continue;
            if (changed === action(key) && changed.checked) setLevel(parent, level);
            if (changed === access(parent)) setAction(key, false);
        }
        if (live) {
            if (changed === action("start_ride_inquiry") && changed.checked) setAction("send_ride_mail", true);
            if (changed === action("send_ride_mail") && !changed.checked) setAction("start_ride_inquiry", false);
        }
        for (const key of bookingDependents) {
            if (changed === access(key) && changed.value === "edit") setLevel("bookings", "edit");
            if (changed === access("bookings") && changed.value !== "edit" && access(key).value === "edit") {
                setLevel(key, "view");
            }
        }
        notice.textContent = updates.length ? updates.join(" · ") : "";
    }

    form.addEventListener("change", (event) => {
        if (event.target.name === "role_template") {
            chooseTemplate(event.target.value);
        } else if (selection.contains(event.target)) {
            fields.role_template.value = "custom";
            updateDependencies(event.target);
            custom = snapshot();
        }
    });
    showStep();
})();
