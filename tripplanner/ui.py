from fastapi.responses import HTMLResponse


INDEX_HTML = """<!doctype html>
<html lang="uk">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TripPlanner AI — планування подорожі</title>
    <script>
      try {
        const savedTheme = localStorage.getItem("tripplanner:theme");
        document.documentElement.dataset.theme =
          savedTheme === "light" || savedTheme === "dark"
            ? savedTheme
            : window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      } catch {
        document.documentElement.dataset.theme = "light";
      }
    </script>
    <link rel="stylesheet" href="/assets/app.css">
  </head>
  <body>
    <div class="site-shell tw-antialiased" id="site-shell">
      <aside class="sidebar" aria-label="Головна навігація">
        <a class="brand" href="/dashboard" data-nav>
          <span class="brand-mark" aria-hidden="true">Т</span>
          <span class="brand-copy"><strong>TripPlanner AI</strong><small>Подорожі без метушні</small></span>
        </a>
        <p class="nav-label">МЕНЮ</p>
        <nav class="primary-nav">
          <a class="nav-link" href="/dashboard" data-nav data-page-link="dashboard"><span class="nav-icon" aria-hidden="true">⌂</span>Огляд</a>
          <a class="nav-link" href="/trips" data-nav data-page-link="trips"><span class="nav-icon" aria-hidden="true">▤</span>Мої подорожі</a>
          <a class="nav-link" href="/new" data-nav data-page-link="new"><span class="nav-icon" aria-hidden="true">＋</span>Створити план</a>
        </nav>
        <a class="button sidebar-create" href="/new" data-nav>＋ Нова подорож</a>
        <div class="sidebar-note">
          <strong>Сплануйте у своєму темпі</strong>
          <p>Ваші маршрути зберігаються в обліковому записі, щоб ви могли повернутися до них пізніше.</p>
        </div>
      </aside>

      <div class="main-panel">
        <header class="topbar">
          <div class="topbar-title">
            <p class="eyebrow" id="page-eyebrow">Ваш простір</p>
            <h1 id="page-title">Огляд подорожей</h1>
          </div>
          <div class="topbar-actions">
            <button type="button" class="button secondary small theme-toggle" id="theme-toggle" aria-pressed="false">
              <span id="theme-icon" aria-hidden="true">☾</span>
              <span id="theme-label">Темна тема</span>
            </button>
            <span id="theme-status" class="tw-sr-only" role="status" aria-live="polite"></span>
            <div class="account-actions" id="account-actions" hidden>
              <span class="avatar" id="avatar-initial" aria-hidden="true"></span>
              <span class="account-email" id="account-email"></span>
              <button type="button" class="button secondary small" id="logout-button">Вийти</button>
            </div>
          </div>
        </header>

        <main class="content">
          <div class="service-bar">
            <p class="service-state" id="service-state" role="status" aria-live="polite">Перевіряємо доступність сервісу…</p>
            <button type="button" class="button secondary service-check" id="check-service">Перевірити з’єднання</button>
            <p class="ai-mode-note" id="ai-mode-note"></p>
          </div>

          <section class="card auth-page" id="auth-card" aria-labelledby="auth-title">
            <div class="auth-brand">
              <span class="brand-mark" aria-hidden="true">Т</span>
              <span class="brand-copy"><strong>TripPlanner AI</strong><small>Ваш помічник у подорожах</small></span>
            </div>
            <p class="eyebrow">Ласкаво просимо</p>
            <section id="login-panel" data-auth-view="login" aria-labelledby="auth-title">
              <h2 id="auth-title">Увійдіть до свого простору</h2>
              <p class="hint">Після входу ваші плани й збережені подорожі будуть під рукою.</p>
              <form id="login-form">
                <div class="field-grid">
                  <div class="field full">
                    <label for="login-email">Електронна пошта</label>
                    <input id="login-email" name="email" type="email" autocomplete="email" required maxlength="254">
                  </div>
                  <div class="field full">
                    <label for="login-password">Пароль</label>
                    <input id="login-password" name="password" type="password" autocomplete="current-password" required minlength="1" maxlength="128">
                  </div>
                </div>
                <div class="auth-form-actions">
                  <button type="submit" class="button">Увійти</button>
                  <a class="button secondary" href="/register" data-nav>Створити обліковий запис</a>
                  <a class="button secondary" href="/forgot-password" data-nav>Забули пароль?</a>
                </div>
              </form>
            </section>
            <section id="register-panel" data-auth-view="register" aria-labelledby="register-title" hidden>
              <h2 id="register-title">Створіть обліковий запис</h2>
              <p class="hint">Вкажіть електронну пошту та створіть пароль. Після реєстрації можна одразу увійти.</p>
              <form id="register-form">
                <div class="field-grid">
                  <div class="field full">
                    <label for="register-email">Електронна пошта</label>
                    <input id="register-email" name="email" type="email" autocomplete="email" required maxlength="254">
                  </div>
                  <div class="field full">
                    <label for="register-password">Пароль</label>
                    <input id="register-password" name="password" type="password" autocomplete="new-password" required minlength="6" maxlength="128" aria-describedby="register-password-help">
                    <p class="hint" id="register-password-help">Щонайменше 6 символів; довший пароль надійніший.</p>
                  </div>
                  <div class="field full">
                    <label for="register-password-confirm">Повторіть пароль</label>
                    <input id="register-password-confirm" name="password_confirm" type="password" autocomplete="new-password" required minlength="6" maxlength="128" aria-describedby="password-confirm-help">
                    <p class="hint" id="password-confirm-help">Переконайтеся, що обидва паролі збігаються.</p>
                  </div>
                </div>
                <div class="auth-form-actions">
                  <button type="submit" class="button">Зареєструватися</button>
                  <a class="button secondary" href="/login" data-nav>Уже маєте обліковий запис? Увійти</a>
                </div>
              </form>
            </section>
            <section id="verify-panel" data-auth-view="verify" aria-labelledby="verify-title" hidden>
              <h2 id="verify-title">Підтвердьте електронну пошту</h2>
              <p class="hint" id="verify-description">Відкрийте посилання з листа, а потім підтвердьте адресу кнопкою нижче.</p>
              <div class="verify-actions">
                <button type="button" class="button" id="verify-button">Підтвердити пошту</button>
                <a class="button secondary" href="/login" data-nav>Перейти до входу</a>
              </div>
              <form id="resend-form">
                <div class="field full verify-resend-field">
                  <label for="resend-email">Не отримали лист?</label>
                  <input id="resend-email" name="email" type="email" autocomplete="email" required maxlength="254" aria-describedby="resend-help">
                  <p class="hint" id="resend-help">Вкажіть пошту — надішлемо нове посилання, якщо обліковий запис очікує підтвердження.</p>
                </div>
                <button type="submit" class="button secondary verify-resend-button">Надіслати лист повторно</button>
              </form>
              <div id="development-verification" class="notice" hidden></div>
            </section>
            <section id="forgot-password-panel" data-auth-view="forgot-password" aria-labelledby="forgot-password-title" hidden>
              <h2 id="forgot-password-title">Відновлення пароля</h2>
              <p class="hint">Вкажіть адресу облікового запису. Якщо він існує, надішлемо одноразове посилання.</p>
              <form id="password-reset-request-form">
                <div class="field full">
                  <label for="password-reset-email">Електронна пошта</label>
                  <input id="password-reset-email" name="email" type="email" autocomplete="email" required maxlength="254">
                </div>
                <div class="auth-form-actions">
                  <button type="submit" class="button">Надіслати посилання</button>
                  <a class="button secondary" href="/login" data-nav>Повернутися до входу</a>
                </div>
              </form>
              <div id="development-password-reset" class="notice" hidden></div>
            </section>
            <section id="reset-password-panel" data-auth-view="reset-password" aria-labelledby="reset-password-title" hidden>
              <h2 id="reset-password-title">Задайте новий пароль</h2>
              <p class="hint" id="reset-password-description">Посилання одноразове та діє обмежений час.</p>
              <form id="password-reset-confirm-form">
                <div class="field-grid">
                  <div class="field full">
                    <label for="new-password">Новий пароль</label>
                    <input id="new-password" name="password" type="password" autocomplete="new-password" required minlength="6" maxlength="128">
                  </div>
                  <div class="field full">
                    <label for="new-password-confirm">Повторіть новий пароль</label>
                    <input id="new-password-confirm" name="password_confirm" type="password" autocomplete="new-password" required minlength="6" maxlength="128">
                  </div>
                </div>
                <div class="auth-form-actions">
                  <button type="submit" class="button">Зберегти новий пароль</button>
                  <a class="button secondary" href="/login" data-nav>Повернутися до входу</a>
                </div>
              </form>
            </section>
            <p class="notice" id="auth-status" role="status" aria-live="polite" hidden></p>
          </section>

          <div id="workspace" hidden>
            <section class="page-view" id="dashboard-page" data-view="dashboard">
              <div class="welcome-panel">
                <div class="welcome-copy">
                  <p class="eyebrow">ДОРОГА ПОЧИНАЄТЬСЯ ТУТ</p>
                  <h2 id="dashboard-welcome">Куди вирушимо цього разу?</h2>
                  <p>Задайте напрямок і дати — ми допоможемо скласти зрозумілий план, до якого зручно повертатися.</p>
                  <a class="button light" href="/new" data-nav>＋ Спланувати подорож</a>
                </div>
                <div class="welcome-art" aria-hidden="true"><span class="welcome-pin">Т</span></div>
              </div>

              <div class="stats-grid" aria-label="Підсумок подорожей">
                <article class="stat-card">
                  <span class="stat-icon" aria-hidden="true">▤</span>
                  <div><p>Усього подорожей</p><strong id="trip-count">0</strong></div>
                </article>
                <article class="stat-card">
                  <span class="stat-icon" aria-hidden="true">◷</span>
                  <div><p>Зараз у роботі</p><strong id="active-count">0</strong></div>
                </article>
                <article class="stat-card">
                  <span class="stat-icon" aria-hidden="true">↗</span>
                  <div><p>Останній напрямок</p><strong id="last-trip-destination">Ще не обрано</strong></div>
                </article>
              </div>

              <section class="card provider-settings" id="provider-settings" aria-labelledby="provider-settings-title" hidden>
                <div class="section-heading">
                  <h2 id="provider-settings-title">Режим планування</h2>
                  <span class="status-pill" id="provider-mode-pill"></span>
                </div>
                  <p class="provider-settings-copy">Оберіть генератор для нових подорожей. Уже створені плани режим не змінить.</p>
                <div class="provider-controls" id="provider-controls" hidden>
                  <div class="provider-control">
                    <label for="provider-mode">Генератор плану</label>
                    <select id="provider-mode">
                      <option value="mock">Шаблонний план · без AI API</option>
                      <option value="ollama">Ollama · локальна AI-модель</option>
                      <option value="openai_compat">Хмарна AI-модель</option>
                    </select>
                  </div>
                  <button type="button" class="button" id="save-provider-mode">Зберегти режим</button>
                </div>
                <p class="provider-settings-status" id="provider-settings-status" role="status" aria-live="polite"></p>
              </section>

              <div class="section-heading">
                <h2>Останні подорожі</h2>
                <a class="text-link" href="/trips" data-nav>Усі подорожі →</a>
              </div>
              <div class="trip-grid" id="dashboard-trip-list"></div>
              <div class="empty-state" id="dashboard-empty" hidden>
                <span class="empty-icon" aria-hidden="true">＋</span>
                <h3>Тут з’явиться ваша перша подорож</h3>
                <p>Додайте напрямок, дати й побажання — решту можна спокійно перевірити перед створенням плану.</p>
                <a class="button" href="/new" data-nav>Створити першу подорож</a>
              </div>

              <section class="card account-danger-zone" aria-labelledby="account-danger-title">
                <div>
                  <p class="eyebrow">КЕРУВАННЯ ДАНИМИ</p>
                  <h2 id="account-danger-title">Видалення облікового запису</h2>
                  <p class="hint">Обліковий запис, усі подорожі, плани, їхні версії та активні сеанси буде видалено без можливості відновлення.</p>
                </div>
                <button type="button" class="button danger-button" id="delete-account-open">Видалити акаунт і дані</button>
              </section>
            </section>

            <section class="page-view" id="trips-page" data-view="trips" hidden>
              <div class="section-heading">
                <div><p class="eyebrow">ВАША ІСТОРІЯ</p><h2>Мої подорожі</h2></div>
                <a class="button small" href="/new" data-nav>＋ Нова подорож</a>
              </div>
              <div class="list-toolbar"><p id="trips-summary">Завантажуємо список…</p></div>
              <div class="trip-list" id="history-list"></div>
            </section>

            <section class="page-view" id="new-trip-page" data-view="new" hidden>
              <div class="new-page-heading">
                <div class="new-page-copy">
                  <h2 id="new-trip-title" tabindex="-1">Сплануйте свою подорож</h2>
                </div>
                <aside class="trip-preview" aria-label="Попередній підсумок подорожі">
                  <h3 id="preview-destination">Куди вирушимо?</h3>
                  <p class="preview-origin" id="preview-origin">Місце виїзду можна додати</p>
                  <div class="preview-facts">
                    <span id="preview-dates">Оберіть дати</span>
                    <span id="preview-duration">Тривалість з’явиться тут</span>
                    <span id="preview-budget">Бюджет на людину —</span>
                  </div>
                </aside>
              </div>
              <p class="plan-disclaimer">Маршрут — це рекомендації. Квитки й житло не бронюються, ціни потрібно перевірити.</p>
              <section class="card new-trip-form-card" aria-labelledby="form-title">
                <h2 id="form-title">Деталі подорожі</h2>
                <ol class="steps" aria-label="Кроки створення плану">
                  <li aria-current="step"><span>1</span>Подорож</li>
                  <li><span>2</span>Побажання</li>
                  <li><span>3</span>Перевірка</li>
                </ol>
                <form id="plan-form">
                  <div class="remember-settings">
                    <label class="checkbox-row" for="remember-settings">
                      <input id="remember-settings" type="checkbox">
                      <span><strong>Запам’ятати налаштування на цьому пристрої</strong><br><span class="hint">За вашим вибором збережемо поля подорожі у браузері для наступного разу.</span></span>
                    </label>
                    <p class="hint remember-status" id="remember-status" role="status">За замовчуванням дані форми не зберігаються.</p>
                  </div>
                  <section class="step-panel" data-step="1" aria-labelledby="trip-title">
                    <h3 id="trip-title">1. Куди й коли ви їдете?</h3>
                    <p class="hint">Оберіть напрямок зі списку або введіть вручну. Бюджет вкажіть загальний на всіх мандрівників.</p>
                    <div class="example-fill">
                      <button type="button" class="button secondary" id="fill-example">Заповнити приклад: Львів</button>
                      <p class="hint" id="example-status" role="status" aria-live="polite">Приклад можна змінити перед створенням плану.</p>
                    </div>
                    <div class="field-grid">
                      <div class="field full">
                        <label for="destination">Місто або напрямок</label>
                        <input id="destination" name="destination" required minlength="1" maxlength="100" autocomplete="off" list="destination-options" placeholder="Наприклад: Прага, Чехія" aria-describedby="destination-help destination-search-status">
                        <datalist id="destination-options"></datalist>
                        <p class="hint" id="destination-help">Наприклад: Львів або Прага</p>
                        <p class="hint" id="destination-search-status" role="status" aria-live="polite">Введіть щонайменше 2 символи, щоб знайти місто або регіон у світі.</p>
                        <div class="destination-suggestions" role="group" aria-label="Швидкий вибір напрямку">
                          <button type="button" class="destination-chip" data-destination="Львів">Львів</button>
                          <button type="button" class="destination-chip" data-destination="Карпати">Карпати</button>
                          <button type="button" class="destination-chip" data-destination="Київ">Київ</button>
                          <button type="button" class="destination-chip" data-destination="Прага">Прага</button>
                        </div>
                      </div>
                      <div class="field full">
                        <label for="origin">Звідки вирушаєте? <span class="hint">(необов’язково)</span></label>
                        <input id="origin" name="origin" maxlength="100" autocomplete="off" list="origin-options" placeholder="Наприклад: Київ або Kyi" aria-describedby="origin-help origin-search-status">
                        <datalist id="origin-options"></datalist>
                        <p class="hint" id="origin-help">Місто або аеропорт допоможе точніше спланувати дорогу й надалі шукати квитки.</p>
                        <p class="hint" id="origin-search-status" role="status" aria-live="polite">Можна пропустити й додати пізніше.</p>
                      </div>
                      <div class="field">
                        <label for="start-date">Дата початку</label>
                        <input id="start-date" name="start_date" type="date" required>
                      </div>
                      <div class="field">
                        <label for="end-date">Дата завершення</label>
                        <input id="end-date" name="end_date" type="date" required aria-describedby="date-help">
                        <p class="hint" id="date-help">До 31 дня. Прогноз погоди зазвичай доступний лише на найближчі 16 днів.</p>
                        <div class="date-shortcuts" role="group" aria-label="Швидко вибрати тривалість подорожі">
                          <button type="button" class="choice-chip" data-trip-length-days="3">3 дні</button>
                          <button type="button" class="choice-chip" data-trip-length-days="5">5 днів</button>
                          <button type="button" class="choice-chip" data-trip-length-days="7">7 днів</button>
                          <button type="button" class="choice-chip" data-trip-length-days="14">14 днів</button>
                        </div>
                      </div>
                      <div class="field">
                        <label for="budget">Бюджет подорожі</label>
                        <input id="budget" name="budget" type="number" inputmode="decimal" min="0.01" max="9999999999.99" step="0.01" placeholder="Наприклад: 1200" required aria-describedby="budget-help budget-summary">
                        <p class="hint" id="budget-help">Загальна сума на всіх мандрівників. Бронювання та актуальні ціни ще не підключені.</p>
                        <p class="hint budget-summary" id="budget-summary" aria-live="polite"></p>
                      </div>
                      <div class="field">
                        <label for="currency">Валюта бюджету</label>
                        <div class="currency-controls">
                          <select id="currency-preset" aria-label="Швидко вибрати популярну валюту">
                            <option value="">Популярні…</option>
                            <option value="UAH">UAH · гривня</option>
                            <option value="USD">USD · долар США</option>
                            <option value="EUR">EUR · євро</option>
                            <option value="PLN">PLN · злотий</option>
                            <option value="CZK">CZK · чеська крона</option>
                            <option value="GBP">GBP · фунт</option>
                            <option value="CHF">CHF · франк</option>
                            <option value="TRY">TRY · турецька ліра</option>
                            <option value="JPY">JPY · єна</option>
                            <option value="CAD">CAD · канадський долар</option>
                          </select>
                          <input id="currency" name="currency" value="USD" autocomplete="off" autocapitalize="characters" placeholder="Власний код" pattern="[A-Za-z]{3}" maxlength="3" required aria-describedby="currency-help">
                        </div>
                        <p class="hint" id="currency-help">Виберіть варіант ліворуч або введіть будь-який власний ISO-код із 3 літер. Конвертація валют не виконується.</p>
                      </div>
                      <div class="field">
                        <label for="travelers">Кількість мандрівників</label>
                        <input id="travelers" name="traveler_count" type="number" min="1" max="20" value="1" step="1" required>
                      </div>
                    </div>
                    <div class="actions">
                      <span></span>
                      <button type="button" class="button" data-next>Далі: побажання</button>
                    </div>
                  </section>

                  <section class="step-panel" data-step="2" aria-labelledby="preferences-title" hidden>
                    <h3 id="preferences-title">2. Що вам подобається?</h3>
                    <p class="hint">Цей крок необов’язковий. Додайте до 10 побажань — кожне з нового рядка або через кому.</p>
                    <div class="field-grid">
                      <div class="field full">
                        <label for="interests">Інтереси</label>
                        <textarea id="interests" name="interests" maxlength="900" aria-describedby="interests-help interests-counter" placeholder="Наприклад: архітектура&#10;місцева кухня"></textarea>
                        <p class="hint" id="interests-help">Кожен пункт — не довший за 80 символів.</p>
                        <p class="field-counter" id="interests-counter">0 з 10 побажань · 0 з 900 символів</p>
                        <div class="choice-group">
                          <p class="choice-group-label">Швидко додати інтереси</p>
                          <div class="choice-chips" role="group" aria-label="Популярні інтереси">
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Архітектура" aria-pressed="false">Архітектура</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Місцева кухня" aria-pressed="false">Місцева кухня</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Музеї та історія" aria-pressed="false">Музеї та історія</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Природа" aria-pressed="false">Природа</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Місцеві ринки й кава" aria-pressed="false">Місцеві ринки й кава</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Мистецтво" aria-pressed="false">Мистецтво</button>
                            <button type="button" class="choice-chip" data-preference-field="interests" data-preference-value="Відпочинок біля води" aria-pressed="false">Біля води</button>
                          </div>
                        </div>
                        <p class="hint" id="preference-chip-status" role="status" aria-live="polite"></p>
                      </div>
                      <div class="field full">
                        <label for="constraints">Обмеження та важливі умови</label>
                        <textarea id="constraints" name="constraints" maxlength="900" aria-describedby="constraints-help constraints-counter" placeholder="Наприклад: без тривалих піших маршрутів"></textarea>
                        <p class="hint" id="constraints-help">Не додавайте секрети чи платіжні дані.</p>
                        <p class="field-counter" id="constraints-counter">0 з 10 обмежень · 0 з 900 символів</p>
                        <div class="choice-group">
                          <p class="choice-group-label">Оберіть зручний темп</p>
                          <div class="choice-chips" role="group" aria-label="Побажання до темпу подорожі">
                            <button type="button" class="choice-chip" data-preference-field="constraints" data-preference-value="Спокійний темп і перерви" aria-pressed="false">Спокійний темп</button>
                            <button type="button" class="choice-chip" data-preference-field="constraints" data-preference-value="Більше пішохідних маршрутів" aria-pressed="false">Більше прогулянок</button>
                            <button type="button" class="choice-chip" data-preference-field="constraints" data-preference-value="Без довгих прогулянок" aria-pressed="false">Менше ходьби</button>
                            <button type="button" class="choice-chip" data-preference-field="constraints" data-preference-value="Подорож із дітьми" aria-pressed="false">З дітьми</button>
                          </div>
                        </div>
                      </div>
                      <div class="field">
                        <label for="travel-style">Стиль витрат</label>
                        <select id="travel-style" name="travel_style" aria-describedby="travel-style-help">
                          <option value="budget">Економний — більше безкоштовних і недорогих ідей</option>
                          <option value="balanced" selected>Збалансований — розумне поєднання ціни й комфорту</option>
                          <option value="comfort">Комфортний — менше компромісів у зручності</option>
                        </select>
                        <p class="hint" id="travel-style-help">Це орієнтир для маршруту, а не розрахунок цін.</p>
                      </div>
                      <div class="field">
                        <label for="accommodation-type">Побажання до житла</label>
                        <select id="accommodation-type" name="accommodation_type" aria-describedby="accommodation-help">
                          <option value="">Не принципово</option>
                          <option value="hotel">Готель</option>
                          <option value="apartment">Апартаменти</option>
                          <option value="hostel">Хостел</option>
                          <option value="guesthouse">Гостьовий дім</option>
                        </select>
                        <p class="hint" id="accommodation-help">Перевага враховується в ідеях; бронювання й доступність не перевіряються.</p>
                      </div>
                      <div class="field full">
                        <label class="checkbox-row" for="weather-required">
                          <input id="weather-required" name="weather_required" type="checkbox">
                          <span>Для мене важлива інформація про погоду</span>
                        </label>
                        <p class="hint">Під час створення плану сервіс спробує додати Open-Meteo прогноз, якщо дати близькі. Для дальніх поїздок він недоступний.</p>
                      </div>
                    </div>
                    <div class="actions">
                      <button type="button" class="button secondary" data-back>Назад: подорож</button>
                      <button type="button" class="button" data-next>Далі: перевірка</button>
                    </div>
                  </section>

                  <section class="step-panel" data-step="3" aria-labelledby="review-title" hidden>
                    <h3 id="review-title" tabindex="-1">3. Перевірте дані</h3>
                    <p class="hint">Переконайтеся, що все правильно. Після створення план буде збережено в «Моїх подорожах».</p>
                    <dl class="review" id="review"></dl>
                    <div class="actions">
                      <button type="button" class="button secondary" data-back>Назад: побажання</button>
                      <button type="submit" class="button create-button">Створити план</button>
                    </div>
                  </section>
                </form>
                <p class="notice" id="status" role="status" aria-live="polite" hidden></p>
              </section>
            </section>

            <section class="page-view" id="trip-detail-page" data-view="detail" hidden>
              <div class="detail-heading">
                <div>
                  <p class="eyebrow">ПОДОРОЖ</p>
                  <h2 id="detail-title">Завантажуємо подорож…</h2>
                  <p id="detail-dates"></p>
                  <span class="status-pill" id="detail-provider-mode"></span>
                </div>
                <a class="button secondary small" href="/trips" data-nav>← До подорожей</a>
              </div>
              <section class="card progress-card" id="job-progress" aria-labelledby="progress-title" data-state="queued">
                <div class="section-heading">
                  <h2 id="progress-title">Створюємо маршрут</h2>
                  <span class="status-pill" id="detail-status"></span>
                </div>
                <div class="job-summary">
                  <progress class="indeterminate" id="job-progress-bar" aria-label="План створюється"></progress>
                  <p class="job-message" id="job-message" role="status" aria-live="polite"></p>
                </div>
                <ol class="progress-steps" id="progress-steps" aria-label="Етапи створення плану">
                  <li data-stage="queued">У черзі</li>
                  <li data-stage="preparing">Підготовка</li>
                  <li data-stage="generating">Створення маршруту</li>
                  <li data-stage="validating">Перевірка плану</li>
                  <li data-stage="completed">Готовий</li>
                </ol>
                <div class="actions">
                  <button type="button" class="button secondary" id="cancel-job">Скасувати створення</button>
                </div>
                <div class="job-result" id="job-result" aria-live="polite"></div>
                <section id="google-maps-info" class="google-map-info" aria-label="Google Maps: популярні місця й піший маршрут" hidden></section>
              </section>
            </section>
          </div>
        </main>
      </div>

      <dialog class="delete-account-dialog" id="delete-account-dialog" aria-labelledby="delete-account-title">
        <form id="delete-account-form">
          <p class="eyebrow">ЦЮ ДІЮ НЕ МОЖНА СКАСУВАТИ</p>
          <h2 id="delete-account-title">Видалити акаунт назавжди?</h2>
          <p class="hint">Буде безповоротно видалено акаунт і всю збережену історію подорожей. Для підтвердження введіть поточний пароль.</p>
          <div class="field">
            <label for="delete-account-password">Поточний пароль</label>
            <input id="delete-account-password" name="password" type="password" autocomplete="current-password" required maxlength="128" aria-describedby="delete-account-status">
          </div>
          <p class="provider-settings-status" id="delete-account-status" role="status" aria-live="polite"></p>
          <div class="dialog-actions">
            <button type="button" class="button secondary" id="delete-account-cancel">Залишити акаунт</button>
            <button type="submit" class="button danger-button" id="delete-account-submit">Видалити назавжди</button>
          </div>
        </form>
      </dialog>
    </div>
    <script>
      const form = document.querySelector("#plan-form");
      const status = document.querySelector("#status");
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
      const currencyPreset = document.querySelector("#currency-preset");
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
      let currentProviderMode = "mock";
      let csrfToken = "";
      let verificationToken = "";
      let passwordResetToken = "";
      let authNotice = "";
      let activeJobId = null;
      let activeEventSource = null;
      let statusPollTimer = null;
      let googleMapsJobId = null;
      let googleMapsLoaded = false;

      function getIdempotencyKey(payload) {
        const fingerprint = JSON.stringify({
          payload,
          provider_mode: currentProviderMode
        });
        if (pendingSubmission && pendingSubmission.fingerprint === fingerprint) {
          return pendingSubmission.key;
        }
        try {
          const saved = JSON.parse(sessionStorage.getItem("tripplanner:pendingSubmission") || "null");
          if (saved && saved.fingerprint === fingerprint && saved.key) {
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

      document.querySelector("#fill-example").addEventListener("click", () => {
        const start = new Date();
        start.setDate(start.getDate() + 1);
        const end = new Date(start);
        end.setDate(end.getDate() + 2);
        const dateInputValue = (value) => {
          const localDate = new Date(value.getTime() - value.getTimezoneOffset() * 60000);
          return localDate.toISOString().slice(0, 10);
        };
        fields.destination.value = "Львів";
        fields.origin.value = "Київ";
        fields.start_date.value = dateInputValue(start);
        fields.end_date.value = dateInputValue(end);
        fields.budget.value = "12000";
        fields.currency.value = "UAH";
        fields.traveler_count.value = "2";
        fields.interests.value = "Архітектура\\nМісцева кухня";
        fields.constraints.value = "Без тривалих піших маршрутів";
        fields.travel_style.value = "balanced";
        fields.accommodation_type.value = "hostel";
        document.querySelector("#weather-required").checked = false;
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
        ]) {
          field.dispatchEvent(new Event("input", {bubbles: true}));
          field.dispatchEvent(new Event("change", {bubbles: true}));
        }
        currencyPreset.value = "UAH";
        updateDateRange();
        updateBudgetSummary();
        updatePreferenceCounters();
        syncPreferenceButtons("interests");
        syncPreferenceButtons("constraints");
        if (rememberSettings.checked) savePlanPreferences();
        document.querySelector("#example-status").textContent =
          "Приклад Львова заповнено. Перевірте дати, бюджет і побажання перед надсиланням.";
      });

      function syncCurrencyPreset() {
        const code = fields.currency.value.trim().toUpperCase();
        currencyPreset.value = Array.from(currencyPreset.options)
          .some((option) => option.value === code) ? code : "";
      }

      currencyPreset.addEventListener("change", () => {
        if (!currencyPreset.value) return;
        fields.currency.value = currencyPreset.value;
        fields.currency.dispatchEvent(new Event("input", {bubbles: true}));
      });

      fields.start_date.addEventListener("change", updateDateRange);
      fields.end_date.addEventListener("change", updateDateRange);
      fields.budget.addEventListener("input", updateBudgetSummary);
      fields.traveler_count.addEventListener("input", updateBudgetSummary);
      fields.currency.addEventListener("input", () => {
        syncCurrencyPreset();
        updateBudgetSummary();
      });
      syncCurrencyPreset();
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
        shell.classList.remove("is-authenticated");
        document.querySelector("#account-actions").hidden = true;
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
          showWorkspace(body.user);
          document.querySelector("#auth-status").hidden = true;
          await loadTrips();
          await loadProviderSettings();
          await restoreLastJob();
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
          await loadTrips();
          await loadProviderSettings();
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

      async function loadProviderSettings() {
        const panel = document.querySelector("#provider-settings");
        const controls = document.querySelector("#provider-controls");
        const message = document.querySelector("#provider-settings-status");
        try {
          const response = await apiFetch("/api/v1/settings/provider");
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return null;
          }
          if (!response.ok) throw new Error("Не вдалося завантажити налаштування AI.");
          const settings = await response.json();
          currentProviderMode = settings.mode;
          const modeSelect = document.querySelector("#provider-mode");
          const saveButton = document.querySelector("#save-provider-mode");
          const ollamaOption = modeSelect.querySelector('option[value="ollama"]');
          const openAiOption = modeSelect.querySelector('option[value="openai_compat"]');
          ollamaOption.disabled = !settings.available_modes.includes("ollama");
          openAiOption.disabled = !settings.available_modes.includes("openai_compat");
          modeSelect.value = settings.mode;
          saveButton.disabled = modeSelect.value === settings.mode;
          controls.hidden = !settings.is_admin;
          panel.hidden = !settings.is_admin && settings.admin_configured;

          const modeNames = {
            mock: "Демонстраційний mock",
            ollama: "Локальна Ollama",
            openai_compat: "OpenAI API"
          };
          const modeName = modeNames[settings.mode] || "AI-провайдер";
          const modePill = document.querySelector("#provider-mode-pill");
          modePill.textContent = modeName;
          modePill.dataset.status = settings.mode === "mock" ? "queued" : "completed";

          if (!settings.admin_configured) {
            message.textContent = "Панель власника не активована. Додайте APP_ADMIN_EMAIL зі своєю адресою облікового запису до локального .env і перезапустіть сервер.";
          } else if (settings.is_admin && !settings.available_modes.includes("openai_compat")) {
            message.textContent = settings.available_modes.includes("ollama")
              ? "Ollama доступна локально без API-ключа. Для хмарного OpenAI API додайте його ключ і актуальні ціни токенів у .env."
              : "OpenAI-сумісний API недоступний: додайте ключ і вкажіть ціни токенів або OPENAI_COMPAT_FREE_TIER=true для free-tier у .env. Не вставляйте ключ у браузер.";
          } else if (settings.is_admin) {
            const model = settings.model ? ` Модель: ${settings.model}.` : "";
            message.textContent = `${modeName} діє для нових завдань у всьому застосунку.${model}`;
          }
          return settings;
        } catch {
          panel.hidden = false;
          message.textContent = "Не вдалося завантажити режим AI. Перевірте з’єднання та повторіть спробу.";
          return null;
        }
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
        if (pathname === "/new") return {page: "new"};
        const detail = pathname.match(/^\\/trips\\/([0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/i);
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
          window.history.replaceState(null, "", "/login");
          route = {page: "login"};
        } else if (currentUser && authPages.includes(route.page)) {
          window.history.replaceState(null, "", "/dashboard");
          route = {page: "dashboard"};
        }
        verificationToken = route.page === "verify" ? route.token : "";
        passwordResetToken = route.page === "reset-password" ? route.token : "";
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
        else stopJobUpdates();
      });

      function formattedTripDates(job) {
        if (job.start_date && job.end_date) {
          const start = new Date(`${job.start_date}T00:00:00`);
          const end = new Date(`${job.end_date}T00:00:00`);
          return `${start.toLocaleDateString("uk-UA")} — ${end.toLocaleDateString("uk-UA")}`;
        }
        return `Створено ${new Date(job.created_at).toLocaleDateString("uk-UA")}`;
      }

      function createTripCard(job) {
        const card = document.createElement("article");
        card.className = "trip-card";
        const top = document.createElement("div");
        top.className = "trip-card-top";
        const icon = document.createElement("span");
        icon.className = "stat-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = "↗";
        const badge = document.createElement("span");
        badge.className = "status-pill";
        badge.dataset.status = job.status;
        badge.textContent = statusLabel(job.status);
        top.append(icon, badge);
        const heading = document.createElement("h3");
        heading.textContent = job.destination || "Подорож";
        const dates = document.createElement("p");
        dates.className = "trip-card-date";
        dates.textContent = formattedTripDates(job);
        const link = document.createElement("a");
        link.className = "button secondary small";
        link.href = `/trips/${encodeURIComponent(job.id)}`;
        link.dataset.nav = "";
        link.textContent = "Відкрити план →";
        card.append(top, heading, dates, link);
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
        const badge = document.createElement("span");
        badge.className = "status-pill";
        badge.dataset.status = job.status;
        badge.textContent = statusLabel(job.status);
        const link = document.createElement("a");
        link.className = "button secondary small";
        link.href = `/trips/${encodeURIComponent(job.id)}`;
        link.dataset.nav = "";
        link.textContent = "Відкрити";
        row.append(info, badge, link);
        return row;
      }

      async function loadTrips() {
        const list = document.querySelector("#history-list");
        const dashboardList = document.querySelector("#dashboard-trip-list");
        const dashboardEmpty = document.querySelector("#dashboard-empty");
        try {
          const response = await apiFetch("/api/v1/jobs");
          if (response.status === 401) {
            requireLogin("Сеанс завершився. Увійдіть знову.");
            return;
          }
          if (!response.ok) throw new Error("Не вдалося завантажити подорожі.");
          const body = await response.json();
          list.replaceChildren();
          dashboardList.replaceChildren();
          const jobs = body.jobs;
          document.querySelector("#trip-count").textContent = String(jobs.length);
          document.querySelector("#active-count").textContent = String(jobs.filter((job) =>
            ["queued", "preparing", "generating", "validating", "cancel_requested"].includes(job.status)
          ).length);
          document.querySelector("#last-trip-destination").textContent =
            jobs.length ? jobs[0].destination || "Подорож" : "Ще не обрано";
          const remainder = jobs.length % 10;
          const lastTwoDigits = jobs.length % 100;
          const tripWord = remainder === 1 && lastTwoDigits !== 11
            ? "подорож"
            : remainder >= 2 && remainder <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)
              ? "подорожі"
              : "подорожей";
          document.querySelector("#trips-summary").textContent = `${jobs.length} ${tripWord}`;
          dashboardEmpty.hidden = jobs.length !== 0;
          if (!body.jobs.length) {
            const empty = document.createElement("p");
            empty.className = "hint";
            empty.textContent = "Поки що збережених подорожей немає.";
            list.append(empty);
            return;
          }
          jobs.forEach((job) => list.append(createTripRow(job)));
          jobs.slice(0, 3).forEach((job) => dashboardList.append(createTripCard(job)));
        } catch {
          const message = document.createElement("p");
          message.className = "notice error";
          message.textContent = "Не вдалося завантажити подорожі. Перевірте з’єднання та спробуйте оновити сторінку.";
          list.replaceChildren(message.cloneNode(true));
          dashboardList.replaceChildren(message);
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
        const providerMode = job.provider_mode || "mock";
        const providerPill = document.querySelector("#detail-provider-mode");
        const providerNames = {
          mock: "Шаблон",
          ollama: "Ollama",
          openai_compat: "Хмарна модель"
        };
        providerPill.textContent = providerNames[providerMode] || "Генератор: невідомий режим";
        providerPill.dataset.status = providerMode === "mock" ? "queued" : "completed";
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
              "Не знайшли цю задачу. У локальному режимі пам’ять очищається після перезапуску сервера.";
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
        if (!initialJob) renderJob(job);
        const url = `/api/v1/jobs/${encodeURIComponent(jobId)}/events?after_id=${encodeURIComponent(job.latest_event_id)}`;
        activeEventSource = new EventSource(url);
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
        activeEventSource.onopen = () => {
          if (statusPollTimer) clearInterval(statusPollTimer);
          statusPollTimer = null;
        };
        activeEventSource.onerror = () => {
          if (!statusPollTimer) {
            document.querySelector("#job-message").textContent =
              "З’єднання перервано. Відновлюємо його та перевіряємо стан задачі…";
            statusPollTimer = setInterval(() => { pollJob(jobId); }, 5000);
          }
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
              ["queued", "preparing", "generating", "validating", "cancel_requested"].includes(job.status)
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
          if (index + 1 === step) marker.setAttribute("aria-current", "step");
          else marker.removeAttribute("aria-current");
        });
        if (focusField) {
          document.querySelector(`#${step === 1 ? "destination" : step === 2 ? "interests" : "review-title"}`).focus();
        }
        if (step === 3) renderReview();
      }

      function parseList(value) {
        return value.split(/[\\n,]/).map((item) => item.trim()).filter(Boolean);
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
          field.value = values.join("\\n");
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
          syncCurrencyPreset();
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
            .split(/\\s+/)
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

      function createLiveCardTitle(text) {
        const title = document.createElement("h3");
        title.textContent = text;
        return title;
      }

      function createLivePlaceList(places, destination) {
        const list = document.createElement("ul");
        if (!places || !places.length) {
          const item = document.createElement("li");
          item.textContent = "Відкритих даних не знайдено поблизу.";
          list.append(item);
          return list;
        }
        for (const place of places.slice(0, 5)) {
          const item = document.createElement("li");
          const name = document.createElement("strong");
          name.textContent = place.name;
          item.append(name);
          if (place.address) item.append(document.createTextNode(place.address));
          if (Number.isFinite(place.latitude) && Number.isFinite(place.longitude)) {
            const mapLink = document.createElement("a");
            mapLink.className = "live-map-link";
            mapLink.href = `https://www.openstreetmap.org/?mlat=${place.latitude}&mlon=${place.longitude}#map=17/${place.latitude}/${place.longitude}`;
            mapLink.target = "_blank";
            mapLink.rel = "noopener noreferrer";
            mapLink.textContent = "Відкрити на мапі ↗";
            item.append(document.createElement("br"), mapLink);
          } else {
            const mapLink = document.createElement("a");
            mapLink.className = "live-map-link";
            mapLink.href = `https://www.openstreetmap.org/search?query=${encodeURIComponent(
              `${place.name} ${destination}`
            )}`;
            mapLink.target = "_blank";
            mapLink.rel = "noopener noreferrer";
            mapLink.textContent = "Знайти на мапі ↗";
            item.append(document.createElement("br"), mapLink);
          }
          list.append(item);
        }
        return list;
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

      function displayPlan(plan, target, jobId) {
        const title = document.createElement("h2");
        title.className = "plan-section-title";
        title.textContent = "Ваш маршрут";
        target.replaceChildren(title);

        const sourceNames = {
          main: "Створено AI-моделлю",
          ollama: "Створено Ollama",
          fallback: "Перевірений резервний маршрут",
          cache: "Збережений результат",
          mock: "Офлайн-маршрут із довідника",
          recorded: "Записаний приклад"
        };
        const overview = document.createElement("section");
        overview.className = "plan-overview";
        overview.setAttribute("aria-label", "Підсумок плану");
        const source = document.createElement("span");
        source.className = "plan-source";
        source.textContent = sourceNames[plan.source] || "Джерело плану не вказане";
        overview.append(source);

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
        if (plan.origin) {
          const origin = document.createElement("p");
          origin.className = "plan-origin";
          origin.textContent = `Виїзд із ${plan.origin}`;
          overview.append(origin);
        }
        target.append(overview);
        if (plan.travel_tips && plan.travel_tips.length) {
          const tips = document.createElement("ul");
          tips.className = "plan-tips";
          for (const tip of plan.travel_tips) {
            const item = document.createElement("li");
            item.textContent = tip;
            tips.append(item);
          }
          target.append(tips);
        }

        const actions = document.createElement("div");
        actions.className = "plan-actions";
        const editButton = document.createElement("button");
        editButton.type = "button";
        editButton.className = "button small";
        editButton.textContent = "Редагувати маршрут";
        editButton.addEventListener("click", () => {
          renderPlanEditor(plan, jobId, actions);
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
        markdownLink.textContent = "Markdown";
        const jsonLink = document.createElement("a");
        jsonLink.className = "button secondary small";
        jsonLink.href = `/api/v1/jobs/${encodeURIComponent(jobId)}/export?format=json`;
        jsonLink.textContent = "JSON";
        const printButton = document.createElement("button");
        printButton.type = "button";
        printButton.className = "button secondary small";
        printButton.textContent = "Друкувати";
        printButton.addEventListener("click", () => window.print());
        actions.append(editButton, historyButton, markdownLink, jsonLink, printButton);
        target.append(actions);

        if (plan.missing_data && plan.missing_data.length) {
          const warning = document.createElement("p");
          warning.className = "warning";
          warning.textContent = "Перевірте перед поїздкою: "
            + plan.missing_data.map((item) => ({
              live_weather: "погода",
              current_prices: "поточні ціни",
              opening_hours: "години роботи",
              budget_estimates: "оцінки витрат",
              currency_conversion: "курс обміну валюти"
            }[item] || item)).join(", ")
            + ".";
          target.append(warning);
        }

        if (plan.live_info) {
          const live = plan.live_info;
          const liveInfo = document.createElement("section");
          liveInfo.className = "live-info";
          liveInfo.setAttribute("aria-label", "Актуальна довідкова інформація");

          const weatherCard = document.createElement("article");
          weatherCard.className = "live-card";
          const weatherTitle = document.createElement("h3");
          weatherTitle.textContent = "☁ Погода";
          weatherCard.append(weatherTitle);
          const weatherList = document.createElement("ul");
          if (live.weather && live.weather.length) {
            for (const day of live.weather) {
              const item = document.createElement("li");
              const temperature = day.temperature_min !== null && day.temperature_max !== null
                ? `${day.temperature_min}–${day.temperature_max}°C`
                : "Температура уточнюється";
              const rain = day.precipitation_probability !== null
                ? ` · ймовірність опадів ${day.precipitation_probability}%`
                : "";
              const date = document.createElement("strong");
              date.textContent = day.date;
              item.append(date, document.createTextNode(`${temperature}${rain}`));
              weatherList.append(item);
            }
            if (live.climate_summary) {
              const reference = live.climate_summary;
              const item = document.createElement("li");
              item.textContent = `Кліматична норма ${reference.reference_period}: `
                + `${reference.average_temperature_min}–${reference.average_temperature_max}°C, `
                + `${reference.average_precipitation_mm} мм опадів у середньому. Це історична довідка, не прогноз.`;
              weatherList.append(item);
            }
          } else if (live.climate_summary) {
            const reference = live.climate_summary;
            const item = document.createElement("li");
            item.textContent = `Кліматична норма ${reference.reference_period}: `
              + `${reference.average_temperature_min}–${reference.average_temperature_max}°C, `
              + `${reference.average_precipitation_mm} мм опадів у середньому; `
              + `${reference.rainy_days_percent}% днів із дощем. Це не прогноз на дати поїздки.`;
            weatherList.append(item);
          } else {
            const item = document.createElement("li");
            item.textContent = "Прогноз недоступний для цих дат. Перевірте погоду перед виїздом.";
            weatherList.append(item);
          }
          weatherCard.append(weatherList);

          const attractionsCard = document.createElement("article");
          attractionsCard.className = "live-card";
          attractionsCard.append(createLiveCardTitle("↗ Цікаві місця"));
          attractionsCard.append(createLivePlaceList(live.attractions, plan.destination));

          const stayCard = document.createElement("article");
          stayCard.className = "live-card";
          stayCard.append(createLiveCardTitle("⌂ Житло поблизу"));
          stayCard.append(createLivePlaceList(live.accommodations, plan.destination));

          liveInfo.append(weatherCard, attractionsCard, stayCard);
          if (live.budget_conversion) {
            const conversion = document.createElement("p");
            conversion.className = "live-source";
            const rateDescription = live.budget_conversion.source === "identity"
              ? "без обміну валюти"
              : `за курсом ${live.budget_conversion.source} від ${live.budget_conversion.effective_date}`;
            conversion.textContent = `Бюджет у місцевій валюті: `
              + `${formatAmount(Number(live.budget_conversion.amount))} `
              + `${live.budget_conversion.to_currency} ${rateDescription}. `
              + `Це конвертація бюджету, а не ціни на квитки чи житло.`;
            liveInfo.append(conversion);
          }
          const source = document.createElement("p");
          source.className = "live-source";
          source.textContent = live.sources && live.sources.length
            ? `Джерела: ${live.sources.join(", ")}. Дані довідкові; ціни, час роботи й наявність не підтверджено.`
            : "Не вдалося отримати актуальні довідкові дані. Назви місць і погоду перевірте перед поїздкою.";
          liveInfo.append(source);
          target.append(liveInfo);
        }

        for (const [dayIndex, day] of plan.days.entries()) {
          const article = document.createElement("article");
          article.className = "result-day";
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
          const list = document.createElement("ol");
          list.className = "result-activities";
          for (const activity of day.activities) {
            const item = document.createElement("li");
            const place = document.createElement("strong");
            place.textContent = activity.place_name;
            const action = document.createElement("p");
            action.textContent = activity.action;
            const rationale = document.createElement("p");
            rationale.textContent = activity.why_it_fits;
            const logistics = document.createElement("p");
            logistics.textContent = activity.logistics;
            const map = document.createElement("a");
            map.href = `https://www.openstreetmap.org/search?query=${encodeURIComponent(
              `${activity.place_name} ${plan.destination}`
            )}`;
            map.target = "_blank";
            map.rel = "noopener noreferrer";
            map.textContent = "Знайти на мапі ↗";
            item.append(place, action, rationale, logistics, map);
            list.append(item);
          }
          article.append(heading, list);
          if (day.daily_budget_limit !== null && day.daily_budget_limit !== undefined) {
            const cost = document.createElement("p");
            cost.className = "day-cost";
            cost.textContent = `Ліміт бюджету на день · ${formatAmount(Number(day.daily_budget_limit))} ${plan.currency} (частка загального бюджету, не оцінка фактичних цін)`;
            article.append(cost);
          }
          target.append(article);
        }
        const newPlan = document.createElement("a");
        newPlan.className = "button secondary small";
        newPlan.href = "/new";
        newPlan.dataset.nav = "";
        newPlan.textContent = "Створити інший план";
        target.append(newPlan);
      }

      function renderPlanEditor(plan, jobId, actions) {
        const existing = actions.nextElementSibling;
        if (existing?.classList.contains("plan-editor")) {
          existing.remove();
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
        hint.textContent = structuredPlan
          ? `Редагуйте назву місця, дію, зв'язок з інтересом і логістику; потрібно ${activitiesPerDay} різних пунктів на день.`
          : "Старий текстовий план можна редагувати як окремі пункти.";
        form.append(heading, hint);
        for (const [dayIndex, day] of plan.days.entries()) {
          const fieldset = document.createElement("fieldset");
          fieldset.className = "plan-edit-day";
          fieldset.dataset.dayIndex = String(dayIndex);
          const legend = document.createElement("legend");
          legend.textContent = day.date;
          fieldset.append(legend);
          for (const [activityIndex, activity] of day.activities.entries()) {
            appendPlanActivityField(fieldset, activity, dayIndex, activityIndex);
          }
          form.append(fieldset);
        }
        const saveButton = document.createElement("button");
        saveButton.type = "submit";
        saveButton.className = "button";
        saveButton.textContent = "Зберегти нову версію";
        const cancelButton = document.createElement("button");
        cancelButton.type = "button";
        cancelButton.className = "button secondary";
        cancelButton.textContent = "Скасувати";
        cancelButton.addEventListener("click", () => form.remove());
        const status = document.createElement("p");
        status.className = "notice";
        status.hidden = true;
        status.setAttribute("aria-live", "polite");
        form.append(saveButton, cancelButton, status);
        actions.after(form);
        form.addEventListener("submit", async (event) => {
          event.preventDefault();
          saveButton.disabled = true;
          const days = plan.days.map((day, dayIndex) => {
            const fieldset = form.querySelector(`[data-day-index="${dayIndex}"]`);
            return {
              ...day,
              activities: Array.from(
                fieldset.querySelectorAll(".plan-edit-activity")
              ).map((row) => {
                const legacyField = row.querySelector('[data-field="legacy"]');
                if (legacyField) return legacyField.value.trim();
                return {
                  place_name: row.querySelector('[data-field="place_name"]').value.trim(),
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
              await pollJob(jobId);
              document.querySelector("#job-message").textContent =
                "План уже змінено в іншій вкладці. Завантажили актуальну версію.";
              return;
            }
            if (!response.ok) {
              status.hidden = false;
              status.classList.add("error");
              status.textContent = response.status === 422
                ? `Перевірте активності: потрібно ${activitiesPerDay} різних пунктів на кожен день.`
                : "Не вдалося зберегти зміни. Спробуйте ще раз.";
              return;
            }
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

      function appendPlanActivityField(fieldset, activity, dayIndex, activityIndex) {
        const row = document.createElement("div");
        row.className = "plan-edit-activity";
        if (typeof activity === "string") {
          const label = document.createElement("label");
          const input = document.createElement("textarea");
          input.id = `plan-edit-${dayIndex}-${activityIndex}-legacy-${crypto.randomUUID()}`;
          input.dataset.field = "legacy";
          input.maxLength = 500;
          input.required = true;
          input.value = activityEditorText(activity);
          label.htmlFor = input.id;
          label.textContent = `Активність ${activityIndex + 1}`;
          row.append(label, input);
          fieldset.append(row);
          return;
        }
        const fields = [
          ["place_name", "Місце", 140],
          ["action", "Що зробити або побачити", 240],
          ["why_it_fits", "Чому це відповідає інтересу", 200],
          ["logistics", "Логістика та що перевірити", 240]
        ];
        for (const [field, labelText, maxLength] of fields) {
          const label = document.createElement("label");
          const input = document.createElement("textarea");
          input.id = `plan-edit-${dayIndex}-${activityIndex}-${field}-${crypto.randomUUID()}`;
          input.dataset.field = field;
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
            label.textContent = `Версія ${revision.version} · ${new Date(revision.created_at).toLocaleString()}`;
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
                    await pollJob(jobId);
                    return;
                  }
                  if (restored.ok) {
                    await pollJob(jobId);
                    return;
                  }
                } catch {
                  if (!status.isConnected) panel.append(status);
                  status.className = "notice error";
                  status.textContent = "Не вдалося з’єднатися із сервером. Спробуйте повторити дію.";
                }
                restoreButton.disabled = false;
                if (!status.isConnected) panel.append(status);
                status.className = "notice error";
                if (!status.textContent) {
                  status.textContent = "Не вдалося відновити версію. Оновіть сторінку та повторіть спробу.";
                }
              });
              item.append(restoreButton);
            }
            list.append(item);
          }
          status.remove();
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
            ? "Google Maps ще не підключено. Увімкніть Places API (New) і Routes API та додайте GOOGLE_MAPS_API_KEY у локальний .env. Дані OpenStreetMap залишаються доступними вище."
            : "Google Maps тимчасово недоступний. Перевірте налаштування ключа, APIs та квоти; дані OpenStreetMap залишаються доступними вище.";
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
          const providerSettings = await loadProviderSettings();
          if (!providerSettings) {
            setStatus("Не вдалося перевірити глобальний режим AI. Перевірте з’єднання та спробуйте ще раз.", true);
            return;
          }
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
      document.querySelector("#provider-mode").addEventListener("change", (event) => {
        document.querySelector("#save-provider-mode").disabled =
          event.target.value === currentProviderMode;
      });
      document.querySelector("#save-provider-mode").addEventListener("click", async () => {
        const button = document.querySelector("#save-provider-mode");
        const message = document.querySelector("#provider-settings-status");
        button.disabled = true;
        message.textContent = "Зберігаємо глобальний режим…";
        try {
          const response = await apiFetch("/api/v1/settings/provider", {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({mode: document.querySelector("#provider-mode").value})
          });
          const body = await response.json();
          if (!response.ok) {
            const errors = {
              provider_unavailable: "OpenAI API ще не налаштований. Додайте серверний ключ і ціни токенів у .env.",
              not_found: "Змінювати глобальний режим може лише адміністратор."
            };
            throw new Error(errors[body.error?.code] || body.error?.message || "Не вдалося зберегти режим.");
          }
          await loadProviderSettings();
          await checkService();
          message.textContent = "Глобальний режим збережено. Нові завдання використовуватимуть його; уже створені не змінюються.";
        } catch (error) {
          message.textContent = error instanceof Error
            ? error.message
            : "Не вдалося зберегти режим AI.";
          button.disabled = false;
        }
      });
      document.querySelector("#logout-button").addEventListener("click", async () => {
        try {
          const response = await apiFetch("/api/v1/auth/logout", {method: "POST"});
          if (!response.ok) throw new Error("Не вдалося завершити сеанс.");
          sessionStorage.removeItem("tripplanner:activeJobId");
          requireLogin("Ви вийшли з облікового запису.");
        } catch {
          showAuthMessage("Не вдалося завершити сеанс. Перевірте з’єднання й повторіть спробу.", true);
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
        const checkButton = document.querySelector("#check-service");
        const aiModeNote = document.querySelector("#ai-mode-note");
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 3000);
        checkButton.disabled = true;
        try {
          const response = await fetch("/health", {cache: "no-store", signal: controller.signal});
          if (!response.ok) throw new Error("Не вдалося перевірити доступність сервісу.");
          const health = await response.json();
          serviceState.dataset.state = health.checks.ai_enabled ? "ok" : "disabled";
          const providerNames = {
            mock: "шаблонний план",
            ollama: "Ollama",
            openai_compat: "хмарна AI-модель"
          };
          if (!health.checks.ai_enabled) {
            serviceState.textContent = "Сервер онлайн";
            aiModeNote.textContent = "Створення планів тимчасово вимкнено.";
          } else if (health.checks.ai_mode === "demo") {
            serviceState.textContent = "Сервер онлайн";
            aiModeNote.textContent = "Режим: шаблонний план · без зовнішнього AI.";
          } else if (health.checks.ai_mode === "local") {
            const model = health.checks.model ? ` (${health.checks.model})` : "";
            serviceState.textContent = "Сервер онлайн";
            aiModeNote.textContent = `Режим: Ollama · локальна модель${model}.`;
          } else {
            const model = health.checks.model ? ` (${health.checks.model})` : "";
            serviceState.textContent = "Сервер онлайн";
            aiModeNote.textContent =
              `Режим: ${providerNames[health.checks.provider] || "AI-провайдер"}${model}.`;
          }
          if (health.checks.storage === "memory") {
            aiModeNote.textContent += " Історія очиститься після перезапуску.";
          }
          return true;
        } catch {
          serviceState.dataset.state = "error";
          serviceState.textContent = "Сервер недоступний";
          aiModeNote.textContent = "Перевірте з’єднання та спробуйте ще раз.";
          return false;
        } finally {
          window.clearTimeout(timeout);
          checkButton.disabled = false;
        }
      }

      document.querySelector("#check-service").addEventListener("click", checkService);
      checkService();
      restoreSession();
    </script>
  </body>
</html>
"""


def index_page() -> HTMLResponse:
    return HTMLResponse(INDEX_HTML)
