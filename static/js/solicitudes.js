"use strict";

const requestTypeSelect = document.getElementById("service-request-type");
const requestPanels = document.querySelectorAll("[data-request-panel]");

function updateRequestPanel() {
    requestPanels.forEach((panel) => {
        const isSelected = panel.dataset.requestPanel === requestTypeSelect.value;
        panel.hidden = !isSelected;
        panel.querySelectorAll("input, select, textarea, button").forEach((control) => {
            control.disabled = !isSelected;
        });
    });
}

requestTypeSelect.addEventListener("change", updateRequestPanel);
updateRequestPanel();
