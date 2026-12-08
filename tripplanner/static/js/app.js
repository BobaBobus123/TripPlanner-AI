import {
  pageTitles,
  planningModeLabel,
  quickIdeaPresets,
} from "./modules/constants.js";
import { initUserGuidanceAndConveniences } from "./modules/guidance.js";
import { createPlanTools } from "./modules/plan_editor.js";
import { createPlanRenderer } from "./modules/plan_view.js";
import { createAuthController } from "./modules/auth.js";
import { createTripsController } from "./modules/trips.js";
import { createWizardController } from "./modules/wizard.js";

const form = document.querySelector("#plan-form");
const status = document.querySelector("#status");
const serviceBar = document.querySelector("#service-bar");
const serviceState = document.querySelector("#service-state");
const shell = document.querySelector("#site-shell");
const themeToggle = document.querySelector("#theme-toggle");
const themeIcon = document.querySelector("#theme-icon");
const themeLabel = document.querySelector("#theme-label");
const themeStatus = document.querySelector("#theme-status");
const panels = [...document.querySelectorAll(".step-panel")];
const stepMarkers = [...document.querySelectorAll(".steps li")];
const fields = {
  destination: document.querySelector("#destination"),
  origin: document.querySelector("#origin"),
  start_date: document.querySelector("#start-date"),
  end_date: document.querySelector("#end-date"),
  budget: document.querySelector("#budget"),
  currency: document.querySelector("#currency"),
  traveler_count: document.querySelector("#travelers"),
  interests: document.querySelector("#interests"),
  constraints: document.querySelector("#constraints"),
  travel_style: document.querySelector("#travel-style"),
  accommodation_type: document.querySelector("#accommodation-type")
};
const budgetSummary = document.querySelector("#budget-summary");
const dateHelp = document.querySelector("#date-help");
const previewDestination = document.querySelector("#preview-destination");
const previewOrigin = document.querySelector("#preview-origin");
const previewDates = document.querySelector("#preview-dates");
const previewDuration = document.querySelector("#preview-duration");
const previewBudget = document.querySelector("#preview-budget");
const preferenceChipStatus = document.querySelector("#preference-chip-status");
const rememberSettings = document.querySelector("#remember-settings");
const rememberStatus = document.querySelector("#remember-status");
const planSettingsStorageKey = "tripplanner:plan-settings:v1";
let savedThemePreference = null;
try {
  const theme = localStorage.getItem("tripplanner:theme");
  if (theme === "light" || theme === "dark") savedThemePreference = theme;
} catch {
  savedThemePreference = null;
}

function applyTheme(theme, persist = false) {
  const nextTheme = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = nextTheme;
  const isDark = nextTheme === "dark";
  themeToggle.setAttribute("aria-pressed", String(isDark));
  themeToggle.setAttribute("aria-label", isDark ? "Увімкнути світлу тему" : "Увімкнути темну тему");
  themeToggle.title = isDark ? "Перемкнути на світлу тему" : "Перемкнути на темну тему";
  themeIcon.textContent = isDark ? "☀" : "☾";
  themeLabel.textContent = isDark ? "Світла тема" : "Темна тема";
  if (persist) {
    try {
      localStorage.setItem("tripplanner:theme", nextTheme);
      savedThemePreference = nextTheme;
      themeStatus.textContent = "Вибір теми збережено.";
    } catch {
      themeStatus.textContent = "Тему змінено, але браузер не дозволив зберегти вибір.";
    }
  } else {
    themeStatus.textContent = "";
  }
}

themeToggle.addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
});
applyTheme(document.documentElement.dataset.theme || "light");
const systemThemePreference = window.matchMedia("(prefers-color-scheme: dark)");
systemThemePreference.addEventListener("change", (event) => {
  if (!savedThemePreference) applyTheme(event.matches ? "dark" : "light");
});

