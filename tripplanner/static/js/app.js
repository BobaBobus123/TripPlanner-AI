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
      const pageTitles = {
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
      let currentStep = 1;
      let pendingSubmission = null;
      let currentUser = null;
      let csrfToken = "";
      let verificationToken = "";
      let passwordResetToken = "";
      let authNotice = "";
      let activeJobId = null;
      let activeEventSource = null;
      let statusPollTimer = null;
      let tripJobs = [];
      let pendingDeleteJobId = null;
      let pendingPostLoginPath = null;
      let lastSavedPlanNotice = null;
      let planningModeState = {
        mode: "mock",
        available_modes: ["mock"],
        is_admin: false,
        uses_global_default: true,
        model: null
      };
      const activeJobStatuses = new Set([
        "queued",
        "preparing",
        "generating",
        "validating",
        "cancel_requested"
      ]);
      let googleMapsJobId = null;
      let googleMapsLoaded = false;

      function getIdempotencyKey(payload) {
        const fingerprint = JSON.stringify(payload);
        const isMatchingFingerprint = (candidate) =>
          candidate === fingerprint || ["mock", "ollama", "openai_compat"].some((providerMode) =>
            candidate === JSON.stringify({payload, provider_mode: providerMode})
          );
        if (pendingSubmission && isMatchingFingerprint(pendingSubmission.fingerprint)) {
          return pendingSubmission.key;
        }
        try {
          const saved = JSON.parse(sessionStorage.getItem("tripplanner:pendingSubmission") || "null");
          if (saved && isMatchingFingerprint(saved.fingerprint) && saved.key) {
            pendingSubmission = saved;
            return saved.key;
          }
        } catch {
          sessionStorage.removeItem("tripplanner:pendingSubmission");
        }
        pendingSubmission = {
          fingerprint,
          key: crypto.randomUUID()
        };
        sessionStorage.setItem("tripplanner:pendingSubmission", JSON.stringify(pendingSubmission));
        return pendingSubmission.key;
      }

      async function apiFetch(url, options = {}) {
        const headers = new Headers(options.headers || {});
        if (options.method && !["GET", "HEAD", "OPTIONS"].includes(options.method.toUpperCase())) {
          headers.set("X-CSRF-Token", csrfToken);
        }
        return fetch(url, {...options, headers, credentials: "same-origin"});
      }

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

      function formatAmount(value) {
        return new Intl.NumberFormat("uk-UA", {maximumFractionDigits: 2}).format(value);
      }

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

      const quickIdeaPresets = {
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

      function showWorkspace(user) {
        currentUser = user;
        document.querySelector("#auth-card").hidden = true;
        document.querySelector("#workspace").hidden = false;
        shell.classList.add("is-authenticated");
        document.querySelector("#account-actions").hidden = false;
        document.querySelector("#account-email").textContent = user.email;
        document.querySelector("#account-page-email").textContent = user.email;
        document.querySelector("#avatar-initial").textContent = user.email.slice(0, 1).toUpperCase();
        document.querySelector("#login-password").value = "";
        document.querySelector("#register-password").value = "";
        document.querySelector("#register-password-confirm").value = "";
        renderRoute();
      }

      function requireLogin(message) {
        stopJobUpdates();
        currentUser = null;
        csrfToken = "";
        tripJobs = [];
        pendingDeleteJobId = null;
        activeJobId = null;
        pendingSubmission = null;
        lastSavedPlanNotice = null;
        planningModeState = {
          mode: "mock",
          available_modes: ["mock"],
          is_admin: false,
          uses_global_default: true,
          model: null
        };
        document.querySelector("#global-planning-mode-box").hidden = true;
        sessionStorage.removeItem("tripplanner:activeJobId");
        sessionStorage.removeItem("tripplanner:pendingSubmission");
        shell.classList.remove("is-authenticated");
        document.querySelector("#account-actions").hidden = true;
        document.querySelector("#account-email").textContent = "";
        document.querySelector("#account-page-email").textContent = "";
        document.querySelector("#dashboard-trip-list").replaceChildren();
        document.querySelector("#history-list").replaceChildren();
        document.querySelector("#job-result").replaceChildren();
        document.querySelector("#google-maps-info").replaceChildren();
        document.querySelector("#google-maps-info").hidden = true;
        document.querySelector("#workspace").hidden = true;
        document.querySelector("#auth-card").hidden = false;
        window.history.replaceState(null, "", "/login");
        renderRoute();
        showAuthMessage(message);
      }

      function showAuthMessage(message, isError = false) {
        const authStatus = document.querySelector("#auth-status");
        authStatus.hidden = false;
        authStatus.classList.toggle("error", isError);
        authStatus.textContent = message;
      }

      async function authenticate() {
        const authForm = document.querySelector("#login-form");
        if (!authForm.reportValidity()) return;
        const email = document.querySelector("#login-email").value.trim();
        const password = document.querySelector("#login-password").value;
        const buttons = authForm.querySelectorAll("button");
        buttons.forEach((button) => { button.disabled = true; });
        showAuthMessage("Входимо…");
        try {
          const response = await fetch("/api/v1/auth/login", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({email, password})
          });
          const body = await response.json();
          if (!response.ok) {
            const messages = {
              unauthorized: "Не вдалося увійти. Перевірте пошту й пароль.",
              email_not_verified: "Підтвердьте пошту за посиланням із листа. Якщо листа немає, перейдіть до перевірки пошти.",
              rate_limited: "Забагато спроб входу. Спробуйте пізніше."
            };
            const retryAfter = response.headers.get("Retry-After");
            const message = messages[body.error?.code] || body.error?.message || "Не вдалося виконати запит.";
            showAuthMessage(message + (retryAfter ? ` Спробуйте через ${retryAfter} с.` : ""), true);
            if (body.error?.code === "email_not_verified") {
              document.querySelector("#resend-email").value = email;
              navigateTo("/verify-email");
              showAuthMessage(message, true);
            }
            return;
          }
          csrfToken = body.csrf_token;
          const redirectPath = pendingPostLoginPath;
          pendingPostLoginPath = null;
          showWorkspace(body.user);
          document.querySelector("#auth-status").hidden = true;
          await Promise.all([loadTrips(), loadPlanningModeSettings()]);
          if (redirectPath) {
            await navigateTo(redirectPath, true);
          } else {
            await restoreLastJob();
          }
        } catch {
          await checkService();
          showAuthMessage(`Не вдалося виконати запит до ${window.location.origin}. Перевірте стан сервера вище.`, true);
        } finally {
          buttons.forEach((button) => { button.disabled = false; });
        }
      }

      async function registerAccount() {
        const registerForm = document.querySelector("#register-form");
        const password = document.querySelector("#register-password");
        const passwordConfirm = document.querySelector("#register-password-confirm");
        passwordConfirm.setCustomValidity(
          password.value === passwordConfirm.value ? "" : "Паролі не збігаються."
        );
        if (!registerForm.reportValidity()) return;
        const buttons = registerForm.querySelectorAll("button");
        buttons.forEach((button) => { button.disabled = true; });
        showAuthMessage("Створюємо обліковий запис…");
        try {
          const response = await fetch("/api/v1/auth/register", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({
              email: document.querySelector("#register-email").value.trim(),
              password: password.value
            })
          });
          const body = await response.json();
          if (!response.ok) {
            const retryAfter = response.headers.get("Retry-After");
            const message = body.error?.message || "Не вдалося створити обліковий запис.";
            showAuthMessage(message + (retryAfter ? ` Спробуйте через ${retryAfter} с.` : ""), true);
            return;
          }
          const email = document.querySelector("#register-email").value.trim();
          authNotice = body.message;
          await navigateTo("/login");
          document.querySelector("#login-email").value = email;
          showAuthMessage(body.message);
        } catch {
          showAuthMessage("Не вдалося надіслати запит. Перевірте з’єднання та спробуйте ще раз.", true);
        } finally {
          buttons.forEach((button) => { button.disabled = false; });
        }
      }

      async function verifyEmail() {
        if (!verificationToken) {
          showAuthMessage("У посиланні немає токена. Надішліть лист повторно.", true);
          return;
        }
        const button = document.querySelector("#verify-button");
        button.disabled = true;
        showAuthMessage("Перевіряємо посилання…");
        try {
          const response = await fetch("/api/v1/auth/verify-email", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({token: verificationToken})
          });
          const body = await response.json();
          if (!response.ok) {
            showAuthMessage(body.error?.message || "Не вдалося підтвердити пошту.", true);
            return;
          }
          authNotice = body.message;
          verificationToken = "";
          await navigateTo("/login");
          showAuthMessage(authNotice);
        } catch {
          showAuthMessage("Не вдалося перевірити посилання. Спробуйте ще раз.", true);
        } finally {
          button.disabled = false;
        }
      }

      async function resendVerification(event) {
        event.preventDefault();
        const resendForm = document.querySelector("#resend-form");
        if (!resendForm.reportValidity()) return;
        const button = resendForm.querySelector("button");
        button.disabled = true;
        showAuthMessage("Надсилаємо лист, якщо обліковий запис очікує підтвердження…");
        try {
          const response = await fetch("/api/v1/auth/resend-verification", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({email: document.querySelector("#resend-email").value.trim()})
          });
          const body = await response.json();
          if (!response.ok) {
            const retryAfter = response.headers.get("Retry-After");
            showAuthMessage(
              body.error?.message || "Не вдалося надіслати лист.",
              true
            );
            if (retryAfter) showAuthMessage(`Спробуйте через ${retryAfter} с.`, true);
            return;
          }
          showAuthMessage(body.message);
          if (body.verification_url) {
            const verificationUrl = new URL(body.verification_url, window.location.origin);
            if (verificationUrl.origin === window.location.origin) {
              const note = document.querySelector("#development-verification");
              note.replaceChildren();
              const link = document.createElement("a");
              link.className = "text-link verify-link";
              link.href = `${verificationUrl.pathname}${verificationUrl.search}${verificationUrl.hash}`;
              link.textContent = "Відкрити нове посилання для підтвердження";
              link.dataset.nav = "";
              note.append(link);
              note.hidden = false;
            }
          }
        } catch {
          showAuthMessage("Не вдалося надіслати запит. Перевірте з’єднання.", true);
        } finally {
          button.disabled = false;
        }
      }

      async function requestPasswordReset(event) {
        event.preventDefault();
        const resetForm = document.querySelector("#password-reset-request-form");
        if (!resetForm.reportValidity()) return;
        const button = resetForm.querySelector("button");
        const developmentNote = document.querySelector("#development-password-reset");
        button.disabled = true;
        developmentNote.hidden = true;
        showAuthMessage("Надсилаємо інструкцію, якщо обліковий запис існує…");
        try {
          const response = await fetch("/api/v1/auth/password-reset", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({
              email: document.querySelector("#password-reset-email").value.trim()
            })
          });
          const body = await response.json();
          if (!response.ok) {
            const retryAfter = response.headers.get("Retry-After");
            showAuthMessage(
              body.error?.message || "Не вдалося надіслати інструкцію.",
              true
            );
            if (retryAfter) showAuthMessage(`Спробуйте через ${retryAfter} с.`, true);
            return;
          }
          showAuthMessage(body.message);
          if (body.reset_url) {
            const resetUrl = new URL(body.reset_url, window.location.origin);
            if (resetUrl.origin === window.location.origin) {
              developmentNote.replaceChildren();
              const link = document.createElement("a");
              link.className = "text-link";
              link.href = `${resetUrl.pathname}${resetUrl.search}${resetUrl.hash}`;
              link.textContent = "Відкрити посилання для відновлення пароля";
              link.dataset.nav = "";
              developmentNote.append(link);
              developmentNote.hidden = false;
            }
          }
        } catch {
          showAuthMessage("Не вдалося надіслати запит. Перевірте з’єднання.", true);
        } finally {
          button.disabled = false;
        }
      }

      async function confirmPasswordReset(event) {
        event.preventDefault();
        const resetForm = document.querySelector("#password-reset-confirm-form");
        const password = document.querySelector("#new-password");
        const confirmation = document.querySelector("#new-password-confirm");
        confirmation.setCustomValidity(
          password.value === confirmation.value ? "" : "Паролі не збігаються."
        );
        if (!resetForm.reportValidity()) return;
        if (!passwordResetToken) {
          showAuthMessage("У посиланні немає токена. Запросіть нове посилання.", true);
          return;
        }
        const button = resetForm.querySelector("button");
        button.disabled = true;
        showAuthMessage("Зберігаємо новий пароль…");
        try {
          const response = await fetch("/api/v1/auth/password-reset/confirm", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            credentials: "same-origin",
            body: JSON.stringify({
              token: passwordResetToken,
              password: password.value
            })
          });
          const body = await response.json();
          if (!response.ok) {
            showAuthMessage(
              body.error?.message || "Посилання недійсне або застаріло.",
              true
            );
            return;
          }
          passwordResetToken = "";
          resetForm.reset();
          authNotice = body.message;
          await navigateTo("/login");
          showAuthMessage(authNotice);
        } catch {
          showAuthMessage("Не вдалося змінити пароль. Перевірте з’єднання та повторіть спробу.", true);
        } finally {
          button.disabled = false;
        }
      }

      async function restoreSession() {
        try {
          const response = await fetch("/api/v1/auth/me", {credentials: "same-origin"});
          if (!response.ok) {
            renderRoute();
            return;
          }
          const body = await response.json();
          csrfToken = body.csrf_token;
          showWorkspace(body.user);
          await Promise.all([loadTrips(), loadPlanningModeSettings()]);
          await restoreLastJob();
        } catch {
          showAuthMessage("Не вдалося перевірити обліковий запис. Оновіть сторінку.", true);
        }
      }

      function statusLabel(status) {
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
          const path = currentUser ? "/dashboard" : "/login";
          window.history.replaceState(null, "", path);
          route = {page: currentUser ? "dashboard" : "login"};
        }
        const authPages = [
          "login",
          "register",
          "verify",
          "forgot-password",
          "reset-password"
        ];
        if (!currentUser && !authPages.includes(route.page)) {
          if (route.page !== "dashboard" && window.location.pathname !== "/") {
            pendingPostLoginPath = window.location.pathname;
          }
          window.history.replaceState(null, "", "/login");
          route = {page: "login"};
        } else if (currentUser && authPages.includes(route.page)) {
          window.history.replaceState(null, "", "/dashboard");
          route = {page: "dashboard"};
        }
        verificationToken = route.page === "verify" ? route.token : "";
        passwordResetToken = route.page === "reset-password" ? route.token : "";
        document.body.dataset.page = route.page;
        document.querySelector("#auth-card").hidden = Boolean(currentUser);
        document.querySelector("#workspace").hidden = !currentUser;
        document.querySelectorAll("[data-auth-view]").forEach((view) => {
          view.hidden = view.dataset.authView !== route.page;
        });
        const verificationLink = document.querySelector("#development-verification");
        if (route.page !== "verify") verificationLink.hidden = true;
        const passwordResetLink = document.querySelector("#development-password-reset");
        if (route.page !== "forgot-password") passwordResetLink.hidden = true;
        if (route.page === "verify" && !verificationToken) {
          document.querySelector("#verify-description").textContent =
            "Відкрийте посилання з листа або надішліть його повторно за формою нижче.";
          document.querySelector("#verify-button").hidden = true;
        } else if (route.page === "verify") {
          document.querySelector("#verify-description").textContent =
            "Посилання знайдено. Натисніть кнопку, щоб підтвердити адресу.";
          document.querySelector("#verify-button").hidden = false;
        }
        if (route.page === "reset-password" && !passwordResetToken) {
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

      function formattedTripDates(job) {
        if (job.start_date && job.end_date) {
          const start = new Date(`${job.start_date}T00:00:00`);
          const end = new Date(`${job.end_date}T00:00:00`);
          return `${start.toLocaleDateString("uk-UA")} — ${end.toLocaleDateString("uk-UA")}`;
        }
        return `Створено ${new Date(job.created_at).toLocaleDateString("uk-UA")}`;
      }

      const sourceLabels = {
        main: "AI",
        mock: "Демо",
        fallback: "Резерв",
        cache: "Кеш",
        ollama: "Ollama",
        recorded: "Запис"
      };

      function createSourceBadge(source) {
        if (!sourceLabels[source]) return null;
        const sourceBadge = document.createElement("span");
        sourceBadge.className = "status-pill trip-origin-pill";
        sourceBadge.dataset.source = source;
        sourceBadge.title = `Джерело плану: ${source}`;
        sourceBadge.textContent = sourceLabels[source];
        return sourceBadge;
      }

      function createSvgIcon(paths, size = 18) {
        const svgNS = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(svgNS, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "1.9");
        svg.setAttribute("stroke-linecap", "round");
        svg.setAttribute("stroke-linejoin", "round");
        svg.setAttribute("width", String(size));
        svg.setAttribute("height", String(size));
        svg.setAttribute("aria-hidden", "true");
        for (const [tag, attrs] of paths) {
          const node = document.createElementNS(svgNS, tag);
          for (const [key, val] of Object.entries(attrs)) {
            node.setAttribute(key, String(val));
          }
          svg.append(node);
        }
        return svg;
      }

      function destinationTheme(destination = "") {
        const text = destination.toLocaleLowerCase("uk-UA");
        if (/карпат|говер|буков|альп|alps|tatr|татр|mountain|zakopane/.test(text)) return "mountains";
        if (/барсел|barcel|одес|odes|море|coast|nice|split|ніцц|лісабон|lisbon/.test(text)) return "coast";
        if (/праг|prague|крак|krak|віден|vienna|париж|paris|рим|rome|лондон|london/.test(text)) return "europe";
        return "old-town";
      }

      function createDestinationArtwork(destination) {
        const theme = destinationTheme(destination);
        const cover = document.createElement("div");
        cover.className = "trip-card-cover";
        cover.dataset.theme = theme;
        const iconPaths = {
          mountains: [
            ["path", {d: "m3 20 6-11 4 6 3-4 5 9H3Z"}],
            ["path", {d: "m9 9 2.2 3.5"}]
          ],
          coast: [
            ["circle", {cx: 12, cy: 8, r: 3}],
            ["path", {d: "M2 15c2-1.6 4-1.6 6 0s4 1.6 6 0 4-1.6 6 0"}],
            ["path", {d: "M2 19c2-1.6 4-1.6 6 0s4 1.6 6 0 4-1.6 6 0"}]
          ],
          europe: [
            ["path", {d: "M4 21h16"}],
            ["path", {d: "M6 21V11l6-7 6 7v10"}],
            ["path", {d: "M10 21v-5a2 2 0 1 1 4 0v5"}]
          ],
          "old-town": [
            ["path", {d: "M3 21h18"}],
            ["path", {d: "M5 21V9l4-3 4 3v12"}],
            ["path", {d: "M13 21V11l3-2 3 2v10"}]
          ]
        };
        cover.append(createSvgIcon(iconPaths[theme], 22));
        return cover;
      }

      function tripSnippet(job) {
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

      function createTripCard(job) {
        const card = document.createElement("article");
        card.className = "trip-card";
        const top = document.createElement("div");
        top.className = "trip-card-top";
        const artwork = createDestinationArtwork(job.destination || "");
        const badge = document.createElement("span");
        badge.className = "status-pill";
        badge.dataset.status = job.status;
        badge.textContent = statusLabel(job.status);
        top.append(artwork, badge);
        const sourceBadge = createSourceBadge(job.plan?.source);
        if (sourceBadge) top.append(sourceBadge);
        const heading = document.createElement("h3");
        heading.textContent = job.destination || "Подорож";
        const dates = document.createElement("p");
        dates.className = "trip-card-date";
        dates.textContent = formattedTripDates(job);
        const meta = document.createElement("p");
        meta.className = "trip-card-meta";
        meta.textContent = tripSnippet(job);
        const link = document.createElement("a");
        link.className = "button secondary small";
        link.href = `/trips/${encodeURIComponent(job.id)}`;
        link.dataset.nav = "";
        link.textContent = "Відкрити план →";
        card.append(top, heading, dates, meta, link);
        return card;
      }

      function createTripRow(job) {
        const row = document.createElement("article");
        row.className = "trip-row";
        const info = document.createElement("div");
        const heading = document.createElement("h3");
        heading.textContent = job.destination || "Подорож";
        const dates = document.createElement("p");
        dates.textContent = formattedTripDates(job);
        info.append(heading, dates);
        const badges = document.createElement("div");
        badges.className = "trip-row-badges";
        const badge = document.createElement("span");
        badge.className = "status-pill";
        badge.dataset.status = job.status;
        badge.textContent = statusLabel(job.status);
        badges.append(badge);
        const sourceBadge = createSourceBadge(job.plan?.source);
        if (sourceBadge) badges.append(sourceBadge);
        const link = document.createElement("a");
        link.className = "button secondary small";
        link.href = `/trips/${encodeURIComponent(job.id)}`;
        link.dataset.nav = "";
        link.textContent = "Відкрити";
        const actions = document.createElement("div");
        actions.className = "trip-row-actions";
        const deleteButton = document.createElement("button");
        deleteButton.type = "button";
        deleteButton.className = "button danger-button small";
        deleteButton.dataset.deleteJob = job.id;
        deleteButton.textContent = "Видалити";
        deleteButton.disabled = activeJobStatuses.has(job.status);
        deleteButton.title = deleteButton.disabled
          ? "Дочекайтеся завершення створення маршруту"
          : "Видалити маршрут і його версії";
        deleteButton.setAttribute(
          "aria-label",
          `Видалити маршрут «${job.destination || "Подорож"}»`
        );
        actions.append(link, deleteButton);
        row.append(info, badges, actions);
        return row;
      }

      function tripCountLabel(count) {
        const remainder = count % 10;
        const lastTwoDigits = count % 100;
        const word = remainder === 1 && lastTwoDigits !== 11
          ? "подорож"
          : remainder >= 2 && remainder <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)
            ? "подорожі"
            : "подорожей";
        return `${count} ${word}`;
      }

      function renderTripsList() {
        const list = document.querySelector("#history-list");
        const empty = document.querySelector("#trip-list-empty");
        const search = document.querySelector("#trip-search").value
          .trim()
          .toLocaleLowerCase("uk-UA");
        const status = document.querySelector("#trip-status-filter").value;
        const filtered = tripJobs.filter((job) => {
          const searchable = [
            job.destination,
            job.id,
            job.start_date,
            job.end_date
          ].filter(Boolean).join(" ").toLocaleLowerCase("uk-UA");
          return (!search || searchable.includes(search))
            && (!status || job.status === status);
        });
        const filtering = Boolean(search || status);
        document.querySelector("#trips-summary").textContent = filtering
          ? `${filtered.length} з ${tripJobs.length} подорожей`
          : tripCountLabel(tripJobs.length);
        list.replaceChildren();
        empty.hidden = false;
        if (filtered.length) {
          empty.hidden = true;
          filtered.forEach((job) => list.append(createTripRow(job)));
          return;
        }
        empty.textContent = filtering
          ? "За цим пошуком і фільтром подорожей не знайдено."
          : "Поки що подорожей немає. Скористайтеся кнопкою «Нова подорож», щоб створити перший маршрут.";
        if (filtering) {
          const reset = document.createElement("button");
          reset.type = "button";
          reset.className = "button secondary small";
          reset.textContent = "Скинути фільтри";
          reset.addEventListener("click", () => {
            document.querySelector("#trip-search").value = "";
            document.querySelector("#trip-status-filter").value = "";
            renderTripsList();
          });
          empty.append(" ", reset);
        }
      }

      function renderTripSkeletons(dashboardList, historyList) {
        if (!tripJobs.length && !dashboardList.children.length) {
          for (let i = 0; i < 3; i += 1) {
            const skel = document.createElement("div");
            skel.className = "skeleton-card";
            skel.setAttribute("aria-hidden", "true");
            dashboardList.append(skel);
          }
        }
        if (!tripJobs.length && !historyList.children.length) {
          for (let i = 0; i < 3; i += 1) {
            const skel = document.createElement("div");
            skel.className = "skeleton-row";
            skel.setAttribute("aria-hidden", "true");
            historyList.append(skel);
          }
        }
      }

      async function loadTrips() {
        const list = document.querySelector("#history-list");
        const dashboardList = document.querySelector("#dashboard-trip-list");
        const dashboardEmpty = document.querySelector("#dashboard-empty");
        renderTripSkeletons(dashboardList, list);
        try {
          const response = await apiFetch("/api/v1/jobs");
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (!response.ok) throw new Error("Не вдалося завантажити подорожі.");
          const body = await response.json();
          dashboardList.replaceChildren();
          const jobs = body.jobs;
          tripJobs = jobs;
          document.querySelector("#trip-count").textContent = String(jobs.length);
          const activeCount = jobs.filter((job) =>
            activeJobStatuses.has(job.status)
          ).length;
          document.querySelector("#active-count").textContent = String(activeCount);
          document.querySelector("#active-count-card").hidden = activeCount === 0;
          const lastTripCard = document.querySelector("#last-trip-card");
          const lastTripDestination = document.querySelector("#last-trip-destination");
          lastTripDestination.textContent = jobs.length
            ? jobs[0].destination || "Подорож"
            : "Ще не обрано";
          lastTripCard.href = jobs.length
            ? `/trips/${encodeURIComponent(jobs[0].id)}`
            : "/trips";
          lastTripCard.setAttribute(
            "aria-label",
            jobs.length
              ? `Відкрити останню подорож: ${jobs[0].destination || "Подорож"}`
              : "Переглянути подорожі"
          );
          renderTripsList();
          dashboardEmpty.hidden = jobs.length !== 0;
          jobs.slice(0, 3).forEach((job) => dashboardList.append(createTripCard(job)));
        } catch {
          const message = document.createElement("p");
          message.className = "notice error";
          message.textContent = "Не вдалося завантажити подорожі. Перевірте з’єднання та спробуйте оновити сторінку.";
          tripJobs = [];
          list.replaceChildren(message.cloneNode(true));
          dashboardList.replaceChildren(message);
          document.querySelector("#trip-list-empty").hidden = true;
          dashboardEmpty.hidden = true;
          document.querySelector("#trips-summary").textContent = "Не вдалося завантажити список.";
        }
      }

      function stopJobUpdates() {
        if (activeEventSource) activeEventSource.close();
        activeEventSource = null;
        if (statusPollTimer) clearInterval(statusPollTimer);
        statusPollTimer = null;
      }

      function renderJob(job) {
        const panel = document.querySelector("#job-progress");
        activeJobId = job.id;
        panel.hidden = false;
        panel.dataset.state = job.status;
        document.querySelector("#detail-title").textContent = job.destination || "Подорож";
        document.querySelector("#detail-dates").textContent = formattedTripDates(job);
        document.querySelector("#progress-title").textContent =
          job.status === "completed" ? "Ваш план" : "Створюємо маршрут";
        const statusPill = document.querySelector("#detail-status");
        statusPill.dataset.status = job.status;
        statusPill.textContent = statusLabel(job.status);
        document.querySelector("#job-message").textContent = job.message;
        renderProgressState(job.status);
        const terminal = ["completed", "failed", "cancelled", "interrupted"].includes(job.status);
        document.querySelector("#job-progress-bar").hidden = terminal;
        const cancelButton = document.querySelector("#cancel-job");
        cancelButton.hidden = terminal;
        cancelButton.disabled = job.status === "cancel_requested";
        const target = document.querySelector("#job-result");
        const googleMapsPanel = document.querySelector("#google-maps-info");
        if (googleMapsJobId !== job.id) {
          googleMapsJobId = job.id;
          googleMapsLoaded = false;
          googleMapsPanel.replaceChildren();
          googleMapsPanel.hidden = true;
        }
        target.replaceChildren();
        if (job.status === "completed" && job.plan) {
          displayPlan(job.plan, target, job.id);
          if (!googleMapsLoaded) {
            googleMapsLoaded = true;
            void loadGoogleMapsInfo(job.id, googleMapsPanel);
          }
        }
        if (job.status === "interrupted") {
          const note = document.createElement("p");
          note.className = "notice error";
          note.textContent = "Задача перервалася під час обробки. Створіть новий запит, щоб повторити її.";
          target.append(note);
        }
        if (terminal) {
          stopJobUpdates();
          sessionStorage.removeItem("tripplanner:activeJobId");
          loadTrips();
        }
      }

      function renderProgressState(status) {
        const stages = ["queued", "preparing", "generating", "validating", "completed"];
        const currentIndex = stages.indexOf(status);
        document.querySelectorAll("#progress-steps [data-stage]").forEach((item, index) => {
          item.removeAttribute("data-step-state");
          if (currentIndex >= 0 && index < currentIndex) item.dataset.stepState = "done";
          if (currentIndex >= 0 && index === currentIndex) item.dataset.stepState = "current";
        });
      }

      async function pollJob(jobId) {
        try {
          const response = await apiFetch(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
          if (response.status === 401) {
            stopJobUpdates();
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (response.status === 404) {
            stopJobUpdates();
            sessionStorage.removeItem("tripplanner:activeJobId");
            const panel = document.querySelector("#job-progress");
            panel.hidden = false;
            panel.dataset.state = "interrupted";
            document.querySelector("#detail-title").textContent = "Подорож недоступна";
            document.querySelector("#detail-dates").textContent = "";
            const statusPill = document.querySelector("#detail-status");
            statusPill.dataset.status = "interrupted";
            statusPill.textContent = "Не знайдено";
            document.querySelector("#job-message").textContent =
              "Не знайшли цю подорож. Можливо, її було видалено або посилання застаріло.";
            document.querySelector("#job-progress-bar").hidden = true;
            document.querySelector("#cancel-job").hidden = true;
            renderProgressState("interrupted");
            return null;
          }
          if (!response.ok) throw new Error("Не вдалося отримати стан подорожі.");
          const job = (await response.json()).job;
          renderJob(job);
          return job;
        } catch {
          document.querySelector("#job-message").textContent =
            "Не вдалося оновити стан. Перевірте з’єднання — повторна перевірка триває.";
          return null;
        }
      }

      async function openJob(jobId, initialJob = null) {
        stopJobUpdates();
        activeJobId = jobId;
        sessionStorage.setItem("tripplanner:activeJobId", jobId);
        const job = initialJob
          ? initialJob
          : await pollJob(jobId);
        if (initialJob && job) renderJob(job);
        if (!job) return false;
        if (["completed", "failed", "cancelled", "interrupted"].includes(job.status)) return true;
        const url = `/api/v1/jobs/${encodeURIComponent(jobId)}/events?after_id=${encodeURIComponent(job.latest_event_id)}`;
        activeEventSource = new EventSource(url);
        statusPollTimer = setInterval(() => { pollJob(jobId); }, 5000);
        activeEventSource.addEventListener("progress", async (event) => {
          const update = JSON.parse(event.data);
          document.querySelector("#job-message").textContent = update.message;
          const statusPill = document.querySelector("#detail-status");
          statusPill.dataset.status = update.status;
          statusPill.textContent = statusLabel(update.status);
          renderProgressState(update.status);
          const terminal = ["completed", "failed", "cancelled", "interrupted"].includes(update.status);
          document.querySelector("#job-progress-bar").hidden = terminal;
          document.querySelector("#cancel-job").hidden = terminal;
          document.querySelector("#cancel-job").disabled = update.status === "cancel_requested";
          if (["completed", "failed", "cancelled", "interrupted"].includes(update.status)) {
            await pollJob(jobId);
          } else {
            const progressPanel = document.querySelector("#job-progress");
            progressPanel.dataset.state = update.status;
          }
        });
        activeEventSource.onerror = () => {
          document.querySelector("#job-message").textContent =
            "З’єднання перервано. Відновлюємо його та перевіряємо стан задачі…";
        };
        return true;
      }

      async function restoreLastJob() {
        let route = renderRoute();
        if (route.page === "detail") {
          await openJob(route.jobId);
          return;
        }
        const savedJobId = sessionStorage.getItem("tripplanner:activeJobId");
        let jobId = savedJobId;
        if (jobId) {
          const savedJob = await pollJob(jobId);
          if (!savedJob || ["completed", "failed", "cancelled", "interrupted"].includes(savedJob.status)) {
            jobId = null;
          }
        }
        if (!jobId) {
          try {
            const response = await apiFetch("/api/v1/jobs");
            if (!response.ok) return;
            const body = await response.json();
            const active = body.jobs.find((job) =>
              activeJobStatuses.has(job.status)
            );
            jobId = active?.id || null;
          } catch {
            return;
          }
        }
        if (jobId) {
          await navigateTo(`/trips/${encodeURIComponent(jobId)}`, true);
        }
      }

      function showStep(step, focusField = true) {
        currentStep = step;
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

      function parseList(value) {
        return value.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
      }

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
          ["Режим планування", planningModeLabel(planningModeState.mode)],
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

      function activityEditorText(activity) {
        if (typeof activity === "string") return activity;
        return [
          activity.place_name,
          activity.action,
          activity.why_it_fits,
          activity.logistics
        ].filter(Boolean).join(" — ");
      }

      function weatherDescription(code) {
        if (code === 0) return "Ясно";
        if (code === 1) return "Переважно ясно";
        if (code === 2) return "Мінлива хмарність";
        if (code === 3) return "Хмарно";
        if ([45, 48].includes(code)) return "Туман";
        if ([51, 53, 55, 56, 57].includes(code)) return "Мряка";
        if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return "Дощ";
        if ([71, 73, 75, 77, 85, 86].includes(code)) return "Сніг";
        if ([95, 96, 99].includes(code)) return "Гроза";
        return "Погода";
      }

      function createWeatherIcon(code) {
        if (code === 0 || code === 1) {
          return createSvgIcon([
            ["circle", {cx: 12, cy: 12, r: 4}],
            ["path", {d: "M12 2v2"}],
            ["path", {d: "M12 20v2"}],
            ["path", {d: "m4.9 4.9 1.4 1.4"}],
            ["path", {d: "m17.7 17.7 1.4 1.4"}],
            ["path", {d: "M2 12h2"}],
            ["path", {d: "M20 12h2"}],
            ["path", {d: "m6.3 17.7-1.4 1.4"}],
            ["path", {d: "m19.1 4.9-1.4 1.4"}]
          ], 16);
        }
        if (code === 2) {
          return createSvgIcon([
            ["path", {d: "M12 2v2"}],
            ["path", {d: "m4.9 4.9 1.4 1.4"}],
            ["path", {d: "M20 12h2"}],
            ["path", {d: "m19.1 4.9-1.4 1.4"}],
            ["path", {d: "M15.9 10a4 4 0 0 0-7.7-1"}],
            ["path", {d: "M17.5 21H7a4 4 0 0 1-.4-7.98A5.5 5.5 0 0 1 17 12a3.5 3.5 0 0 1 .5 9Z"}]
          ], 16);
        }
        if ([61, 63, 65, 66, 67, 80, 81, 82, 51, 53, 55, 56, 57].includes(code)) {
          return createSvgIcon([
            ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
            ["path", {d: "M8 19v2"}],
            ["path", {d: "M12 19v2"}],
            ["path", {d: "M16 19v2"}]
          ], 16);
        }
        if ([71, 73, 75, 77, 85, 86].includes(code)) {
          return createSvgIcon([
            ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
            ["path", {d: "M8 19h.01"}],
            ["path", {d: "M12 21h.01"}],
            ["path", {d: "M16 19h.01"}]
          ], 16);
        }
        if ([95, 96, 99].includes(code)) {
          return createSvgIcon([
            ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
            ["path", {d: "m13 13-3 5h4l-2 4"}]
          ], 16);
        }
        return createSvgIcon([
          ["path", {d: "M17.5 19H7a5 5 0 0 1-.4-9.98A6 6 0 0 1 18 11a4 4 0 0 1-.5 8Z"}]
        ], 16);
      }

      function placeName(activity) {
        return typeof activity === "string" ? activity : activity.place_name;
      }

      function buildPlaceLookup(liveInfo) {
        const lookup = new Map();
        for (const place of [...(liveInfo?.attractions || []), ...(liveInfo?.accommodations || [])]) {
          if (place?.name) lookup.set(place.name.toLocaleLowerCase("uk-UA"), place);
          if (place?.local_name) lookup.set(place.local_name.toLocaleLowerCase("uk-UA"), place);
        }
        return lookup;
      }

      function resolvePlaceNames(activity, placesByName) {
        const raw = placeName(activity) || "";
        const matched = placesByName?.get(raw.toLocaleLowerCase("uk-UA"));
        const searchName = matched?.local_name || raw;
        const rawUk = (typeof activity !== "string" && activity.place_name_uk)
          ? activity.place_name_uk.trim()
          : (matched?.name_uk || (matched?.local_name && matched.name !== matched.local_name ? matched.name : ""));
        const translationUk = (
          rawUk && rawUk.toLocaleLowerCase("uk-UA") !== searchName.toLocaleLowerCase("uk-UA")
        ) ? rawUk : "";
        return {searchName, translationUk};
      }

      function formatPlaceLabel(activity, placesByName) {
        const {searchName, translationUk} = resolvePlaceNames(activity, placesByName);
        return translationUk ? `${searchName} (${translationUk})` : searchName;
      }

      function directionsUrl(day, destination, placesByName) {
        const places = day.activities
          .map((activity) => resolvePlaceNames(activity, placesByName).searchName)
          .filter(Boolean);
        const url = new URL("https://www.google.com/maps/dir/");
        url.searchParams.set("api", "1");
        url.searchParams.set("origin", `${places[0]}, ${destination}`);
        url.searchParams.set("destination", `${places[places.length - 1]}, ${destination}`);
        if (places.length > 2) {
          url.searchParams.set(
            "waypoints",
            places.slice(1, -1).map((place) => `${place}, ${destination}`).join("|")
          );
        }
        url.searchParams.set("travelmode", "walking");
        return url.toString();
      }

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
        if (lastSavedPlanNotice && lastSavedPlanNotice.jobId === jobId) {
          variantStatus.hidden = false;
          variantStatus.classList.toggle("error", Boolean(lastSavedPlanNotice.isError));
          variantStatus.textContent = lastSavedPlanNotice.text;
          showToast(lastSavedPlanNotice.text, Boolean(lastSavedPlanNotice.isError));
          lastSavedPlanNotice = null;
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

        const coordsByPlace = new Map();
        for (const p of plan.live_info?.attractions || []) {
          if (typeof p.latitude !== "number" || typeof p.longitude !== "number") continue;
          const label = formatPlaceLabel({place_name: p.local_name || p.name, place_name_uk: p.name_uk}, placesByName);
          const entry = [p.latitude, p.longitude, label];
          if (p.name) coordsByPlace.set(p.name.toLocaleLowerCase("uk-UA"), entry);
          if (p.local_name) coordsByPlace.set(p.local_name.toLocaleLowerCase("uk-UA"), entry);
        }
        let interactiveMapSection = null;
        let updateMapForDay = () => {};
        const hasDestinationCoords =
          typeof plan.live_info?.latitude === "number"
          && typeof plan.live_info?.longitude === "number";
        if (typeof window.L === "object" && window.L !== null && (hasDestinationCoords || coordsByPlace.size > 0)) {
          interactiveMapSection = document.createElement("section");
          interactiveMapSection.className = "plan-map-card";
          interactiveMapSection.setAttribute("aria-label", "Інтерактивна мапа маршруту");
          const mapHeader = document.createElement("div");
          mapHeader.className = "plan-map-header";
          const mapTitle = document.createElement("h3");
          mapTitle.textContent = "Інтерактивна мапа точок";
          const mapHint = document.createElement("span");
          mapHint.className = "hint";
          mapHint.textContent = "OpenStreetMap · перемикайте дні нижче";
          mapHeader.append(mapTitle, mapHint);
          const mapCanvas = document.createElement("div");
          mapCanvas.className = "plan-map-canvas";
          interactiveMapSection.append(mapHeader, mapCanvas);
          target.append(interactiveMapSection);

          const center = hasDestinationCoords
            ? [plan.live_info.latitude, plan.live_info.longitude]
            : Array.from(coordsByPlace.values())[0].slice(0, 2);
          const leafletMap = window.L.map(mapCanvas, {scrollWheelZoom: false}).setView(center, 13);
          window.L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
            attribution: "© OpenStreetMap contributors · © CARTO",
            subdomains: "abcd",
            maxZoom: 19
          }).addTo(leafletMap);
          const mapLayer = window.L.layerGroup().addTo(leafletMap);

          updateMapForDay = (selectedKey) => {
            mapLayer.clearLayers();
            const daysSubset = selectedKey === "all"
              ? plan.days
              : [plan.days[Number(selectedKey)]].filter(Boolean);
            const points = [];
            daysSubset.forEach((day) => {
              day.activities.forEach((activity) => {
                const match = coordsByPlace.get(placeName(activity).toLocaleLowerCase("uk-UA"));
                if (match) points.push(match);
              });
            });
            if (!points.length && coordsByPlace.size) {
              Array.from(coordsByPlace.values()).slice(0, 8).forEach((entry) => points.push(entry));
            }
            const latLngs = [];
            points.forEach(([lat, lon, label], idx) => {
              const marker = window.L.marker([lat, lon]).addTo(mapLayer);
              marker.bindPopup(`${idx + 1}. ${label}`);
              latLngs.push([lat, lon]);
            });
            if (latLngs.length >= 2) {
              window.L.polyline(latLngs, {color: "#146c53", weight: 3, dashArray: "6 6"}).addTo(mapLayer);
            }
            if (latLngs.length) {
              leafletMap.fitBounds(window.L.latLngBounds(latLngs), {padding: [28, 28], maxZoom: 15});
            } else {
              leafletMap.setView(center, 13);
            }
            window.setTimeout(() => leafletMap.invalidateSize(), 60);
          };
          window.setTimeout(() => updateMapForDay("all"), 0);
        }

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

        const packingSection = document.createElement("details");
        packingSection.className = "plan-details packing-card";
        const packingSummary = document.createElement("summary");
        packingSummary.textContent = "Чеклист речей у дорогу";
        const packingBody = document.createElement("div");
        packingBody.className = "plan-details-content";
        const packingItems = buildPackingItems(plan);
        const packingStorageKey = `tripplanner:packing:${jobId}`;
        let packedSet = new Set();
        try {
          const savedPacking = JSON.parse(localStorage.getItem(packingStorageKey) || "[]");
          if (Array.isArray(savedPacking)) {
            packedSet = new Set(savedPacking.filter((v) => typeof v === "string"));
          }
        } catch {
          packedSet = new Set();
        }
        const packingList = document.createElement("ul");
        packingList.className = "packing-list";
        for (const itemText of packingItems) {
          const li = document.createElement("li");
          const label = document.createElement("label");
          label.className = "packing-item";
          const checkbox = document.createElement("input");
          checkbox.type = "checkbox";
          checkbox.checked = packedSet.has(itemText);
          checkbox.addEventListener("change", () => {
            if (checkbox.checked) packedSet.add(itemText);
            else packedSet.delete(itemText);
            try {
              localStorage.setItem(packingStorageKey, JSON.stringify(Array.from(packedSet)));
            } catch {
              // Ignore storage quota errors
            }
          });
          const textNode = document.createElement("span");
          textNode.textContent = itemText;
          label.append(checkbox, textNode);
          li.append(label);
          packingList.append(li);
        }
        packingBody.append(packingList);
        packingSection.append(packingSummary, packingBody);
        target.append(packingSection);

        const newPlan = document.createElement("a");
        newPlan.className = "button secondary small";
        newPlan.href = "/new";
        newPlan.dataset.nav = "";
        newPlan.textContent = "Створити новий маршрут";
        target.append(newPlan);
      }

      function buildPackingItems(plan) {
        const items = [
          "Паспорт / документи та копії бронювань",
          "Зарядний пристрій і кабель для смартфона",
          "Базова аптечка та пластирі для прогулянок",
          "Зручне взуття для ходьби"
        ];
        if (plan.days.length >= 4) items.push("Павербанк для навігації протягом дня");
        const weatherList = plan.live_info?.weather || [];
        const climate = plan.live_info?.climate_summary;
        const hasRain = weatherList.some(
          (day) => (day.precipitation_probability ?? 0) >= 40
            || [51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99].includes(day.weather_code)
        );
        const hasCold = weatherList.some((day) => (day.temperature_min ?? 99) <= 9)
          || (climate && climate.average_temperature_min <= 9);
        const hasWarm = weatherList.some((day) => (day.temperature_max ?? -99) >= 24)
          || (climate && climate.average_temperature_max >= 24);
        const hasHighUv = weatherList.some((day) => (day.uv_index_max ?? 0) >= 6);
        if (hasRain) items.push("Парасоля або легкий дощовик");
        if (hasCold) items.push("Тепла куртка, шарф і термошар");
        if (hasWarm || hasHighUv) items.push("Сонцезахисні окуляри, крем SPF і головний убір");
        if (plan.live_info?.country_code && plan.live_info.country_code !== "UA") {
          items.push("Банківська картка / резервна готівка та роумінг або eSIM");
        }
        return items;
      }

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
              lastSavedPlanNotice = {
                jobId,
                isError: true,
                text: "План уже змінено в іншій вкладці. Завантажили актуальну версію."
              };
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
            lastSavedPlanNotice = {
              jobId,
              isError: false,
              text: `Збережено нову версію плану (версія ${(plan.version || 1) + 1}).`
            };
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
                    lastSavedPlanNotice = {
                      jobId,
                      isError: true,
                      text: "План уже змінено в іншій вкладці. Завантажили актуальну версію."
                    };
                    await pollJob(jobId);
                    return;
                  }
                  if (restored.ok) {
                    lastSavedPlanNotice = {
                      jobId,
                      isError: false,
                      text: `Відновлено версію ${revision.version} як версію ${(plan.version || 1) + 1}.`
                    };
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

      function setStatus(message, isError = false) {
        status.hidden = false;
        status.classList.toggle("error", isError);
        status.textContent = message;
      }

      document.querySelectorAll("[data-next]").forEach((button) => {
        button.addEventListener("click", () => {
          if (currentStep === 1) {
            if (validateStepOne()) showStep(2);
            else showInvalidField(panels[0]);
          } else if (currentStep === 2) {
            if (validateStepTwo()) showStep(3);
            else showInvalidField(panels[1]);
          }
        });
      });
      document.querySelectorAll("[data-back]").forEach((button) => {
        button.addEventListener("click", () => showStep(currentStep - 1));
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
                pendingSubmission = null;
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
          pendingSubmission = null;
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
      async function performLogout() {
        const logoutButtons = [
          document.querySelector("#logout-button"),
          document.querySelector("#account-logout-button")
        ].filter(Boolean);
        logoutButtons.forEach((btn) => { btn.disabled = true; });
        try {
          const response = await apiFetch("/api/v1/auth/logout", {method: "POST"});
          if (response.status === 401) {
            requireLogin("Сеанс уже завершено. Увійдіть знову.");
            return;
          }
          if (!response.ok) throw new Error("Не вдалося завершити сеанс.");
          serviceBar.hidden = true;
          serviceState.textContent = "";
          delete serviceState.dataset.state;
          requireLogin("Ви вийшли з облікового запису.");
        } catch {
          serviceBar.hidden = false;
          serviceState.dataset.state = "error";
          serviceState.textContent =
            "Не вдалося завершити сеанс. Перевірте з’єднання й повторіть спробу.";
        } finally {
          logoutButtons.forEach((btn) => { btn.disabled = false; });
        }
      }
      function planningModeLabel(mode) {
        return ({
          mock: "Демо-довідник",
          openai_compat: "Хмарний AI",
          ollama: "Локальна Ollama"
        })[mode] || mode;
      }

      function renderPlanningModeUI(statusMessage = "", isError = false) {
        const availableModes = Array.isArray(planningModeState.available_modes)
          ? planningModeState.available_modes
          : ["mock"];
        const currentMode = planningModeState.mode || "mock";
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
          const modelSuffix = planningModeState.model ? ` · ${planningModeState.model}` : "";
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
        if (adminBox) adminBox.hidden = !planningModeState.is_admin;
      }

      async function loadPlanningModeSettings() {
        try {
          const response = await apiFetch("/api/v1/settings/account-provider");
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (!response.ok) return;
          planningModeState = await response.json();
          renderPlanningModeUI();
          if (currentStep === 3) renderReview();
        } catch {
          renderPlanningModeUI("Не вдалося оновити доступні режими планування.", true);
        }
      }

      async function selectPlanningMode(mode) {
        if (!mode || mode === planningModeState.mode) return;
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
          planningModeState = body;
          const switchedMessage = `Обрано режим «${planningModeLabel(planningModeState.mode)}».`;
          renderPlanningModeUI(switchedMessage);
          showToast(switchedMessage);
          if (currentStep === 3) renderReview();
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
            body: JSON.stringify({mode: planningModeState.mode})
          });
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (!response.ok) throw new Error("Не вдалося оновити глобальний режим.");
          renderPlanningModeUI(`Режим «${planningModeLabel(planningModeState.mode)}» збережено як глобальний за замовчуванням.`);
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
        const job = tripJobs.find((item) => item.id === button.dataset.deleteJob);
        if (!job) return;
        pendingDeleteJobId = job.id;
        deleteTripForm.reset();
        deleteTripStatus.textContent = "";
        deleteTripStatus.classList.remove("error");
        document.querySelector("#delete-trip-title").textContent =
          `Видалити маршрут «${job.destination || "Подорож"}»?`;
        deleteTripDialog.showModal();
      });
      document.querySelector("#delete-trip-cancel").addEventListener("click", () => {
        pendingDeleteJobId = null;
        deleteTripDialog.close();
      });
      deleteTripForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!pendingDeleteJobId) return;
        const submitButton = document.querySelector("#delete-trip-submit");
        submitButton.disabled = true;
        deleteTripStatus.textContent = "Видаляємо маршрут і його версії…";
        deleteTripStatus.classList.remove("error");
        try {
          const response = await apiFetch(
            `/api/v1/jobs/${encodeURIComponent(pendingDeleteJobId)}`,
            {method: "DELETE"}
          );
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (response.status === 404) {
            pendingDeleteJobId = null;
            deleteTripDialog.close();
            await loadTrips();
            return;
          }
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.error?.message || "Не вдалося видалити маршрут.");
          }
          pendingDeleteJobId = null;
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
        if (!activeJobId) return;
        const button = document.querySelector("#cancel-job");
        button.disabled = true;
        try {
          const response = await apiFetch(`/api/v1/jobs/${encodeURIComponent(activeJobId)}/cancel`, {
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

      function initUserGuidanceAndConveniences() {
        const helpDialog = document.querySelector("#help-guide-dialog");
        const openHelpButtons = document.querySelectorAll("[data-open-help-guide]");
        const closeHelpButtons = [
          document.querySelector("#help-guide-close"),
          document.querySelector("#help-guide-close-top")
        ].filter(Boolean);
        const tryExampleButton = document.querySelector("#help-guide-try-example");

        function openHelpDialog() {
          if (!helpDialog) return;
          if (typeof helpDialog.showModal === "function") {
            if (!helpDialog.open) helpDialog.showModal();
          } else {
            helpDialog.setAttribute("open", "");
          }
        }

        function closeHelpDialog() {
          if (!helpDialog) return;
          if (typeof helpDialog.close === "function" && helpDialog.open) {
            helpDialog.close();
          } else {
            helpDialog.removeAttribute("open");
          }
        }

        for (const button of openHelpButtons) {
          button.addEventListener("click", openHelpDialog);
        }
        for (const button of closeHelpButtons) {
          button.addEventListener("click", closeHelpDialog);
        }
        if (helpDialog) {
          helpDialog.addEventListener("click", (event) => {
            if (event.target === helpDialog) closeHelpDialog();
          });
        }
        if (tryExampleButton) {
          tryExampleButton.addEventListener("click", async () => {
            closeHelpDialog();
            if (!currentUser) {
              showToast("Спершу увійдіть або створіть обліковий запис, щоб спробувати приклад.");
              await navigateTo("/login");
              return;
            }
            await navigateTo("/new");
            const fillBtn = document.querySelector("#fill-example");
            if (fillBtn) fillBtn.click();
          });
        }

        document.addEventListener("keydown", (event) => {
          if (event.key === "Escape") {
            for (const tip of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
              tip.setAttribute("aria-expanded", "false");
            }
            return;
          }
          if (event.key !== "?" || event.ctrlKey || event.metaKey || event.altKey) return;
          const tag = event.target instanceof HTMLElement ? event.target.tagName : "";
          const editable = event.target instanceof HTMLElement && event.target.isContentEditable;
          if (editable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
          event.preventDefault();
          openHelpDialog();
        });

        // Accessible click/tap toggle for contextual "?" tooltips
        for (const tip of document.querySelectorAll(".inline-tip")) {
          tip.setAttribute("aria-expanded", "false");
          tip.addEventListener("click", (event) => {
            event.preventDefault();
            event.stopPropagation();
            const isOpen = tip.getAttribute("aria-expanded") === "true";
            for (const other of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
              other.setAttribute("aria-expanded", "false");
            }
            tip.setAttribute("aria-expanded", isOpen ? "false" : "true");
          });
        }
        document.addEventListener("click", () => {
          for (const tip of document.querySelectorAll(".inline-tip[aria-expanded='true']")) {
            tip.setAttribute("aria-expanded", "false");
          }
        });

        // Dismissible 4-step onboarding strip on dashboard
        const onboardingKey = "tripplanner:onboarding_dismissed";
        const onboardingGuide = document.querySelector("#dashboard-onboarding-guide");
        const dismissOnboarding = document.querySelector("#dismiss-onboarding-guide");
        if (onboardingGuide) {
          try {
            if (localStorage.getItem(onboardingKey) === "1") {
              onboardingGuide.hidden = true;
            }
          } catch {
            // ignore storage errors
          }
          if (dismissOnboarding) {
            dismissOnboarding.addEventListener("click", () => {
              onboardingGuide.hidden = true;
              try {
                localStorage.setItem(onboardingKey, "1");
              } catch {
                // ignore storage errors
              }
              showToast("Підказку сховано. Її завжди можна відкрити через кнопку «Довідка» зверху.");
            });
          }
        }

        // Smooth scroll-to-top button for long multi-day itineraries
        const scrollTopButton = document.querySelector("#scroll-top-button");
        if (scrollTopButton) {
          const syncScrollTop = () => {
            scrollTopButton.hidden = window.scrollY < 360;
          };
          window.addEventListener("scroll", syncScrollTop, {passive: true});
          scrollTopButton.addEventListener("click", () => {
            window.scrollTo({top: 0, behavior: "smooth"});
          });
          syncScrollTop();
        }
      }

      initUserGuidanceAndConveniences();
      checkService();
      restoreSession();
