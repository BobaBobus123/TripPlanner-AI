export function createAuthController({
  state,
  dom,
  apiFetch,
  stopJobUpdates,
  renderRoute,
  navigateTo,
  loadTrips,
  loadPlanningModeSettings,
  restoreLastJob,
  checkService,
}) {
  const { form, shell, status, serviceBar, serviceState } = dom;

  function showWorkspace(user) {
    state.currentUser = user;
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
    state.currentUser = null;
    state.csrfToken = "";
    state.tripJobs = [];
    state.pendingDeleteJobId = null;
    state.activeJobId = null;
    state.pendingSubmission = null;
    state.lastSavedPlanNotice = null;
    state.planningModeState = {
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
      state.csrfToken = body.csrf_token;
      const redirectPath = state.pendingPostLoginPath;
      state.pendingPostLoginPath = null;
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
      state.authNotice = body.message;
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
    if (!state.verificationToken) {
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
        body: JSON.stringify({token: state.verificationToken})
      });
      const body = await response.json();
      if (!response.ok) {
        showAuthMessage(body.error?.message || "Не вдалося підтвердити пошту.", true);
        return;
      }
      state.authNotice = body.message;
      state.verificationToken = "";
      await navigateTo("/login");
      showAuthMessage(state.authNotice);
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
    if (!state.passwordResetToken) {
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
          token: state.passwordResetToken,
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
      state.passwordResetToken = "";
      resetForm.reset();
      state.authNotice = body.message;
      await navigateTo("/login");
      showAuthMessage(state.authNotice);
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
      state.csrfToken = body.csrf_token;
      showWorkspace(body.user);
      await Promise.all([loadTrips(), loadPlanningModeSettings()]);
      await restoreLastJob();
    } catch {
      showAuthMessage("Не вдалося перевірити обліковий запис. Оновіть сторінку.", true);
    }
  }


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

  return {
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
  };
}