const localToday = new Date();
localToday.setMinutes(localToday.getMinutes() - localToday.getTimezoneOffset());
const today = localToday.toISOString().slice(0, 10);
fields.start_date.min = today;
fields.end_date.min = today;
document.querySelectorAll("[data-destination]").forEach((button) => {
  button.addEventListener("click", () => {
    fields.destination.value = button.dataset.destination;
    fields.destination.dispatchEvent(new Event("input", {bubbles: true}));
    fields.destination.focus();
  });
});
const state = {
  currentStep: 1,
  pendingSubmission: null,
  currentUser: null,
  csrfToken: "",
  verificationToken: "",
  passwordResetToken: "",
  authNotice: "",
  activeJobId: null,
  activeEventSource: null,
  statusPollTimer: null,
  tripJobs: [],
  pendingDeleteJobId: null,
  pendingPostLoginPath: null,
  lastSavedPlanNotice: null,
  planningModeState: {
    mode: "mock",
    default_mode: "mock",
    uses_global_default: true,
    available_modes: ["mock"],
    is_admin: false,
    admin_configured: false,
    model: null,
  },
  googleMapsJobId: null,
  googleMapsLoaded: false,
};

const dom = {
  form,
  fields,
  panels,
  stepMarkers,
  shell,
  status,
  serviceBar,
  serviceState,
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
};

let displayPlan = () => {};
let loadGoogleMapsInfo = async () => {};

const {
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
} = createWizardController({
  state,
  dom,
  apiFetch,
  showToast,
  setStatus,
  today,
  planSettingsStorageKey,
});

const {
  showWorkspace,
  requireLogin,
  showAuthMessage,
  authenticate,
  registerAccount,
  verifyEmail,
  resendVerification,
  requestPasswordReset,
  confirmPasswordReset,
  restoreSession,
  performLogout,
} = createAuthController({
  state,
  dom,
  apiFetch,
  stopJobUpdates: () => stopJobUpdates(),
  renderRoute,
  navigateTo,
  loadTrips: () => loadTrips(),
  loadPlanningModeSettings: () => loadPlanningModeSettings(),
  restoreLastJob: () => restoreLastJob(),
  checkService,
});

const {
  renderTripsList,
  renderTripSkeletons,
  loadTrips,
  stopJobUpdates,
  renderJob,
  renderProgressState,
  pollJob,
  openJob,
  restoreLastJob,
} = createTripsController({
  state,
  apiFetch,
  requireLogin,
  renderRoute,
  navigateTo,
  getDisplayPlan: () => displayPlan,
  getLoadGoogleMapsInfo: () => loadGoogleMapsInfo,
});

document.querySelectorAll("[data-quick-idea]").forEach((button) => {
  button.addEventListener("click", async () => {
    const preset = quickIdeaPresets[button.dataset.quickIdea];
    if (!preset) return;
    await navigateTo("/new");
    applyTripPreset(preset, `Підставлено сценарій «${preset.destination}». Налаштуйте деталі під себе.`);
    showToast(`Заповнено сценарій: ${preset.destination}`);
  });
});

fields.start_date.addEventListener("change", updateDateRange);
fields.end_date.addEventListener("change", updateDateRange);
fields.budget.addEventListener("input", updateBudgetSummary);
fields.traveler_count.addEventListener("input", updateBudgetSummary);
fields.currency.addEventListener("change", updateBudgetSummary);
updateBudgetSummary();


function getIdempotencyKey(payload) {
  const fingerprint = JSON.stringify(payload);
  const isMatchingFingerprint = (candidate) =>
    candidate === fingerprint || ["mock", "ollama", "openai_compat"].some((providerMode) =>
      candidate === JSON.stringify({payload, provider_mode: providerMode})
    );
  if (state.pendingSubmission && isMatchingFingerprint(state.pendingSubmission.fingerprint)) {
    return state.pendingSubmission.key;
  }
  try {
    const saved = JSON.parse(sessionStorage.getItem("tripplanner:pendingSubmission") || "null");
    if (saved && isMatchingFingerprint(saved.fingerprint) && saved.key) {
      state.pendingSubmission = saved;
      return saved.key;
    }
  } catch {
    sessionStorage.removeItem("tripplanner:pendingSubmission");
  }
  state.pendingSubmission = {
    fingerprint,
    key: crypto.randomUUID()
  };
  sessionStorage.setItem("tripplanner:pendingSubmission", JSON.stringify(state.pendingSubmission));
  return state.pendingSubmission.key;
}

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.method && !["GET", "HEAD", "OPTIONS"].includes(options.method.toUpperCase())) {
    headers.set("X-CSRF-Token", state.csrfToken);
  }
  return fetch(url, {...options, headers, credentials: "same-origin"});
}

function showToast(message, isError = false) {
  const region = document.querySelector("#toast-region");
  if (!region || !message) return;
  const toast = document.createElement("div");
  toast.className = `toast${isError ? " error" : ""}`;
  toast.textContent = message;
  region.append(toast);
  window.setTimeout(() => {
    toast.classList.add("is-leaving");
    window.setTimeout(() => toast.remove(), 220);
  }, 3200);
}

