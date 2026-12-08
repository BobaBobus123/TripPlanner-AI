import {
  formatAmount,
  parseList,
  planningModeLabel,
  quickIdeaPresets,
} from "./constants.js";

export function createWizardController({
  state,
  dom,
  apiFetch,
  showToast,
  setStatus,
  today,
  planSettingsStorageKey,
}) {
  const {
    form,
    fields,
    panels,
    stepMarkers,
    budgetSummary,
    dateHelp,
    previewDestination,
    previewOrigin,
    previewDates,
    previewDuration,
    previewBudget,
    preferenceChipStatus,
    rememberSettings,
    rememberStatus,
  } = dom;

  function updateDateRange() {
    const start = fields.start_date.value || today;
    fields.end_date.min = start;
    if (fields.end_date.value && fields.end_date.value < start) {
      fields.end_date.value = start;
    }
    if (!fields.start_date.value || !fields.end_date.value) {
      dateHelp.textContent = "До 31 дня. Прогноз погоди зазвичай доступний лише на найближчі 16 днів.";
      syncTripLengthButtons();
      updateTripPreview();
      return;
    }
    const days = Math.round(
      (Date.parse(fields.end_date.value) - Date.parse(fields.start_date.value)) / 86400000
    ) + 1;
    dateHelp.textContent = `Тривалість: ${days} дн. Максимум — 31 день; прогноз погоди — лише на найближчі 16 днів.`;
    syncTripLengthButtons(days);
    updateTripPreview();
  }

  function syncTripLengthButtons(duration = 0) {
    document.querySelectorAll("[data-trip-length-days]").forEach((button) => {
      button.setAttribute("aria-pressed", String(Number(button.dataset.tripLengthDays) === duration));
    });
  }

  document.querySelectorAll("[data-trip-length-days]").forEach((button) => {
    button.addEventListener("click", () => {
      const start = fields.start_date.value || today;
      fields.start_date.value = start;
      const end = new Date(`${start}T00:00:00Z`);
      end.setUTCDate(end.getUTCDate() + Number(button.dataset.tripLengthDays) - 1);
      fields.end_date.value = end.toISOString().slice(0, 10);
      fields.start_date.dispatchEvent(new Event("change", {bubbles: true}));
      fields.end_date.dispatchEvent(new Event("change", {bubbles: true}));
    });
  });

  function updateBudgetSummary() {
    const total = Number(fields.budget.value);
    const travelers = Number(fields.traveler_count.value);
    const currency = fields.currency.value.trim().toUpperCase();
    if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(travelers) || travelers < 1) {
      budgetSummary.textContent = "Вкажіть загальний бюджет і кількість мандрівників.";
      updateTripPreview();
      return;
    }
    budgetSummary.textContent =
      `≈ ${formatAmount(total / travelers)} ${currency || "валюти"} на людину · ${travelers} мандр.`;
    updateTripPreview();
  }

  function updateTripPreview() {
    if (!previewDestination) return;
    previewDestination.textContent = fields.destination.value.trim() || "Куди вирушимо?";
    previewOrigin.textContent = fields.origin.value.trim()
      ? `Виїзд із: ${fields.origin.value.trim()}`
      : "Місце виїзду можна додати";
    const start = fields.start_date.value;
    const end = fields.end_date.value;
    if (start && end && end >= start) {
      const dateOptions = {day: "numeric", month: "short", timeZone: "UTC"};
      const startLabel = new Intl.DateTimeFormat("uk-UA", dateOptions)
        .format(new Date(`${start}T00:00:00Z`));
      const endLabel = new Intl.DateTimeFormat("uk-UA", dateOptions)
        .format(new Date(`${end}T00:00:00Z`));
      const days = Math.round((Date.parse(end) - Date.parse(start)) / 86400000) + 1;
      previewDates.textContent = `${startLabel} — ${endLabel}`;
      previewDuration.textContent = `${days} дн. · ${fields.traveler_count.value || 1} мандр.`;
    } else {
      previewDates.textContent = "Оберіть дати";
      previewDuration.textContent = "Тривалість з’явиться тут";
    }
    const total = Number(fields.budget.value);
    const travelers = Number(fields.traveler_count.value);
    if (Number.isFinite(total) && total > 0 && Number.isFinite(travelers) && travelers >= 1) {
      previewBudget.textContent =
        `≈ ${formatAmount(total / travelers)} ${fields.currency.value.trim().toUpperCase()} на людину`;
    } else {
      previewBudget.textContent = "Бюджет на людину —";
    }
  }


  function applyTripPreset(preset, statusMessage) {
    const start = new Date();
    start.setDate(start.getDate() + (preset.offsetDays || 1));
    const end = new Date(start);
    end.setDate(end.getDate() + (preset.durationDays || 3) - 1);
    const dateInputValue = (value) => {
      const localDate = new Date(value.getTime() - value.getTimezoneOffset() * 60000);
      return localDate.toISOString().slice(0, 10);
    };
    fields.destination.value = preset.destination;
    fields.origin.value = preset.origin || "";
    fields.start_date.value = dateInputValue(start);
    fields.end_date.value = dateInputValue(end);
    fields.budget.value = String(preset.budget);
    fields.currency.value = preset.currency;
    fields.traveler_count.value = String(preset.travelers);
    fields.interests.value = (preset.interests || []).join("\n");
    fields.constraints.value = (preset.constraints || []).join("\n");
    fields.travel_style.value = preset.travelStyle || "balanced";
    fields.accommodation_type.value = preset.accommodationType ?? "";
    document.querySelector("#weather-required").checked = Boolean(preset.weatherRequired);
    for (const field of [
      fields.destination,
      fields.origin,
      fields.start_date,
      fields.end_date,
      fields.budget,
      fields.currency,
      fields.traveler_count,
      fields.interests,
      fields.constraints,
      fields.travel_style,
      fields.accommodation_type,
    ]) {
      field.dispatchEvent(new Event("input", {bubbles: true}));
      field.dispatchEvent(new Event("change", {bubbles: true}));
    }
    updateDateRange();
    updateBudgetSummary();
    updatePreferenceCounters();
    syncPreferenceButtons("interests");
    syncPreferenceButtons("constraints");
    syncVisualSelectCards("travel-style");
    syncVisualSelectCards("accommodation-type");
    if (rememberSettings.checked) savePlanPreferences();
    const exampleStatus = document.querySelector("#example-status");
    if (exampleStatus && statusMessage) {
      exampleStatus.hidden = false;
      exampleStatus.textContent = statusMessage;
    }
  }

  document.querySelector("#fill-example").addEventListener("click", () => {
    applyTripPreset(
      {
        destination: "Львів",
        origin: "Київ",
        offsetDays: 1,
        durationDays: 3,
        budget: 12000,
        currency: "UAH",
        travelers: 2,
        interests: ["Архітектура", "Місцева кухня"],
        constraints: ["Без тривалих піших маршрутів"],
        travelStyle: "balanced",
        accommodationType: "hostel",
        weatherRequired: false
      },
      "Приклад Львова заповнено. Перевірте дати, бюджет і побажання перед надсиланням."
    );
  });

  function attachLocationSearch(field, options, status, label) {
    let timer = null;
    let controller = null;
    field.addEventListener("input", () => {
      window.clearTimeout(timer);
      if (controller) controller.abort();
      options.replaceChildren();
      const query = field.value.trim();
      if (query.length < 2) {
        status.textContent = `Введіть щонайменше 2 символи, щоб знайти ${label}, або продовжуйте вручну.`;
        return;
      }
      status.textContent = `Шукаємо ${label}…`;
      timer = window.setTimeout(async () => {
        const currentController = new AbortController();
        controller = currentController;
        try {
          const response = await apiFetch(
            `/api/v1/destinations/search?q=${encodeURIComponent(query)}`,
            {signal: currentController.signal}
          );
          const body = await response.json();
          if (!response.ok) {
            throw new Error(body.error?.message || `Не вдалося знайти ${label}.`);
          }
          if (field.value.trim() !== query) return;
          const suggestions = Array.isArray(body.suggestions)
            ? body.suggestions.filter((suggestion) => typeof suggestion === "string")
            : [];
          for (const suggestion of suggestions) {
            const option = document.createElement("option");
            option.value = suggestion;
            options.append(option);
          }
          status.textContent = suggestions.length
            ? `Знайдено варіантів: ${suggestions.length}. Оберіть зі списку або продовжуйте вводити вручну.`
            : "Збігів не знайдено. Можна ввести назву вручну.";
        } catch (error) {
          if (error instanceof Error && error.name === "AbortError") return;
          status.textContent = error instanceof Error && error.name !== "TypeError"
            ? error.message
            : `Пошук тимчасово недоступний. Введіть ${label} вручну.`;
        } finally {
          if (controller === currentController) controller = null;
        }
      }, 300);
    });
  }

  attachLocationSearch(
    fields.destination,
    document.querySelector("#destination-options"),
    document.querySelector("#destination-search-status"),
    "місто або регіон"
  );
  attachLocationSearch(
    fields.origin,
    document.querySelector("#origin-options"),
    document.querySelector("#origin-search-status"),
    "місто або аеропорт відправлення"
  );


  function showStep(step, focusField = true) {
    state.currentStep = step;
    panels.forEach((panel) => { panel.hidden = Number(panel.dataset.step) !== step; });
    stepMarkers.forEach((marker, index) => {
      const badge = marker.querySelector("span");
      if (index + 1 === step) {
        marker.setAttribute("aria-current", "step");
        delete marker.dataset.stepDone;
        if (badge) badge.textContent = String(index + 1);
      } else if (index + 1 < step) {
        marker.removeAttribute("aria-current");
        marker.dataset.stepDone = "true";
        if (badge) badge.textContent = "✓";
      } else {
        marker.removeAttribute("aria-current");
        delete marker.dataset.stepDone;
        if (badge) badge.textContent = String(index + 1);
      }
    });
    if (focusField) {
      document.querySelector(`#${step === 1 ? "destination" : step === 2 ? "interests" : "review-title"}`).focus();
    }
    if (step === 3) renderReview();
  }

  function syncVisualSelectCards(selectId) {
    const select = document.getElementById(selectId);
    const group = document.querySelector(`[data-select-cards="${selectId}"]`);
    if (!select || !group) return;
    group.querySelectorAll("[data-select-value]").forEach((button) => {
      button.setAttribute("aria-checked", String(button.dataset.selectValue === select.value));
    });
  }

  document.querySelectorAll("[data-select-cards]").forEach((group) => {
    const selectId = group.dataset.selectCards;
    const select = document.getElementById(selectId);
    if (!select) return;
    group.addEventListener("click", (event) => {
      const button = event.target.closest("[data-select-value]");
      if (!button) return;
      select.value = button.dataset.selectValue;
      syncVisualSelectCards(selectId);
      select.dispatchEvent(new Event("change", {bubbles: true}));
    });
    select.addEventListener("change", () => syncVisualSelectCards(selectId));
    syncVisualSelectCards(selectId);
  });

  function syncPreferenceButtons(fieldName) {
    const field = fields[fieldName];
    if (!field) return;
    const selected = new Set(parseList(field.value).map((value) => value.toLocaleLowerCase()));
    document.querySelectorAll(`[data-preference-field="${fieldName}"]`).forEach((button) => {
      const value = button.dataset.preferenceValue.toLocaleLowerCase();
      button.setAttribute("aria-pressed", String(selected.has(value)));
    });
  }

  document.querySelectorAll("[data-preference-field]").forEach((button) => {
    button.addEventListener("click", () => {
      const field = fields[button.dataset.preferenceField];
      const value = button.dataset.preferenceValue;
      if (!field || !value) return;
      const values = parseList(field.value);
      const selectedIndex = values.findIndex(
        (item) => item.toLocaleLowerCase() === value.toLocaleLowerCase()
      );
      if (selectedIndex === -1) {
        if (values.length >= 10) {
          preferenceChipStatus.textContent = "Можна додати не більше ніж 10 пунктів у кожному списку.";
          return;
        }
        values.push(value);
      } else {
        values.splice(selectedIndex, 1);
      }
      preferenceChipStatus.textContent = "";
      field.value = values.join("\n");
      field.dispatchEvent(new Event("input", {bubbles: true}));
      field.focus();
    });
  });
  fields.interests.addEventListener("input", () => syncPreferenceButtons("interests"));
  fields.constraints.addEventListener("input", () => syncPreferenceButtons("constraints"));
  syncPreferenceButtons("interests");
  syncPreferenceButtons("constraints");

  function updatePreferenceCounters() {
    for (const [fieldName, label] of [["interests", "побажань"], ["constraints", "обмежень"]]) {
      const field = fields[fieldName];
      const items = parseList(field.value);
      const counter = document.querySelector(`#${fieldName}-counter`);
      counter.textContent = `${items.length} з 10 ${label} · ${field.value.length} з 900 символів`;
      counter.dataset.overLimit = String(
        items.length > 10 || items.some((item) => item.length > 80) || field.value.length >= 900
      );
    }
  }

  function savePlanPreferences() {
    if (!rememberSettings.checked) return;
    try {
      localStorage.setItem(planSettingsStorageKey, JSON.stringify({
        remember: true,
        destination: fields.destination.value,
        origin: fields.origin.value,
        start_date: fields.start_date.value,
        end_date: fields.end_date.value,
        budget: fields.budget.value,
        currency: fields.currency.value,
        traveler_count: fields.traveler_count.value,
        interests: fields.interests.value,
        constraints: fields.constraints.value,
        travel_style: fields.travel_style.value,
        accommodation_type: fields.accommodation_type.value,
        weather_required: document.querySelector("#weather-required").checked
      }));
      rememberStatus.textContent = "Налаштування збережені лише у цьому браузері.";
    } catch {
      rememberStatus.textContent = "Браузер не дозволив зберегти налаштування на цьому пристрої.";
    }
  }

  function restorePlanPreferences() {
    try {
      const saved = JSON.parse(localStorage.getItem(planSettingsStorageKey) || "null");
      if (!saved || saved.remember !== true) return;
      rememberSettings.checked = true;
      for (const [name, field] of Object.entries(fields)) {
        if (typeof saved[name] === "string") field.value = saved[name];
      }
      if (typeof saved.traveler_count === "string") {
        fields.traveler_count.value = saved.traveler_count;
      }
      if (saved.start_date && saved.start_date < today) {
        fields.start_date.value = "";
        fields.end_date.value = "";
      } else if (saved.end_date && saved.end_date < saved.start_date) {
        fields.end_date.value = "";
      }
      if (typeof saved.weather_required === "boolean") {
        document.querySelector("#weather-required").checked = saved.weather_required;
      }
      updateDateRange();
      updateBudgetSummary();
      syncPreferenceButtons("interests");
      syncPreferenceButtons("constraints");
      syncVisualSelectCards("travel-style");
      syncVisualSelectCards("accommodation-type");
      updatePreferenceCounters();
      rememberStatus.textContent = "Збережені налаштування відновлено. Перевірте дати перед створенням плану.";
    } catch {
      rememberStatus.textContent = "Не вдалося прочитати збережені налаштування; заповніть форму вручну.";
    }
  }

  rememberSettings.addEventListener("change", () => {
    if (rememberSettings.checked) {
      savePlanPreferences();
      return;
    }
    try {
      localStorage.removeItem(planSettingsStorageKey);
      rememberStatus.textContent = "Збережені налаштування видалено з цього браузера.";
    } catch {
      rememberStatus.textContent = "Браузер не дозволив видалити збережені налаштування.";
    }
  });
  form.addEventListener("input", () => {
    updatePreferenceCounters();
    updateTripPreview();
    savePlanPreferences();
  });
  form.addEventListener("change", savePlanPreferences);
  restorePlanPreferences();
  updatePreferenceCounters();

  function validateStepOne() {
    const destination = fields.destination;
    destination.setCustomValidity(destination.value.trim() ? "" : "Введіть напрямок подорожі.");
    const start = fields.start_date.value;
    const end = fields.end_date.value;
    fields.end_date.setCustomValidity("");
    if (start && end && end < start) {
      fields.end_date.setCustomValidity("Дата завершення має бути не раніше дати початку.");
    } else if (start && end && (Date.parse(end) - Date.parse(start)) / 86400000 > 30) {
      fields.end_date.setCustomValidity("Подорож не може тривати довше ніж 31 календарний день.");
    }
    return !panels[0].querySelector(":invalid");
  }

  function validateStepTwo() {
    for (const [name, field] of [["interests", fields.interests], ["constraints", fields.constraints]]) {
      const values = parseList(field.value);
      if (values.length > 10 || values.some((value) => value.length > 80)) {
        field.setCustomValidity(name === "interests"
          ? "Вкажіть не більше ніж 10 інтересів, кожен до 80 символів."
          : "Вкажіть не більше ніж 10 обмежень, кожне до 80 символів.");
      } else {
        field.setCustomValidity("");
      }
    }
    return !panels[1].querySelector(":invalid");
  }

  function showInvalidField(panel) {
    const invalid = panel.querySelector(":invalid");
    if (invalid) {
      invalid.focus();
      invalid.reportValidity();
    }
  }

  function requestPayload() {
    return {
      destination: fields.destination.value.trim(),
      origin: fields.origin.value.trim() || null,
      start_date: fields.start_date.value,
      end_date: fields.end_date.value,
      budget: Number(fields.budget.value),
      currency: fields.currency.value.trim().toUpperCase(),
      traveler_count: Number(fields.traveler_count.value),
      interests: parseList(fields.interests.value),
      constraints: parseList(fields.constraints.value),
      travel_style: fields.travel_style.value,
      accommodation_type: fields.accommodation_type.value || null,
      weather_required: document.querySelector("#weather-required").checked
    };
  }

  function renderReview() {
    const payload = requestPayload();
    const entries = [
      ["Режим планування", planningModeLabel(state.planningModeState.mode)],
      ["Напрямок", payload.destination],
      ["Звідки", payload.origin || "Не вказано"],
      ["Дати", `${payload.start_date} — ${payload.end_date}`],
      ["Бюджет", `${payload.budget} ${payload.currency}`],
      ["Бюджет на одного", `≈ ${formatAmount(payload.budget / payload.traveler_count)} ${payload.currency}`],
      ["Мандрівники", String(payload.traveler_count)],
      ["Стиль витрат", {
        budget: "Економний",
        balanced: "Збалансований",
        comfort: "Комфортний"
      }[payload.travel_style]],
      ["Побажання до житла", {
        hotel: "Готель",
        apartment: "Апартаменти",
        hostel: "Хостел",
        guesthouse: "Гостьовий дім"
      }[payload.accommodation_type] || "Не принципово"],
      ["Інтереси", payload.interests.join(", ") || "Не вказані"],
      ["Обмеження", payload.constraints.join(", ") || "Не вказані"],
      ["Погода", payload.weather_required ? "Важлива (прогноз — лише на найближчі 16 днів)" : "Не обов’язково"]
    ];
    const review = document.querySelector("#review");
    review.replaceChildren();
    for (const [label, value] of entries) {
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      review.append(term, description);
    }
  }

  function clearFieldErrors() {
    Object.values(fields).forEach((field) => {
      field.removeAttribute("aria-invalid");
      const errorId = `server-error-${field.name}`;
      const descriptions = (field.getAttribute("aria-describedby") || "")
        .split(/\s+/)
        .filter((id) => id && id !== errorId);
      if (descriptions.length) field.setAttribute("aria-describedby", descriptions.join(" "));
      else field.removeAttribute("aria-describedby");
    });
    document.querySelectorAll("[data-server-error]").forEach((node) => node.remove());
  }

  function showServerFieldErrors(names) {
    clearFieldErrors();
    let targetStep = 1;
    for (const name of names) {
      const field = fields[name];
      if (!field) continue;
      field.setAttribute("aria-invalid", "true");
      const message = document.createElement("span");
      message.dataset.serverError = "true";
      message.id = `server-error-${name}`;
      message.className = "hint";
      message.textContent = "Перевірте це поле.";
      const descriptions = field.getAttribute("aria-describedby");
      field.setAttribute("aria-describedby", [descriptions, message.id].filter(Boolean).join(" "));
      field.insertAdjacentElement("afterend", message);
      if (["interests", "constraints", "travel_style", "accommodation_type"].includes(name)) {
        targetStep = 2;
      }
    }
    showStep(targetStep);
    const firstInvalid = panels[targetStep - 1].querySelector('[aria-invalid="true"]');
    if (firstInvalid) firstInvalid.focus();
  }


  return {
    updateDateRange,
    syncTripLengthButtons,
    updateBudgetSummary,
    updateTripPreview,
    applyTripPreset,
    attachLocationSearch,
    showStep,
    syncVisualSelectCards,
    syncPreferenceButtons,
    updatePreferenceCounters,
    savePlanPreferences,
    restorePlanPreferences,
    validateStepOne,
    validateStepTwo,
    showInvalidField,
    requestPayload,
    renderReview,
    clearFieldErrors,
    showServerFieldErrors,
  };
}
