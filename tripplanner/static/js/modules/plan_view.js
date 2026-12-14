import { formatAmount } from "./constants.js";
import {
  buildPlaceLookup,
  createWeatherIcon,
  directionsUrl,
  formatPlaceLabel,
  placeName,
  resolvePlaceNames,
  weatherDescription,
} from "./icons.js";
import { renderTripAssistant } from "./assistant.js";
import { renderInteractiveMap, renderPackingChecklist } from "./plan_extras.js";

export function createPlanRenderer({
  apiFetch,
  requireLogin,
  showToast,
  navigateTo,
  renderPlanEditor,
  loadPlanHistory,
  consumeLastSavedPlanNotice,
}) {
  function displayPlan(plan, target, jobId) {
    const title = document.createElement("h2");
    title.className = "plan-section-title";
    title.textContent = "Ваш маршрут";
    target.replaceChildren(title);

    const sourceNames = {
      main: "Створено AI-моделлю",
      ollama: "Створено Ollama",
      fallback: "Офлайн-план",
      cache: "Збережений результат",
      mock: "Офлайн-маршрут із довідника",
      recorded: "Записаний приклад"
    };
    const overview = document.createElement("section");
    overview.className = "plan-overview";
    overview.setAttribute("aria-label", "Підсумок плану");
    const overviewBadges = document.createElement("div");
    overviewBadges.className = "plan-overview-badges";
    const source = document.createElement("span");
    source.className = "plan-source";
    source.textContent = sourceNames[plan.source] || "Джерело плану не вказане";
    const versionBadge = document.createElement("span");
    versionBadge.className = "plan-version-badge";
    versionBadge.textContent = `Версія ${plan.version || 1}`;
    overviewBadges.append(source, versionBadge);
    overview.append(overviewBadges);

    const facts = document.createElement("div");
    facts.className = "plan-facts";
    const dayCount = plan.days.length;
    const travelerCount = Number(plan.traveler_count);
    const pluralRules = new Intl.PluralRules("uk");
    const dayLabel = {
      one: "день",
      few: "дні",
      many: "днів",
      other: "днів"
    }[pluralRules.select(dayCount)];
    const travelerLabel = {
      one: "мандрівник",
      few: "мандрівники",
      many: "мандрівників",
      other: "мандрівників"
    }[pluralRules.select(travelerCount)];
    const addFact = (label, value) => {
      const fact = document.createElement("div");
      fact.className = "plan-fact";
      const caption = document.createElement("span");
      caption.textContent = label;
      const detail = document.createElement("strong");
      detail.textContent = value;
      fact.append(caption, detail);
      facts.append(fact);
    };
    addFact("Тривалість", `${dayCount} ${dayLabel}`);
    addFact("Мандрівники", `${travelerCount} ${travelerLabel}`);
    addFact("Бюджет на всіх", `${formatAmount(Number(plan.budget))} ${plan.currency}`);
    addFact(
      "На людину",
      `≈ ${formatAmount(Number(plan.budget) / travelerCount)} ${plan.currency}`
    );
    overview.append(facts);
    if (plan.live_info?.walking_estimate) {
      const walk = plan.live_info.walking_estimate;
      const km = (walk.distance_meters / 1000).toLocaleString("uk-UA", {maximumFractionDigits: 1});
      const minutes = Math.max(1, Math.round(walk.duration_seconds / 60));
      const walkNote = document.createElement("p");
      walkNote.className = "plan-origin";
      walkNote.textContent =
        `Орієнтовна піша прогулянка по ${walk.stops} основних точках (OSRM): ~${km} км · ~${minutes} хв`;
      overview.append(walkNote);
    }
    if (plan.origin) {
      const origin = document.createElement("p");
      origin.className = "plan-origin";
      origin.textContent = `Виїзд із ${plan.origin}`;
      overview.append(origin);
    }
    if (plan.live_info) {
      const live = plan.live_info;
      const sourceLabels = {
        OpenStreetMap: "OpenStreetMap (Overpass)",
        Wikipedia: "Wikipedia (резервний геопошук)",
        "Offline guide": "Вбудований офлайн-довідник",
        Mixed: "OpenStreetMap + довідник",
        None: "Перевірені точки не знайдені"
      };
      const verification = document.createElement("div");
      verification.className = "live-data-banner";
      if (live.geocoding_ambiguous || (Array.isArray(live.data_warnings) && live.data_warnings.length)) {
        verification.classList.add("is-warning");
      }
      const metaParts = [];
      if (live.resolved_location || live.country_code) {
        const locLabel = live.resolved_location || plan.destination;
        const countrySuffix = live.country_code && !locLabel.includes(live.country_code)
          ? ` (${live.country_code})`
          : "";
        metaParts.push(`Локація: ${locLabel}${countrySuffix}`);
      }
      if (live.places_source) {
        metaParts.push(`Джерело місць: ${sourceLabels[live.places_source] || live.places_source}`);
      }
      if (metaParts.length) {
        const line = document.createElement("p");
        line.className = "live-data-meta";
        line.textContent = metaParts.join(" · ");
        verification.append(line);
      }
      if (Array.isArray(live.data_warnings) && live.data_warnings.length) {
        for (const warnText of live.data_warnings) {
          const warn = document.createElement("p");
          warn.className = "live-data-warning";
          warn.textContent = warnText;
          verification.append(warn);
        }
      }
      if (live.geocoding_ambiguous || live.places_source === "Wikipedia" || live.places_source === "None") {
        const altRow = document.createElement("div");
        altRow.className = "live-data-actions";
        if (Array.isArray(live.location_alternatives) && live.location_alternatives.length) {
          const altHint = document.createElement("span");
          altHint.className = "hint";
          altHint.textContent = "Інші варіанти міста:";
          altRow.append(altHint);
          for (const alt of live.location_alternatives.slice(0, 3)) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "choice-chip";
            btn.textContent = alt;
            btn.addEventListener("click", () => {
              const destField = document.querySelector("#destination");
              if (destField) {
                destField.value = alt;
                destField.dispatchEvent(new Event("input", {bubbles: true}));
                destField.dispatchEvent(new Event("change", {bubbles: true}));
              }
              navigateTo("/new");
            });
            altRow.append(btn);
          }
        }
        const refineBtn = document.createElement("button");
        refineBtn.type = "button";
        refineBtn.className = "button secondary small";
        refineBtn.textContent = "Підтвердити / змінити місто";
        refineBtn.addEventListener("click", () => {
          const destField = document.querySelector("#destination");
          if (destField && !destField.value.trim()) {
            destField.value = plan.destination;
            destField.dispatchEvent(new Event("input", {bubbles: true}));
          }
          navigateTo("/new");
        });
        altRow.append(refineBtn);
        verification.append(altRow);
      }
      if (verification.childElementCount > 0) {
        overview.append(verification);
      }
    }
    target.append(overview);
    const priceNote = document.createElement("p");
    priceNote.className = "plan-disclaimer";
    priceNote.textContent = "Точні ціни та години роботи перевіряйте перед візитом.";
    target.append(priceNote);
    const placesByName = buildPlaceLookup(plan.live_info);
    const actions = document.createElement("div");
    actions.className = "plan-actions";
    const editButton = document.createElement("button");
    editButton.type = "button";
    editButton.className = "button small";
    editButton.textContent = "Редагувати маршрут";
    const variantButton = document.createElement("button");
    variantButton.type = "button";
    variantButton.className = "button secondary small";
    variantButton.textContent = "Створити новий варіант";
    const variantStatus = document.createElement("p");
    variantStatus.className = "notice";
    variantStatus.hidden = true;
    variantStatus.setAttribute("role", "status");
    variantStatus.setAttribute("aria-live", "polite");
    editButton.addEventListener("click", () => {
      renderPlanEditor(plan, jobId, actions);
    });
    let variantIdempotencyKey = null;
    variantButton.addEventListener("click", async () => {
      if (!variantIdempotencyKey) variantIdempotencyKey = crypto.randomUUID();
      variantButton.disabled = true;
      variantStatus.hidden = false;
      variantStatus.classList.remove("error");
      variantStatus.textContent = "Створюємо окремий варіант маршруту…";
      try {
        const response = await apiFetch(
          `/api/v1/jobs/${encodeURIComponent(jobId)}/variants`,
          {
            method: "POST",
            headers: {"Idempotency-Key": variantIdempotencyKey}
          }
        );
        if (response.status === 401) {
          requireLogin("Сеанс завершився. Увійдіть знову.");
          return;
        }
        const body = await response.json();
        if (!response.ok) {
          if (response.status < 500) variantIdempotencyKey = null;
          variantStatus.classList.add("error");
          variantStatus.textContent = {
            job_not_ready: "Дочекайтеся завершення створення маршруту.",
            rate_limited: "Денний ліміт створення маршрутів вичерпано.",
            daily_budget_exceeded: "Денний бюджет на AI вичерпано.",
            provider_unavailable: "Створення маршруту тимчасово недоступне."
          }[body.error?.code] || body.error?.message || "Не вдалося створити варіант.";
          return;
        }
        variantIdempotencyKey = null;
        await navigateTo(`/trips/${encodeURIComponent(body.job.id)}`);
      } catch {
        variantStatus.classList.add("error");
        variantStatus.textContent =
          "Не вдалося отримати відповідь. Повторіть спробу — дублікат не створиться.";
      } finally {
        variantButton.disabled = false;
      }
    });
    const historyButton = document.createElement("button");
    historyButton.type = "button";
    historyButton.className = "button secondary small";
    historyButton.textContent = "Версії";
    historyButton.addEventListener("click", () => {
      void loadPlanHistory(plan, jobId, actions);
    });
    historyButton.setAttribute("aria-label", "Переглянути попередні версії плану");
    const markdownLink = document.createElement("a");
    markdownLink.className = "button secondary small";
    markdownLink.href = `/api/v1/jobs/${encodeURIComponent(jobId)}/export?format=markdown`;
    markdownLink.textContent = "Завантажити Markdown";
    const copyButton = document.createElement("button");
    copyButton.type = "button";
    copyButton.className = "button secondary small";
    copyButton.textContent = "Скопіювати план";
    copyButton.addEventListener("click", async () => {
      const timeLabels = {
        morning: "Ранок",
        midday: "Середина дня",
        afternoon: "Після обіду",
        evening: "Вечір",
        flexible: "Час не задано"
      };
      const lines = [
        `# Маршрут: ${plan.destination}`,
        `Дати: ${plan.start_date} — ${plan.end_date}`,
        `Бюджет: ${formatAmount(Number(plan.budget))} ${plan.currency}`,
        "",
        ...plan.days.flatMap((day, index) => [
          `## День ${index + 1} · ${day.date}`,
          ...(day.daily_budget_limit !== null && day.daily_budget_limit !== undefined
            ? [`Ліміт дня: ${formatAmount(Number(day.daily_budget_limit))} ${plan.currency} (частка бюджету, не прогноз витрат)`]
            : []),
          ...day.activities.flatMap((activity) => [
            `- ${timeLabels[activity.time_block] || "Час не задано"} · ${formatPlaceLabel(activity, placesByName)}`,
            ...(typeof activity === "string"
              ? [`  ${activity}`]
              : [
                  `  ${activity.action}`,
                  `  Чому підходить: ${activity.why_it_fits}`,
                  `  Логістика: ${activity.logistics}`
                ])
          ]),
          ""
        ])
      ];
      try {
        await navigator.clipboard.writeText(lines.join("\n"));
        copyButton.textContent = "План скопійовано";
        showToast("План скопійовано до буфера обміну.");
        window.setTimeout(() => {
          if (copyButton.isConnected) copyButton.textContent = "Скопіювати план";
        }, 2500);
      } catch {
        copyButton.textContent = "Копіювання недоступне";
        showToast("Не вдалося скопіювати план.", true);
      }
    });
    const jsonLink = document.createElement("a");
    jsonLink.className = "button secondary small";
    jsonLink.href = `/api/v1/jobs/${encodeURIComponent(jobId)}/export?format=json`;
    jsonLink.textContent = "JSON";
    const icsLink = document.createElement("a");
    icsLink.className = "button secondary small";
    icsLink.href = `/api/v1/jobs/${encodeURIComponent(jobId)}/export?format=ics`;
    icsLink.textContent = "Календар (.ics)";
    const messengerButton = document.createElement("button");
    messengerButton.type = "button";
    messengerButton.className = "button secondary small";
    messengerButton.textContent = "Для месенджера";
    messengerButton.addEventListener("click", async () => {
      const compactLines = [
        `Маршрут: ${plan.destination} (${plan.start_date} — ${plan.end_date})`,
        `Бюджет: ${formatAmount(Number(plan.budget))} ${plan.currency}`,
        "",
        ...plan.days.map((day, idx) => {
          const stops = day.activities
            .map((activity) => formatPlaceLabel(activity, placesByName))
            .join(" → ");
          return `День ${idx + 1} (${day.date}): ${stops}`;
        })
      ];
      try {
        await navigator.clipboard.writeText(compactLines.join("\n"));
        showToast("Короткий маршрут для чату скопійовано.");
      } catch {
        showToast("Не вдалося скопіювати текст.", true);
      }
    });
    const printButton = document.createElement("button");
    printButton.type = "button";
    printButton.className = "button secondary small";
    printButton.textContent = "Друкувати";
    printButton.addEventListener("click", () => window.print());
    actions.append(editButton, variantButton, historyButton, copyButton, messengerButton, markdownLink, jsonLink, icsLink, printButton);
    const variantNote = document.createElement("p");
    variantNote.className = "hint variant-note";
    variantNote.textContent =
      "Новий варіант створиться окремо; збережені правки цього маршруту залишаться без змін.";
    const savedNotice = consumeLastSavedPlanNotice(jobId);
    if (savedNotice) {
      variantStatus.hidden = false;
      variantStatus.classList.toggle("error", Boolean(savedNotice.isError));
      variantStatus.textContent = savedNotice.text;
      showToast(savedNotice.text, Boolean(savedNotice.isError));
    }
    target.append(actions, variantNote, variantStatus);

    const weatherByDate = new Map(
      (plan.live_info?.weather || []).map((day) => [day.date, day])
    );
    const categoriesByPlace = new Map(
      (plan.live_info?.attractions || []).map((place) => [place.name, place.category])
    );
    const details = document.createElement("details");
    details.className = "plan-details";
    const detailsSummary = document.createElement("summary");
    detailsSummary.textContent = "Деталі, джерела та перевірки";
    const detailsContent = document.createElement("div");
    detailsContent.className = "plan-details-content";
    let hasDetails = false;
    const addDetailList = (label, values) => {
      if (!values || !values.length) return;
      const section = document.createElement("section");
      const heading = document.createElement("h4");
      heading.textContent = label;
      const list = document.createElement("ul");
      for (const value of values) {
        const item = document.createElement("li");
        item.textContent = value;
        list.append(item);
      }
      section.append(heading, list);
      detailsContent.append(section);
      hasDetails = true;
    };

    addDetailList("Поради", plan.travel_tips || []);
    addDetailList(
      "Потрібно перевірити",
      (plan.missing_data || []).map((item) => ({
        live_weather: "Прогноз погоди на всі дати",
        current_prices: "Актуальні ціни",
        opening_hours: "Години роботи",
        budget_estimates: "Фактичні витрати",
        currency_conversion: "Курс обміну"
      }[item] || item))
    );
    if (plan.live_info) {
      const live = plan.live_info;
      const placeDetails = (label, places) => {
        if (!places || !places.length) return;
        const section = document.createElement("section");
        const heading = document.createElement("h4");
        heading.textContent = label;
        const list = document.createElement("ul");
        for (const place of places) {
          const item = document.createElement("li");
          const searchName = place.local_name || place.name;
          const ukName = place.name_uk || (place.local_name && place.name !== place.local_name ? place.name : "");
          const link = document.createElement("a");
          link.href = `https://www.openstreetmap.org/search?query=${encodeURIComponent(
            `${searchName} ${plan.destination}`
          )}`;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = searchName;
          item.append(link);
          if (ukName && ukName.toLocaleLowerCase("uk-UA") !== searchName.toLocaleLowerCase("uk-UA")) {
            const ukSpan = document.createElement("span");
            ukSpan.className = "activity-place-translation";
            ukSpan.textContent = ukName;
            item.append(document.createTextNode(" "), ukSpan);
          }
          if (place.address) item.append(document.createTextNode(` · ${place.address}`));
          list.append(item);
        }
        section.append(heading, list);
        detailsContent.append(section);
        hasDetails = true;
      };
      placeDetails("Додаткові місця поруч", live.attractions || []);
      placeDetails("Варіанти житла поруч", live.accommodations || []);
      if (live.budget_conversion) {
        const conversion = live.budget_conversion;
        const note = document.createElement("p");
        note.textContent = `Орієнтовний бюджет у місцевій валюті: `
          + `${formatAmount(Number(conversion.amount))} ${conversion.to_currency}. `
          + `Курс ${conversion.rate} станом на ${conversion.effective_date}. `
          + "Це перерахунок бюджету, а не підтвердження цін.";
        detailsContent.append(note);
        hasDetails = true;
      }
      if (live.climate_summary) {
        const climate = live.climate_summary;
        const note = document.createElement("p");
        note.textContent = `Кліматична довідка за ${climate.reference_period}: `
          + `${climate.average_temperature_min}–${climate.average_temperature_max} °C, `
          + `${climate.average_precipitation_mm} мм опадів у середньому. Це не прогноз на дати поїздки.`;
        detailsContent.append(note);
        hasDetails = true;
      }
      if (live.country_info) {
        const c = live.country_info;
        const infoParts = [];
        if (c.name) infoParts.push(`Країна: ${c.name}`);
        if (c.languages?.length) infoParts.push(`Мови: ${c.languages.join(", ")}`);
        if (c.timezones?.length) infoParts.push(`Часові пояси: ${c.timezones.join(", ")}`);
        if (c.calling_code) infoParts.push(`Телефонний код: ${c.calling_code}`);
        if (c.driving_side) {
          infoParts.push(`Рух: ${c.driving_side === "left" ? "лівосторонній" : "правосторонній"}`);
        }
        if (infoParts.length) {
          addDetailList("Довідка про країну", infoParts);
        }
      }
      if (live.sources && live.sources.length) {
        const note = document.createElement("p");
        note.textContent = `Джерела довідкових даних: ${live.sources.join(", ")}.`;
        detailsContent.append(note);
        hasDetails = true;
      }
    }
    if (plan.days.some((day) => day.daily_budget_limit !== null && day.daily_budget_limit !== undefined)) {
      const budgets = document.createElement("p");
      budgets.textContent = "Орієнтовний розподіл загального бюджету за днями: "
        + plan.days.map((day, index) =>
          `день ${index + 1} — ${formatAmount(Number(day.daily_budget_limit))} ${plan.currency}`
        ).join("; ")
        + ". Це частки бюджету, а не фактичні ціни.";
      detailsContent.append(budgets);
      hasDetails = true;
    }

    if (plan.live_info?.city_summary) {
      const summary = plan.live_info.city_summary;
      const banner = document.createElement("section");
      banner.className = "city-guide-banner";
      banner.setAttribute("aria-label", "Довідка про напрямок");
      if (summary.image_url && summary.image_url.startsWith("https://")) {
        const img = document.createElement("img");
        img.className = "city-guide-thumb";
        img.src = summary.image_url;
        img.alt = summary.title;
        img.loading = "lazy";
        banner.append(img);
      }
      const body = document.createElement("div");
      body.className = "city-guide-copy";
      const titleEl = document.createElement("h3");
      titleEl.textContent = summary.title;
      const textEl = document.createElement("p");
      textEl.textContent = summary.extract;
      body.append(titleEl, textEl);
      if (summary.page_url && summary.page_url.startsWith("https://")) {
        const wikiLink = document.createElement("a");
        wikiLink.className = "text-link";
        wikiLink.href = summary.page_url;
        wikiLink.target = "_blank";
        wikiLink.rel = "noopener noreferrer";
        wikiLink.textContent = "Читати у Wikipedia ↗";
        body.append(wikiLink);
      }
      banner.append(body);
      target.append(banner);
    }

    if (plan.live_info?.holidays?.length) {
      const holidayNotice = document.createElement("div");
      holidayNotice.className = "holiday-notice";
      holidayNotice.setAttribute("role", "note");
      const heading = document.createElement("strong");
      heading.textContent = "Державні свята у дати вашої поїздки:";
      const list = document.createElement("p");
      list.textContent = plan.live_info.holidays
        .map((h) => `${h.date} — ${h.local_name}`)
        .join(" · ")
        + ". Музеї та заклади можуть працювати за святковим графіком.";
      holidayNotice.append(heading, list);
      target.append(holidayNotice);
    }

    const updateMapForDay = renderInteractiveMap(plan, placesByName, target);

    const visitedStorageKey = `tripplanner:visited:${jobId}`;
    let visitedSet = new Set();
    try {
      const savedVisited = JSON.parse(localStorage.getItem(visitedStorageKey) || "[]");
      if (Array.isArray(savedVisited)) {
        visitedSet = new Set(savedVisited.filter((entry) => typeof entry === "string"));
      }
    } catch {
      visitedSet = new Set();
    }
    const totalActivities = plan.days.reduce(
      (sum, day) => sum + (Array.isArray(day.activities) ? day.activities.length : 0),
      0
    );
    const dayControlsBar = document.createElement("div");
    dayControlsBar.className = "day-controls-bar";
    const dayTabs = document.createElement("div");
    dayTabs.className = "day-tabs";
    dayTabs.setAttribute("role", "tablist");
    dayTabs.setAttribute("aria-label", "Фільтр днів маршруту");
    const visitedSummary = document.createElement("span");
    visitedSummary.className = "visited-summary";
    const updateVisitedSummary = () => {
      const doneCount = Array.from(visitedSet).length;
      visitedSummary.textContent = `Відвідано ${doneCount} з ${totalActivities} місць`;
    };
    updateVisitedSummary();

    const dayCards = [];
    const selectDayTab = (selectedKey) => {
      dayTabs.querySelectorAll(".day-tab").forEach((tab) => {
        const active = tab.dataset.dayTab === selectedKey;
        tab.setAttribute("aria-selected", String(active));
      });
      dayCards.forEach((card, index) => {
        card.hidden = selectedKey !== "all" && selectedKey !== String(index);
      });
      updateMapForDay(selectedKey);
    };

    if (plan.days.length > 1) {
      const allTab = document.createElement("button");
      allTab.type = "button";
      allTab.className = "day-tab";
      allTab.role = "tab";
      allTab.dataset.dayTab = "all";
      allTab.setAttribute("aria-selected", "true");
      allTab.textContent = "Усі дні";
      allTab.addEventListener("click", () => selectDayTab("all"));
      dayTabs.append(allTab);
      plan.days.forEach((_, idx) => {
        const tab = document.createElement("button");
        tab.type = "button";
        tab.className = "day-tab";
        tab.role = "tab";
        tab.dataset.dayTab = String(idx);
        tab.setAttribute("aria-selected", "false");
        tab.textContent = `День ${idx + 1}`;
        tab.addEventListener("click", () => selectDayTab(String(idx)));
        dayTabs.append(tab);
      });
      dayControlsBar.append(dayTabs);
    }
    dayControlsBar.append(visitedSummary);
    target.append(dayControlsBar);

    for (const [dayIndex, day] of plan.days.entries()) {
      const article = document.createElement("article");
      article.className = "result-day";
      dayCards.push(article);
      const dayHeading = document.createElement("div");
      dayHeading.className = "result-day-heading";
      const dayNumber = document.createElement("span");
      dayNumber.className = "result-day-number";
      dayNumber.textContent = `День ${dayIndex + 1}`;
      const heading = document.createElement("h3");
      heading.textContent = new Intl.DateTimeFormat("uk-UA", {
        weekday: "long",
        day: "numeric",
        month: "long",
        timeZone: "UTC"
      }).format(new Date(`${day.date}T00:00:00Z`));
      dayHeading.append(dayNumber, heading);
      const weather = weatherByDate.get(day.date);
      const weatherLine = document.createElement("p");
      weatherLine.className = "day-weather";
      if (weather) {
        weatherLine.append(createWeatherIcon(weather.weather_code));
        const condition = weatherDescription(weather.weather_code);
        const temperature = weather.temperature_min !== null && weather.temperature_max !== null
          ? `${weather.temperature_min}–${weather.temperature_max} °C`
          : "температура уточнюється";
        const rain = weather.precipitation_probability !== null
          ? ` · опади ${weather.precipitation_probability}%`
          : "";
        const astro = weather.sunrise && weather.sunset
          ? ` · ${weather.sunrise}–${weather.sunset}`
          : "";
        const uv = weather.uv_index_max !== null && weather.uv_index_max !== undefined
          ? ` · UV ${weather.uv_index_max}`
          : "";
        weatherLine.append(document.createTextNode(`${condition} · ${temperature}${rain}${astro}${uv}`));
      } else {
        weatherLine.textContent = "Прогноз на цей день поки недоступний";
      }
      dayHeading.append(weatherLine);
      if (day.daily_budget_limit !== null && day.daily_budget_limit !== undefined) {
        const budgetLimit = document.createElement("span");
        budgetLimit.className = "day-budget-limit";
        budgetLimit.textContent = `Ліміт на день · ${formatAmount(Number(day.daily_budget_limit))} ${plan.currency}`;
        dayHeading.append(budgetLimit);
      }
      const routeLink = document.createElement("a");
      routeLink.className = "day-route-link";
      routeLink.href = directionsUrl(day, plan.destination, placesByName);
      routeLink.target = "_blank";
      routeLink.rel = "noopener noreferrer";
      routeLink.textContent = "Побудувати піший маршрут ↗";
      dayHeading.append(routeLink);
      const list = document.createElement("ol");
      list.className = "result-activities";
      for (const [activityIndex, activity] of day.activities.entries()) {
        const item = document.createElement("li");
        const visitKey = `${day.date}:${activityIndex}`;
        if (visitedSet.has(visitKey)) item.classList.add("is-visited");
        const itemHeader = document.createElement("div");
        itemHeader.className = "activity-item-header";
        const metadata = document.createElement("div");
        metadata.className = "activity-tags";
        const timeBlockLabels = {
          morning: "Ранок",
          midday: "Середина дня",
          afternoon: "Після обіду",
          evening: "Вечір",
          flexible: "Час не задано"
        };
        const timeTag = document.createElement("span");
        timeTag.className = "activity-tag";
        timeTag.dataset.timeBlock = activity.time_block || "flexible";
        timeTag.textContent = timeBlockLabels[activity.time_block] || "Час не задано";
        metadata.append(timeTag);
        const categoryLabels = {
          architecture: "Архітектура",
          district: "Район",
          food: "Їжа",
          historic: "Історія",
          museum: "Музей",
          park: "Парк"
        };
        const category = categoryLabels[categoriesByPlace.get(placeName(activity))];
        if (category) {
          const categoryTag = document.createElement("span");
          categoryTag.className = "activity-tag secondary";
          categoryTag.textContent = category;
          metadata.append(categoryTag);
        }
        const visitedLabel = document.createElement("label");
        visitedLabel.className = "activity-visited-toggle";
        const visitedCheckbox = document.createElement("input");
        visitedCheckbox.type = "checkbox";
        visitedCheckbox.checked = visitedSet.has(visitKey);
        visitedCheckbox.addEventListener("change", () => {
          if (visitedCheckbox.checked) visitedSet.add(visitKey);
          else visitedSet.delete(visitKey);
          item.classList.toggle("is-visited", visitedCheckbox.checked);
          updateVisitedSummary();
          try {
            localStorage.setItem(visitedStorageKey, JSON.stringify(Array.from(visitedSet)));
          } catch {
            // Ignore storage quota errors
          }
        });
        const visitedText = document.createElement("span");
        visitedText.textContent = "Відвідано";
        visitedLabel.append(visitedCheckbox, visitedText);
        itemHeader.append(metadata, visitedLabel);
        const {searchName, translationUk} = resolvePlaceNames(activity, placesByName);
        const placeHeading = document.createElement("div");
        placeHeading.className = "activity-place-heading";
        const place = document.createElement("strong");
        place.textContent = searchName;
        placeHeading.append(place);
        if (translationUk) {
          const translation = document.createElement("span");
          translation.className = "activity-place-translation";
          translation.textContent = translationUk;
          placeHeading.append(translation);
        }
        const map = document.createElement("a");
        map.href = `https://www.openstreetmap.org/search?query=${encodeURIComponent(
          `${searchName} ${plan.destination}`
        )}`;
        map.target = "_blank";
        map.rel = "noopener noreferrer";
        map.textContent = "Знайти на мапі ↗";
        item.append(itemHeader, placeHeading);
        if (typeof activity !== "string") {
          const action = document.createElement("p");
          action.textContent = activity.action;
          const rationale = document.createElement("p");
          rationale.textContent = activity.why_it_fits;
          const logistics = document.createElement("p");
          logistics.textContent = activity.logistics;
          item.append(action, rationale, logistics);
        }
        item.append(map);
        list.append(item);
      }
      article.append(dayHeading, list);
      target.append(article);
    }
    if (hasDetails) {
      details.append(detailsSummary, detailsContent);
      target.append(details);
    }

    renderPackingChecklist(plan, jobId, target);
    renderTripAssistant(plan, jobId, target, { apiFetch, requireLogin });

    const newPlan = document.createElement("a");
    newPlan.className = "button secondary small";
    newPlan.href = "/new";
    newPlan.dataset.nav = "";
    newPlan.textContent = "Створити новий маршрут";
    target.append(newPlan);
  }

  return { displayPlan };
}