function routeForPath(pathname) {
  if (pathname === "/login") return {page: "login"};
  if (pathname === "/register") return {page: "register"};
  if (pathname === "/forgot-password") return {page: "forgot-password"};
  if (pathname === "/reset-password") {
    return {
      page: "reset-password",
      token: new URLSearchParams(window.location.hash.slice(1)).get("token") || ""
    };
  }
  if (pathname === "/verify-email") {
    return {
      page: "verify",
      token: new URLSearchParams(window.location.hash.slice(1)).get("token") || ""
    };
  }
  if (pathname === "/" || pathname === "/dashboard") return {page: "dashboard"};
  if (pathname === "/trips") return {page: "trips"};
  if (pathname === "/account") return {page: "account"};
  if (pathname === "/new") return {page: "new"};
  const detail = pathname.match(/^\/trips\/([0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/i);
  return detail ? {page: "detail", jobId: detail[1]} : null;
}

function renderRoute() {
  let route = routeForPath(window.location.pathname);
  if (!route) {
    const path = state.currentUser ? "/dashboard" : "/login";
    window.history.replaceState(null, "", path);
    route = {page: state.currentUser ? "dashboard" : "login"};
  }
  const authPages = [
    "login",
    "register",
    "verify",
    "forgot-password",
    "reset-password"
  ];
  if (!state.currentUser && !authPages.includes(route.page)) {
    if (route.page !== "dashboard" && window.location.pathname !== "/") {
      state.pendingPostLoginPath = window.location.pathname;
    }
    window.history.replaceState(null, "", "/login");
    route = {page: "login"};
  } else if (state.currentUser && authPages.includes(route.page)) {
    window.history.replaceState(null, "", "/dashboard");
    route = {page: "dashboard"};
  }
  state.verificationToken = route.page === "verify" ? route.token : "";
  state.passwordResetToken = route.page === "reset-password" ? route.token : "";
  document.body.dataset.page = route.page;
  document.querySelector("#auth-card").hidden = Boolean(state.currentUser);
  document.querySelector("#workspace").hidden = !state.currentUser;
  document.querySelectorAll("[data-auth-view]").forEach((view) => {
    view.hidden = view.dataset.authView !== route.page;
  });
  const verificationLink = document.querySelector("#development-verification");
  if (route.page !== "verify") verificationLink.hidden = true;
  const passwordResetLink = document.querySelector("#development-password-reset");
  if (route.page !== "forgot-password") passwordResetLink.hidden = true;
  if (route.page === "verify" && !state.verificationToken) {
    document.querySelector("#verify-description").textContent =
      "Відкрийте посилання з листа або надішліть його повторно за формою нижче.";
    document.querySelector("#verify-button").hidden = true;
  } else if (route.page === "verify") {
    document.querySelector("#verify-description").textContent =
      "Посилання знайдено. Натисніть кнопку, щоб підтвердити адресу.";
    document.querySelector("#verify-button").hidden = false;
  }
  if (route.page === "reset-password" && !state.passwordResetToken) {
    document.querySelector("#reset-password-description").textContent =
      "У посиланні немає токена. Запросіть нове посилання для відновлення.";
  }
  document.querySelectorAll("[data-view]").forEach((view) => {
    view.hidden = view.dataset.view !== route.page;
  });
  const [eyebrow, title] = pageTitles[route.page];
  document.querySelector("#page-eyebrow").textContent = eyebrow;
  document.querySelector("#page-title").textContent = title;
  document.title = `${title} — TripPlanner AI`;
  if (route.page === "new") {
    status.hidden = true;
    status.classList.remove("error");
    clearFieldErrors();
    showStep(1, false);
    document.querySelector("#new-trip-title").focus();
  }
  document.querySelectorAll("[data-page-link]").forEach((link) => {
    const current = link.dataset.pageLink === route.page
      || (route.page === "detail" && link.dataset.pageLink === "trips");
    if (current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  return route;
}

async function navigateTo(path, replace = false) {
  if (replace) window.history.replaceState(null, "", path);
  else window.history.pushState(null, "", path);
  const route = renderRoute();
  if (route.page === "detail") {
    await openJob(route.jobId);
  } else {
    stopJobUpdates();
    if (route.page === "dashboard" || route.page === "trips") await loadTrips();
    if (route.page === "new" || route.page === "account") await loadPlanningModeSettings();
  }
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-nav]");
  if (!link || event.defaultPrevented || event.button !== 0
    || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const target = new URL(link.href, window.location.href);
  if (target.origin !== window.location.origin) return;
  const route = routeForPath(target.pathname);
  if (!route) return;
  event.preventDefault();
  navigateTo(`${target.pathname}${target.search}${target.hash}`);
});

window.addEventListener("popstate", async () => {
  const route = renderRoute();
  if (route.page === "detail") await openJob(route.jobId);
  else {
    stopJobUpdates();
    if (route.page === "dashboard" || route.page === "trips") await loadTrips();
  }
});

function setStatus(message, isError = false) {
  status.hidden = false;
  status.classList.toggle("error", isError);
  status.textContent = message;
}

document.querySelectorAll("[data-next]").forEach((button) => {
  button.addEventListener("click", () => {
    if (state.currentStep === 1) {
      if (validateStepOne()) showStep(2);
      else showInvalidField(panels[0]);
    } else if (state.currentStep === 2) {
      if (validateStepTwo()) showStep(3);
      else showInvalidField(panels[1]);
    }
  });
});
document.querySelectorAll("[data-back]").forEach((button) => {
  button.addEventListener("click", () => showStep(state.currentStep - 1));
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!validateStepOne()) {
    showStep(1);
    showInvalidField(panels[0]);
    return;
  }
  if (!validateStepTwo()) {
    showStep(2);
    showInvalidField(panels[1]);
    return;
  }
  clearFieldErrors();
  const createButton = document.querySelector(".create-button");
  createButton.disabled = true;
  const payload = requestPayload();
  setStatus("Надсилаємо запит до черги…");
  try {
    const response = await apiFetch("/api/v1/jobs", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": getIdempotencyKey(payload)
      },
      body: JSON.stringify(payload)
    });
    const body = await response.json();
    if (!response.ok) {
      const error = body.error || {};
      const requestInfo = error.request_id ? ` Номер запиту: ${error.request_id}.` : "";
      if (response.status === 401) {
        requireLogin("Сеанс завершився. Увійдіть знову.");
        return;
      }
      if (response.status === 422 && Array.isArray(error.fields)) {
        showServerFieldErrors(error.fields);
        setStatus(`Сервер відхилив введені дані. Перевірте позначені поля.${requestInfo}`, true);
      } else if (error.retryable) {
        const retryAfter = Number(response.headers.get("Retry-After") || error.retry_after || 0);
        setStatus(`Тимчасова помилка. ${retryAfter > 0 ? `Спробуйте через ${retryAfter} с.` : "Спробуйте ще раз."}${requestInfo}`, true);
      } else {
        if (error.code === "idempotency_conflict") {
          state.pendingSubmission = null;
          sessionStorage.removeItem("tripplanner:pendingSubmission");
        }
        const errorMessages = {
          rate_limited: "Забагато запитів. Спробуйте пізніше.",
          daily_budget_exceeded: "Денний ліміт витрат на AI вичерпано.",
          provider_unavailable: "Сервіс планування тимчасово недоступний.",
          provider_timeout: "Час очікування відповіді сервісу вичерпано.",
          invalid_output: "Сервіс планування повернув некоректний результат.",
          idempotency_conflict: "Ключ запиту вже використано з іншими даними. Натисніть «Створити план» ще раз.",
          not_found: "План не знайдено.",
          unauthorized: "Сеанс завершився. Увійдіть знову.",
          internal: "Сталася неочікувана помилка."
        };
        setStatus(`${errorMessages[error.code] || "Не вдалося створити план."}${requestInfo}`, true);
      }
      return;
    }
    sessionStorage.removeItem("tripplanner:pendingSubmission");
    state.pendingSubmission = null;
    setStatus(body.created
      ? "Запит прийнято. Відкриваємо сторінку подорожі."
      : "Цей запит уже обробляється або виконаний. Відновлюємо його стан.");
    await navigateTo(`/trips/${encodeURIComponent(body.job.id)}`);
  } catch {
    const reachable = await checkService();
    if (reachable) {
      setStatus("Сервер відповідає, але передавання запиту перервалося. Перевірте «Мої подорожі» перед повтором; однаковий запит не створить дублікат.", true);
    } else {
      setStatus(`Сервер за адресою ${window.location.origin} не відповідає. Запустіть застосунок і повторіть спробу.`, true);
    }
  } finally {
    createButton.disabled = false;
  }
});

document.querySelector("#login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  authenticate();
});
document.querySelector("#register-form").addEventListener("submit", (event) => {
  event.preventDefault();
  registerAccount();
});
document.querySelector("#register-password-confirm").addEventListener("input", (event) => {
  event.target.setCustomValidity(
    event.target.value === document.querySelector("#register-password").value
      ? ""
      : "Паролі не збігаються."
  );
});
document.querySelector("#verify-button").addEventListener("click", verifyEmail);
document.querySelector("#resend-form").addEventListener("submit", resendVerification);
document.querySelector("#password-reset-request-form").addEventListener("submit", requestPasswordReset);
document.querySelector("#password-reset-confirm-form").addEventListener("submit", confirmPasswordReset);
document.querySelector("#trip-search").addEventListener("input", renderTripsList);
document.querySelector("#trip-status-filter").addEventListener("change", renderTripsList);
function renderPlanningModeUI(statusMessage = "", isError = false) {
  const availableModes = Array.isArray(state.planningModeState.available_modes)
    ? state.planningModeState.available_modes
    : ["mock"];
  const currentMode = state.planningModeState.mode || "mock";
  document.querySelectorAll("[data-planning-mode]").forEach((button) => {
    const mode = button.dataset.planningMode;
    const isAvailable = availableModes.includes(mode);
    const isSelected = currentMode === mode;
    button.disabled = !isAvailable;
    button.setAttribute("aria-checked", String(isSelected));
    const tag = button.querySelector("[data-mode-tag]");
    if (tag) {
      tag.textContent = isSelected
        ? "Обрано"
        : isAvailable
          ? "Доступно"
          : "Не підключено";
    }
  });
  const badge = document.querySelector("#planning-mode-badge");
  if (badge) {
    badge.dataset.status = "completed";
    badge.textContent = planningModeLabel(currentMode);
  }
  const previewMode = document.querySelector("#preview-planning-mode");
  if (previewMode) {
    const modelSuffix = state.planningModeState.model ? ` · ${state.planningModeState.model}` : "";
    previewMode.textContent = `Режим: ${planningModeLabel(currentMode)}${modelSuffix}`;
  }
  const defaultHint = availableModes.length <= 1
    ? "Зараз на сервері активний лише безкоштовний демо-довідник."
    : "Вибір застосовується до нових подорожей і зберігається у вашому обліковому записі.";
  const accountStatus = document.querySelector("#planning-mode-status");
  if (accountStatus) {
    accountStatus.textContent = statusMessage || defaultHint;
    accountStatus.classList.toggle("error", isError);
  }
  const inlineHint = document.querySelector("#new-planning-mode-hint");
  if (inlineHint) {
    inlineHint.textContent = statusMessage || defaultHint;
    inlineHint.classList.toggle("error", isError);
  }
  const adminBox = document.querySelector("#global-planning-mode-box");
  if (adminBox) adminBox.hidden = !state.planningModeState.is_admin;
}

