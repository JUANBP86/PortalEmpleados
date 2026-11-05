"use strict";

const reasonSelect = document.getElementById("reason_type");
const supportInput = document.getElementById("support");
const supportLabel = document.querySelector(".support-field");

function updateMedicalSupportRequirement() {
    const isMedicalAppointment = reasonSelect.value === "Cita médica";
    supportInput.required = isMedicalAppointment;
    supportLabel.classList.toggle("required-field", isMedicalAppointment);
}

reasonSelect.addEventListener("change", updateMedicalSupportRequirement);
updateMedicalSupportRequirement();
