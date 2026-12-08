import {
  formattedTripDates,
  statusLabel,
  tripCountLabel,
  tripSnippet,
} from "./constants.js";
import {
  createDestinationArtwork,
  createSourceBadge,
} from "./icons.js";

const activeJobStatuses = new Set([
  "queued",
  "preparing",
  "generating",
  "validating",
  "cancel_requested",
]);

export function createTripsController({
  state,
  apiFetch,
  requireLogin,
  renderRoute,
  navigateTo,
  getDisplayPlan,
  getLoadGoogleMapsInfo,
}) {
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

  function renderTripsList() {
    const list = document.querySelector("#history-list");
    const empty = document.querySelector("#trip-list-empty");
    const search = document.querySelector("#trip-search").value
      .trim()
      .toLocaleLowerCase("uk-UA");
    const status = document.querySelector("#trip-status-filter").value;
    const filtered = state.tripJobs.filter((job) => {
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
      ? `${filtered.length} з ${state.tripJobs.length} подорожей`
      : tripCountLabel(state.tripJobs.length);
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
    if (!state.tripJobs.length && !dashboardList.children.length) {
      for (let i = 0; i < 3; i += 1) {
        const skel = document.createElement("div");
        skel.className = "skeleton-card";
        skel.setAttribute("aria-hidden", "true");
        dashboardList.append(skel);
      }
    }
    if (!state.tripJobs.length && !historyList.children.length) {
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
      state.tripJobs = jobs;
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
      state.tripJobs = [];
      list.replaceChildren(message.cloneNode(true));
      dashboardList.replaceChildren(message);
      document.querySelector("#trip-list-empty").hidden = true;
      dashboardEmpty.hidden = true;
      document.querySelector("#trips-summary").textContent = "Не вдалося завантажити список.";
    }
  }

  function stopJobUpdates() {
    if (state.activeEventSource) state.activeEventSource.close();
    state.activeEventSource = null;
    if (state.statusPollTimer) clearInterval(state.statusPollTimer);
    state.statusPollTimer = null;
  }

  function renderJob(job) {
    const panel = document.querySelector("#job-progress");
    state.activeJobId = job.id;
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
    if (state.googleMapsJobId !== job.id) {
      state.googleMapsJobId = job.id;
      state.googleMapsLoaded = false;
      googleMapsPanel.replaceChildren();
      googleMapsPanel.hidden = true;
    }
    target.replaceChildren();
    if (job.status === "completed" && job.plan) {
      getDisplayPlan()(job.plan, target, job.id);
      if (!state.googleMapsLoaded) {
        state.googleMapsLoaded = true;
        void getLoadGoogleMapsInfo()(job.id, googleMapsPanel);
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
    state.activeJobId = jobId;
    sessionStorage.setItem("tripplanner:activeJobId", jobId);
    const job = initialJob
      ? initialJob
      : await pollJob(jobId);
    if (initialJob && job) renderJob(job);
    if (!job) return false;
    if (["completed", "failed", "cancelled", "interrupted"].includes(job.status)) return true;
    const url = `/api/v1/jobs/${encodeURIComponent(jobId)}/events?after_id=${encodeURIComponent(job.latest_event_id)}`;
    state.activeEventSource = new EventSource(url);
    state.statusPollTimer = setInterval(() => { pollJob(jobId); }, 5000);
    state.activeEventSource.addEventListener("progress", async (event) => {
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
    state.activeEventSource.onerror = () => {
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


  return {
    createTripCard,
    createTripRow,
    renderTripsList,
    renderTripSkeletons,
    loadTrips,
    stopJobUpdates,
    renderJob,
    renderProgressState,
    pollJob,
    openJob,
    restoreLastJob,
  };
}