async function loadPlanningModeSettings() {
  try {
    const response = await apiFetch("/api/v1/settings/account-provider");
    if (response.status === 401) {
      requireLogin("Сеанс завершився. Увійдіть знову.");
      return;
    }
    if (!response.ok) return;
    state.planningModeState = await response.json();
    renderPlanningModeUI();
    if (state.currentStep === 3) renderReview();
  } catch {
    renderPlanningModeUI("Не вдалося оновити доступні режими планування.", true);
  }
}

async function selectPlanningMode(mode) {
  if (!mode || mode === state.planningModeState.mode) return;
  const buttons = document.querySelectorAll("[data-planning-mode]");
  buttons.forEach((button) => { button.disabled = true; });
  renderPlanningModeUI(`Перемикаємо режим на «${planningModeLabel(mode)}»…`);
  try {
    const response = await apiFetch("/api/v1/settings/account-provider", {
      method: "PUT",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({mode})
    });
    if (response.status === 401) {
      requireLogin("Сеанс завершився. Увійдіть знову.");
      return;
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(body.error?.message || "Цей режим наразі недоступний на сервері.");
    }
    state.planningModeState = body;
    const switchedMessage = `Обрано режим «${planningModeLabel(state.planningModeState.mode)}».`;
    renderPlanningModeUI(switchedMessage);
    showToast(switchedMessage);
    if (state.currentStep === 3) renderReview();
  } catch (error) {
    renderPlanningModeUI(
      error instanceof Error ? error.message : "Не вдалося змінити режим планування.",
      true
    );
  }
}

