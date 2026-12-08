import { activityEditorText } from "./constants.js";
import { placeName } from "./icons.js";

export function createPlanTools({
  apiFetch,
  requireLogin,
  pollJob,
  setLastSavedPlanNotice,
}) {
  function renderPlanEditor(plan, jobId, actions) {
    const existing = actions.nextElementSibling;
    if (existing?.classList.contains("plan-editor")) {
      existing.remove();
      actions.hidden = false;
      return;
    }
    document.querySelectorAll(".plan-editor, .plan-history").forEach((item) => item.remove());
    const form = document.createElement("form");
    form.className = "plan-editor";
    const heading = document.createElement("h3");
    heading.textContent = "Редагування активностей";
    const hint = document.createElement("p");
    hint.className = "hint";
    const activitiesPerDay = plan.days.length > 7 ? 2 : 3;
    const structuredPlan = plan.days.some((day) =>
      day.activities.some((activity) => typeof activity !== "string")
    );
    const knownPlaces = Array.from(
      new Set([
        ...(plan.live_info?.attractions || []).map((place) => place.name),
        ...plan.days.flatMap((day) => day.activities.map(placeName))
      ].filter(Boolean))
    );
    const placesDatalist = document.createElement("datalist");
    placesDatalist.id = `plan-edit-places-${crypto.randomUUID()}`;
    for (const knownPlace of knownPlaces) {
      const option = document.createElement("option");
      option.value = knownPlace;
      placesDatalist.append(option);
    }
    hint.textContent = structuredPlan
      ? `Редагуйте час, перевірену назву місця зі списку, дію, зв’язок з інтересом і логістику; потрібно ${activitiesPerDay} різних пунктів на день без повторення днів.`
      : "Старий текстовий план можна редагувати як окремі пункти.";
    form.append(heading, hint, placesDatalist);
    for (const [dayIndex, day] of plan.days.entries()) {
      const fieldset = document.createElement("fieldset");
      fieldset.className = "plan-edit-day";
      fieldset.dataset.dayIndex = String(dayIndex);
      const legend = document.createElement("legend");
      legend.textContent = `День ${dayIndex + 1} · ${day.date}`;
      fieldset.append(legend);
      for (const [activityIndex, activity] of day.activities.entries()) {
        appendPlanActivityField(fieldset, activity, dayIndex, activityIndex, placesDatalist.id);
      }
      form.append(fieldset);
    }
    const editorActions = document.createElement("div");
    editorActions.className = "plan-editor-actions";
    const saveButton = document.createElement("button");
    saveButton.type = "submit";
    saveButton.className = "button";
    saveButton.textContent = "Зберегти нову версію";
    const cancelButton = document.createElement("button");
    cancelButton.type = "button";
    cancelButton.className = "button secondary";
    cancelButton.textContent = "Скасувати";
    cancelButton.addEventListener("click", () => {
      form.remove();
      actions.hidden = false;
    });
    editorActions.append(saveButton, cancelButton);
    const status = document.createElement("p");
    status.className = "notice";
    status.hidden = true;
    status.setAttribute("aria-live", "polite");
    form.append(editorActions, status);
    actions.hidden = true;
    actions.after(form);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!form.reportValidity()) return;
      saveButton.disabled = true;
      status.hidden = true;
      status.classList.remove("error");
      const days = plan.days.map((day, dayIndex) => {
        const fieldset = form.querySelector(`[data-day-index="${dayIndex}"]`);
        return {
          ...day,
          activities: Array.from(
            fieldset.querySelectorAll(".plan-edit-activity")
          ).map((row) => {
            const legacyField = row.querySelector('[data-field="legacy"]');
            if (legacyField) return legacyField.value.trim();
            const enteredPlace = row.querySelector('[data-field="place_name"]').value.trim();
            const originalPlace = row.dataset.originalPlaceName || "";
            const preservedUk = row.dataset.placeNameUk || "";
            return {
              time_block: row.querySelector('[data-field="time_block"]').value || "flexible",
              place_name: enteredPlace,
              place_name_uk: enteredPlace === originalPlace && preservedUk ? preservedUk : null,
              action: row.querySelector('[data-field="action"]').value.trim(),
              why_it_fits: row.querySelector('[data-field="why_it_fits"]').value.trim(),
              logistics: row.querySelector('[data-field="logistics"]').value.trim()
            };
          })
        };
      });
      try {
        const response = await apiFetch(
          `/api/v1/jobs/${encodeURIComponent(jobId)}/plan`,
          {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({expected_version: plan.version || 1, days})
          }
        );
        if (response.status === 401) {
          requireLogin("Сеанс завершився. Увійдіть знову.");
          return;
        }
        if (response.status === 409) {
          setLastSavedPlanNotice({
            jobId,
            isError: true,
            text: "План уже змінено в іншій вкладці. Завантажили актуальну версію."
          });
          await pollJob(jobId);
          return;
        }
        if (!response.ok) {
          status.hidden = false;
          status.classList.add("error");
          status.textContent = response.status === 422
            ? `Не вдалося зберегти зміни. Переконайтеся, що вибрано перевірене місце зі списку, заповнено описи потрібної довжини, у кожному дні ${activitiesPerDay} різних пунктів і дні не повторюються.`
            : "Не вдалося зберегти зміни. Спробуйте ще раз.";
          return;
        }
        setLastSavedPlanNotice({
          jobId,
          isError: false,
          text: `Збережено нову версію плану (версія ${(plan.version || 1) + 1}).`
        });
        await pollJob(jobId);
      } catch {
        status.hidden = false;
        status.classList.add("error");
        status.textContent = "Не вдалося з’єднатися із сервером. Введений текст залишився у формі.";
      } finally {
        saveButton.disabled = false;
      }
    });
  }

  function appendPlanActivityField(fieldset, activity, dayIndex, activityIndex, placesDatalistId = "") {
    const row = document.createElement("div");
    row.className = "plan-edit-activity";
    if (typeof activity === "string") {
      const label = document.createElement("label");
      const input = document.createElement("textarea");
      input.id = `plan-edit-${dayIndex}-${activityIndex}-legacy-${crypto.randomUUID()}`;
      input.dataset.field = "legacy";
      input.minLength = 12;
      input.maxLength = 500;
      input.required = true;
      input.value = activityEditorText(activity);
      label.htmlFor = input.id;
      label.textContent = `Активність ${activityIndex + 1}`;
      row.append(label, input);
      fieldset.append(row);
      return;
    }
    const timeLabel = document.createElement("label");
    const timeSelect = document.createElement("select");
    timeSelect.id = `plan-edit-${dayIndex}-${activityIndex}-time_block-${crypto.randomUUID()}`;
    timeSelect.dataset.field = "time_block";
    for (const [value, text] of [
      ["morning", "Ранок"],
      ["midday", "Середина дня"],
      ["afternoon", "Після обіду"],
      ["evening", "Вечір"],
      ["flexible", "Час не задано"]
    ]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      timeSelect.append(option);
    }
    timeSelect.value = activity.time_block || "flexible";
    timeLabel.htmlFor = timeSelect.id;
    timeLabel.textContent = `${activityIndex + 1}. Час доби`;
    row.append(timeLabel, timeSelect);

    const placeLabel = document.createElement("label");
    const placeInput = document.createElement("input");
    placeInput.type = "text";
    placeInput.id = `plan-edit-${dayIndex}-${activityIndex}-place_name-${crypto.randomUUID()}`;
    placeInput.dataset.field = "place_name";
    if (placesDatalistId) placeInput.setAttribute("list", placesDatalistId);
    placeInput.minLength = 2;
    placeInput.maxLength = 140;
    placeInput.required = true;
    placeInput.value = activity.place_name;
    row.dataset.originalPlaceName = activity.place_name || "";
    if (activity.place_name_uk) row.dataset.placeNameUk = activity.place_name_uk;
    placeLabel.htmlFor = placeInput.id;
    placeLabel.textContent = `${activityIndex + 1}. Місце (з довідкового списку)`;
    row.append(placeLabel, placeInput);

    const fields = [
      ["action", "Що зробити або побачити", 12, 240],
      ["why_it_fits", "Чому це відповідає інтересу", 8, 200],
      ["logistics", "Логістика та що перевірити", 8, 240]
    ];
    for (const [field, labelText, minLength, maxLength] of fields) {
      const label = document.createElement("label");
      const input = document.createElement("textarea");
      input.id = `plan-edit-${dayIndex}-${activityIndex}-${field}-${crypto.randomUUID()}`;
      input.dataset.field = field;
      input.minLength = minLength;
      input.maxLength = maxLength;
      input.required = true;
      input.value = activity[field];
      label.htmlFor = input.id;
      label.textContent = `${activityIndex + 1}. ${labelText}`;
      row.append(label, input);
    }
    fieldset.append(row);
  }


  async function loadPlanHistory(plan, jobId, actions) {
    document.querySelectorAll(".plan-editor, .plan-history").forEach((item) => item.remove());
    const panel = document.createElement("section");
    panel.className = "plan-history";
    const heading = document.createElement("h3");
    heading.textContent = "Попередні версії";
    const status = document.createElement("p");
    status.className = "hint";
    status.textContent = "Завантажуємо історію…";
    panel.append(heading, status);
    actions.after(panel);
    try {
      const response = await apiFetch(
        `/api/v1/jobs/${encodeURIComponent(jobId)}/revisions`
      );
      if (response.status === 401) {
        requireLogin("Сеанс завершився. Увійдіть знову.");
        return;
      }
      if (!response.ok) throw new Error("revision_load_failed");
      const revisions = (await response.json()).revisions || [];
      const list = document.createElement("ol");
      for (const revision of revisions) {
        const item = document.createElement("li");
        const label = document.createElement("span");
        label.textContent = `Версія ${revision.version} · ${new Date(revision.created_at).toLocaleString("uk-UA")}`;
        item.append(label);
        if (revision.version !== plan.version) {
          const restoreButton = document.createElement("button");
          restoreButton.type = "button";
          restoreButton.className = "button secondary small";
          restoreButton.textContent = "Відновити";
          restoreButton.addEventListener("click", async () => {
            restoreButton.disabled = true;
            try {
              const restored = await apiFetch(
                `/api/v1/jobs/${encodeURIComponent(jobId)}/plan`,
                {
                  method: "PUT",
                  headers: {"Content-Type": "application/json"},
                  body: JSON.stringify({
                    expected_version: plan.version || 1,
                    days: revision.plan.days
                  })
                }
              );
              if (restored.status === 401) {
                requireLogin("Сеанс завершився. Увійдіть знову.");
                return;
              }
              if (restored.status === 409) {
                setLastSavedPlanNotice({
                  jobId,
                  isError: true,
                  text: "План уже змінено в іншій вкладці. Завантажили актуальну версію."
                });
                await pollJob(jobId);
                return;
              }
              if (restored.ok) {
                setLastSavedPlanNotice({
                  jobId,
                  isError: false,
                  text: `Відновлено версію ${revision.version} як версію ${(plan.version || 1) + 1}.`
                });
                await pollJob(jobId);
                return;
              }
              if (!status.isConnected) panel.append(status);
              status.className = "notice error";
              status.textContent = "Не вдалося відновити версію. Оновіть сторінку та повторіть спробу.";
            } catch {
              if (!status.isConnected) panel.append(status);
              status.className = "notice error";
              status.textContent = "Не вдалося з’єднатися із сервером. Спробуйте повторити дію.";
            } finally {
              restoreButton.disabled = false;
            }
          });
          item.append(restoreButton);
        }
        list.append(item);
      }
      status.remove();
      status.textContent = "";
      panel.append(list);
    } catch {
      status.className = "notice error";
      status.textContent = "Не вдалося завантажити історію версій.";
    }
  }


  async function loadGoogleMapsInfo(jobId, target) {
    target.hidden = false;
    const heading = document.createElement("h3");
    heading.textContent = "Місця та піший маршрут";
    const status = document.createElement("p");
    status.className = "hint";
    status.textContent = "Завантажуємо дані Google Maps…";
    target.replaceChildren(heading, status);

    try {
      const response = await apiFetch(
        `/api/v1/jobs/${encodeURIComponent(jobId)}/google-maps`
      );
      const info = await response.json();
      if (response.status === 401) {
        requireLogin("Сеанс завершився. Увійдіть знову.");
        return;
      }
      if (!response.ok) {
        throw new Error(info.error?.code || "maps_provider_unavailable");
      }
      const hasPlaces = Array.isArray(info.places) && info.places.length > 0;
      status.remove();
      if (!hasPlaces) {
        const empty = document.createElement("p");
        empty.className = "hint";
        empty.textContent = "Google Maps не знайшов популярних місць для цього напрямку.";
        target.append(empty);
      } else {
        const places = document.createElement("ol");
        places.className = "google-place-list";
        for (const place of info.places) {
          const item = document.createElement("li");
          const link = document.createElement("a");
          link.href = place.maps_uri;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = place.name;
          item.append(link);
          if (place.address) item.append(document.createTextNode(` — ${place.address}`));
          places.append(item);
        }
        target.append(places);
      }
      if (info.walking_route) {
        const route = document.createElement("p");
        const distance = (info.walking_route.distance_meters / 1000)
          .toLocaleString("uk-UA", {maximumFractionDigits: 1});
        const minutes = Math.max(1, Math.round(info.walking_route.duration_seconds / 60));
        route.textContent =
          `Пішки: ${distance} км · приблизно ${minutes} хв · ${info.walking_route.stops.join(" → ")}`;
        target.append(route);
        const routeLink = document.createElement("a");
        routeLink.className = "google-route-link";
        routeLink.href = info.walking_route.maps_uri;
        routeLink.target = "_blank";
        routeLink.rel = "noopener noreferrer";
        routeLink.textContent = "Відкрити маршрут у Google Maps ↗";
        target.append(routeLink);
      } else if (hasPlaces) {
        const noRoute = document.createElement("p");
        noRoute.className = "hint";
        noRoute.textContent = "Для побудови маршруту потрібно щонайменше два місця з координатами.";
        target.append(noRoute);
      }
      const attribution = document.createElement("span");
      attribution.className = "google-maps-attribution";
      attribution.setAttribute("translate", "no");
      attribution.textContent = info.attribution;
      target.append(attribution);
      const disclaimer = document.createElement("p");
      disclaimer.className = "hint";
      disclaimer.textContent =
        "Дані Google Maps отримуються окремо й не зберігаються у вашому плані. Перевірте актуальність перед виходом.";
      target.append(disclaimer);
    } catch (error) {
      status.classList.add("error");
      status.textContent = error instanceof Error && error.message === "maps_not_configured"
        ? "Оглядовий маршрут Google Maps зараз не підключено; дані OpenStreetMap і посилання на мапу вище залишаються доступними."
        : "Google Maps тимчасово недоступний. Дані OpenStreetMap залишаються доступними вище.";
    }
  }


  return { renderPlanEditor, loadPlanHistory, loadGoogleMapsInfo };
}
