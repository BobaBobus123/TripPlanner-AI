export function renderTripAssistant(plan, jobId, target, { apiFetch, requireLogin }) {
  const section = document.createElement("section");
  section.className = "rag-assistant-card";
  section.setAttribute("aria-label", "AI-помічник за маршрутом (RAG)");

  const header = document.createElement("div");
  header.className = "rag-assistant-header";
  const title = document.createElement("h3");
  title.textContent = "AI-помічник за маршрутом (RAG)";
  const badge = document.createElement("span");
  badge.className = "plan-version-badge";
  badge.textContent = "Маршрут + довідник";
  header.append(title, badge);

  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent =
    "Ставте запитання про транспорт, дощовий план, бюджет чи конкретний день. Відповідь спирається лише на ваш маршрут і локальний довідник із цитатами джерел.";

  const quickRow = document.createElement("div");
  quickRow.className = "rag-quick-chips";
  const quickQuestions = [
    "Як користуватися громадським транспортом?",
    "Що замінити у дощову погоду?",
    "Що заплановано на перший день і яка логістика?",
  ];

  const form = document.createElement("form");
  form.className = "rag-assistant-form";
  const input = document.createElement("input");
  input.type = "text";
  input.name = "question";
  input.minLength = 3;
  input.maxLength = 500;
  input.required = true;
  input.placeholder = `Наприклад: як працює транспорт у ${plan.destination}?`;
  input.setAttribute("aria-label", "Запитання до RAG-помічника");

  const submitBtn = document.createElement("button");
  submitBtn.type = "submit";
  submitBtn.className = "button small";
  submitBtn.textContent = "Запитати";
  form.append(input, submitBtn);

  const status = document.createElement("p");
  status.className = "notice";
  status.hidden = true;
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");

  const output = document.createElement("div");
  output.className = "rag-assistant-output";
  output.hidden = true;

  async function askQuestion(questionText) {
    const trimmed = questionText.trim();
    if (trimmed.length < 3) return;
    submitBtn.disabled = true;
    status.hidden = false;
    status.classList.remove("error");
    status.textContent = "Шукаємо фрагменти маршруту й довідника та формуємо відповідь…";

    try {
      const response = await apiFetch(
        `/api/v1/jobs/${encodeURIComponent(jobId)}/ask`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: trimmed }),
        }
      );
      if (response.status === 401) {
        requireLogin("Сеанс завершився. Увійдіть знову.");
        return;
      }
      const data = await response.json();
      if (!response.ok) {
        status.classList.add("error");
        status.textContent =
          data.error?.message || "Не вдалося отримати відповідь помічника.";
        return;
      }

      status.hidden = true;
      output.hidden = false;
      output.replaceChildren();

      const metaRow = document.createElement("div");
      metaRow.className = "rag-answer-meta";
      const groundedBadge = document.createElement("span");
      groundedBadge.className = data.grounded
        ? "rag-status-pill is-grounded"
        : "rag-status-pill is-abstained";
      groundedBadge.textContent = data.grounded
        ? "Підтверджено джерелами"
        : "Недостатньо підтверджених даних";
      const modelMeta = document.createElement("span");
      modelMeta.className = "hint";
      modelMeta.textContent = `Джерел знайдено: ${data.retrieved_count} · ${data.source} · ${Math.round(data.latency_ms)} мс`;
      metaRow.append(groundedBadge, modelMeta);

      const answerEl = document.createElement("p");
      answerEl.className = "rag-answer-text";
      answerEl.textContent = data.answer;
      output.append(metaRow, answerEl);

      if (Array.isArray(data.citations) && data.citations.length) {
        const sourcesHeading = document.createElement("strong");
        sourcesHeading.className = "rag-sources-heading";
        sourcesHeading.textContent = "Використані джерела:";
        const sourcesList = document.createElement("ul");
        sourcesList.className = "rag-sources-list";
        for (const cit of data.citations) {
          const li = document.createElement("li");
          const kindLabel = cit.source_type === "itinerary" ? "Маршрут" : "Довідник";
          const headerLine = document.createElement("strong");
          headerLine.textContent = `[${cit.source_id}] ${kindLabel}: ${cit.title} — ${cit.section}`;
          const excerpt = document.createElement("p");
          excerpt.textContent = cit.excerpt;
          li.append(headerLine, excerpt);
          sourcesList.append(li);
        }
        output.append(sourcesHeading, sourcesList);
      }

      if (Array.isArray(data.missing_info) && data.missing_info.length) {
        const missingNote = document.createElement("p");
        missingNote.className = "hint rag-missing-note";
        missingNote.textContent = `Обмеження даних: ${data.missing_info.join("; ")}`;
        output.append(missingNote);
      }
    } catch {
      status.classList.add("error");
      status.textContent = "Помилка зʼєднання. Спробуйте ще раз.";
    } finally {
      submitBtn.disabled = false;
    }
  }

  for (const sample of quickQuestions) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "choice-chip";
    chip.textContent = sample;
    chip.addEventListener("click", () => {
      input.value = sample;
      askQuestion(sample);
    });
    quickRow.append(chip);
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    askQuestion(input.value);
  });

  section.append(header, hint, quickRow, form, status, output);
  target.append(section);
}