document.querySelectorAll("[data-planning-mode-group]").forEach((group) => {
  group.addEventListener("click", (event) => {
    const button = event.target.closest("[data-planning-mode]");
    if (!button || button.disabled) return;
    void selectPlanningMode(button.dataset.planningMode);
  });
});

document.querySelector("#apply-global-planning-mode").addEventListener("click", async () => {
  const button = document.querySelector("#apply-global-planning-mode");
  button.disabled = true;
  try {
    const response = await apiFetch("/api/v1/settings/provider", {
      method: "PUT",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({mode: state.planningModeState.mode})
    });
    if (response.status === 401) {
      requireLogin("Сеанс завершився. Увійдіть знову.");
      return;
    }
    if (!response.ok) throw new Error("Не вдалося оновити глобальний режим.");
    renderPlanningModeUI(`Режим «${planningModeLabel(state.planningModeState.mode)}» збережено як глобальний за замовчуванням.`);
  } catch (error) {
    renderPlanningModeUI(
      error instanceof Error ? error.message : "Не вдалося оновити глобальний режим.",
      true
    );
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#logout-button").addEventListener("click", performLogout);
document.querySelector("#account-logout-button").addEventListener("click", performLogout);
document.querySelector("#clear-saved-form-settings").addEventListener("click", () => {
  const settingsStatus = document.querySelector("#account-settings-status");
  settingsStatus.hidden = false;
  try {
    localStorage.removeItem(planSettingsStorageKey);
    rememberSettings.checked = false;
    rememberStatus.textContent = "За замовчуванням дані форми не зберігаються.";
    settingsStatus.textContent = "Збережені поля форми очищено з цього браузера.";
    showToast("Збережену форму очищено.");
  } catch {
    settingsStatus.textContent = "Браузер не дозволив очистити локальні налаштування.";
  }
});
const deleteAccountDialog = document.querySelector("#delete-account-dialog");
const deleteAccountForm = document.querySelector("#delete-account-form");
const deleteAccountStatus = document.querySelector("#delete-account-status");
document.querySelector("#delete-account-open").addEventListener("click", () => {
  deleteAccountForm.reset();
  deleteAccountStatus.textContent = "";
  deleteAccountStatus.classList.remove("error");
  deleteAccountDialog.showModal();
  document.querySelector("#delete-account-password").focus();
});
document.querySelector("#delete-account-cancel").addEventListener("click", () => {
  deleteAccountDialog.close();
});
deleteAccountForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = document.querySelector("#delete-account-submit");
  submitButton.disabled = true;
  deleteAccountStatus.textContent = "Перевіряємо пароль і видаляємо дані…";
  deleteAccountStatus.classList.remove("error");
  try {
    const response = await apiFetch("/api/v1/auth/account", {
      method: "DELETE",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        password: document.querySelector("#delete-account-password").value
      })
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const message = body.error?.code === "unauthorized"
        ? "Пароль не підтверджено. Перевірте його й спробуйте ще раз."
        : body.error?.message || "Не вдалося видалити акаунт. Спробуйте ще раз.";
      throw new Error(message);
    }
    localStorage.removeItem(planSettingsStorageKey);
    sessionStorage.removeItem("tripplanner:activeJobId");
    sessionStorage.removeItem("tripplanner:pendingSubmission");
    deleteAccountDialog.close();
    requireLogin("Обліковий запис і всі збережені подорожі безповоротно видалено.");
  } catch (error) {
    deleteAccountStatus.textContent = error instanceof Error
      ? error.message
      : "Не вдалося видалити акаунт. Перевірте з’єднання й повторіть спробу.";
    deleteAccountStatus.classList.add("error");
    submitButton.disabled = false;
  }
});
const deleteTripDialog = document.querySelector("#delete-trip-dialog");
const deleteTripForm = document.querySelector("#delete-trip-form");
const deleteTripStatus = document.querySelector("#delete-trip-status");
document.querySelector("#history-list").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-delete-job]");
  if (!button || button.disabled) return;
  const job = state.tripJobs.find((item) => item.id === button.dataset.deleteJob);
  if (!job) return;
  state.pendingDeleteJobId = job.id;
  deleteTripForm.reset();
  deleteTripStatus.textContent = "";
  deleteTripStatus.classList.remove("error");
  document.querySelector("#delete-trip-title").textContent =
    `Видалити маршрут «${job.destination || "Подорож"}»?`;
  deleteTripDialog.showModal();
});
document.querySelector("#delete-trip-cancel").addEventListener("click", () => {
  state.pendingDeleteJobId = null;
  deleteTripDialog.close();
});
deleteTripForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.pendingDeleteJobId) return;
  const submitButton = document.querySelector("#delete-trip-submit");
  submitButton.disabled = true;
  deleteTripStatus.textContent = "Видаляємо маршрут і його версії…";
  deleteTripStatus.classList.remove("error");
  try {
    const response = await apiFetch(
      `/api/v1/jobs/${encodeURIComponent(state.pendingDeleteJobId)}`,
      {method: "DELETE"}
    );
    if (response.status === 401) {
      requireLogin("Сеанс завершився. Увійдіть знову.");
      return;
    }
    if (response.status === 404) {
      state.pendingDeleteJobId = null;
      deleteTripDialog.close();
      await loadTrips();
      return;
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.error?.message || "Не вдалося видалити маршрут.");
    }
    state.pendingDeleteJobId = null;
    deleteTripDialog.close();
    showToast("Маршрут видалено.");
    await loadTrips();
  } catch (error) {
    deleteTripStatus.textContent = error instanceof Error
      ? error.message
      : "Не вдалося видалити маршрут. Перевірте з’єднання й повторіть спробу.";
    deleteTripStatus.classList.add("error");
  } finally {
    submitButton.disabled = false;
  }
});
document.querySelector("#cancel-job").addEventListener("click", async () => {
  if (!state.activeJobId) return;
  const button = document.querySelector("#cancel-job");
  button.disabled = true;
  try {
    const response = await apiFetch(`/api/v1/jobs/${encodeURIComponent(state.activeJobId)}/cancel`, {
      method: "POST"
    });
    if (!response.ok) throw new Error("Не вдалося скасувати завдання.");
    const job = (await response.json()).job;
    renderJob(job);
  } catch {
    button.disabled = false;
    document.querySelector("#job-message").textContent =
      "Не вдалося надіслати скасування. Перевірте з’єднання й повторіть спробу.";
  }
});

