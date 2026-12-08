export const pageTitles = {
  login: ["ОБЛІКОВИЙ ЗАПИС", "Вхід"],
  register: ["ОБЛІКОВИЙ ЗАПИС", "Реєстрація"],
  verify: ["ПІДТВЕРДЖЕННЯ", "Перевірка пошти"],
  "forgot-password": ["ОБЛІКОВИЙ ЗАПИС", "Відновлення пароля"],
  "reset-password": ["ОБЛІКОВИЙ ЗАПИС", "Новий пароль"],
  dashboard: ["Ваш простір", "Огляд подорожей"],
  trips: ["ВАША ІСТОРІЯ", "Мої подорожі"],
  account: ["НАЛАШТУВАННЯ", "Акаунт і дані"],
  new: ["НОВА ПОДОРОЖ", "Створення плану"],
  detail: ["ПОДОРОЖ", "Деталі подорожі"]
};

export function formatAmount(value) {
  return new Intl.NumberFormat("uk-UA", {maximumFractionDigits: 2}).format(value);
}


export const quickIdeaPresets = {
  lviv: {
    destination: "Львів",
    origin: "Київ",
    offsetDays: 3,
    durationDays: 3,
    budget: 12000,
    currency: "UAH",
    travelers: 2,
    interests: ["Архітектура", "Місцеві ринки й кава", "Місцева кухня"],
    constraints: [],
    travelStyle: "balanced",
    accommodationType: "apartment"
  },
  carpathians: {
    destination: "Карпати",
    origin: "Львів",
    offsetDays: 4,
    durationDays: 5,
    budget: 18000,
    currency: "UAH",
    travelers: 2,
    interests: ["Природа"],
    constraints: ["Спокійний темп і перерви"],
    travelStyle: "balanced",
    accommodationType: "guesthouse"
  },
  prague: {
    destination: "Прага",
    origin: "Київ",
    offsetDays: 7,
    durationDays: 4,
    budget: 900,
    currency: "EUR",
    travelers: 2,
    interests: ["Архітектура", "Музеї та історія", "Місцева кухня"],
    constraints: [],
    travelStyle: "balanced",
    accommodationType: "hotel"
  }
};


export function statusLabel(status) {
  return ({
    queued: "У черзі",
    preparing: "Підготовка",
    generating: "Створюємо маршрут",
    validating: "Перевіряємо план",
    cancel_requested: "Скасовуємо",
    completed: "Готово",
    failed: "Помилка",
    cancelled: "Скасовано",
    interrupted: "Перервано"
  })[status] || status;
}


export function formattedTripDates(job) {
  if (job.start_date && job.end_date) {
    const start = new Date(`${job.start_date}T00:00:00`);
    const end = new Date(`${job.end_date}T00:00:00`);
    return `${start.toLocaleDateString("uk-UA")} — ${end.toLocaleDateString("uk-UA")}`;
  }
  return `Створено ${new Date(job.created_at).toLocaleDateString("uk-UA")}`;
}


export const sourceLabels = {
  main: "AI",
  mock: "Демо",
  fallback: "Резерв",
  cache: "Кеш",
  ollama: "Ollama",
  recorded: "Запис"
};


export function tripSnippet(job) {
  if (job.plan && Array.isArray(job.plan.days)) {
    const daysCount = job.plan.days.length;
    const placesCount = job.plan.days.reduce(
      (sum, day) => sum + (Array.isArray(day.activities) ? day.activities.length : 0),
      0
    );
    return `${daysCount} дн. · ${placesCount} місць`;
  }
  return job.status === "completed" ? "Маршрут готовий" : statusLabel(job.status);
}


export function tripCountLabel(count) {
  const remainder = count % 10;
  const lastTwoDigits = count % 100;
  const word = remainder === 1 && lastTwoDigits !== 11
    ? "подорож"
    : remainder >= 2 && remainder <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)
      ? "подорожі"
      : "подорожей";
  return `${count} ${word}`;
}


export function parseList(value) {
  return value.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
}


export function activityEditorText(activity) {
  if (typeof activity === "string") return activity;
  return [
    activity.place_name,
    activity.action,
    activity.why_it_fits,
    activity.logistics
  ].filter(Boolean).join(" — ");
}


export function planningModeLabel(mode) {
  return ({
    mock: "Демо-довідник",
    openai_compat: "Хмарний AI",
    ollama: "Локальна Ollama"
  })[mode] || mode;
}