async function checkService() {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 3000);
  serviceBar.hidden = true;
  serviceState.textContent = "";
  delete serviceState.dataset.state;
  try {
    const response = await fetch("/health", {cache: "no-store", signal: controller.signal});
    if (!response.ok) throw new Error("Не вдалося перевірити доступність сервісу.");
    const health = await response.json();
    if (!health.checks?.ready) throw new Error("Сервіс ще не готовий.");
    if (!health.checks.ai_enabled) {
      serviceBar.hidden = false;
      serviceState.dataset.state = "error";
      serviceState.textContent = "Створення планів тимчасово вимкнено.";
      return false;
    }
    return true;
  } catch {
    serviceBar.hidden = false;
    serviceState.dataset.state = "error";
    serviceState.textContent = "Сервіс тимчасово недоступний. Спробуйте пізніше.";
    return false;
  } finally {
    window.clearTimeout(timeout);
  }
}


const { renderPlanEditor, loadPlanHistory, loadGoogleMapsInfo: _loadGoogleMapsInfo } = createPlanTools({
  apiFetch,
  requireLogin,
  pollJob,
  setLastSavedPlanNotice: (notice) => {
    state.lastSavedPlanNotice = notice;
  },
});

loadGoogleMapsInfo = _loadGoogleMapsInfo;

const { displayPlan: _displayPlan } = createPlanRenderer({
  apiFetch,
  requireLogin,
  showToast,
  navigateTo,
  renderPlanEditor,
  loadPlanHistory,
  consumeLastSavedPlanNotice: (jobId) => {
    if (state.lastSavedPlanNotice && state.lastSavedPlanNotice.jobId === jobId) {
      const notice = state.lastSavedPlanNotice;
      state.lastSavedPlanNotice = null;
      return notice;
    }
    return null;
  },
});

displayPlan = _displayPlan;

initUserGuidanceAndConveniences({
  getCurrentUser: () => state.currentUser,
  showToast,
  navigateTo,
});
checkService();
restoreSession();
