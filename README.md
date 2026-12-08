# TripPlanner AI

Навчально-практичний AI-асистент для планування подорожей.

## Поточний результат

Реалізовано український шлях користувача: реєстрація/вхід → покрокове заповнення → довговічне завдання → реальні повідомлення етапів через SSE → результат і список збережених подорожей. На сторінці результату план можна відредагувати, перевірити/відновити його версії та експортувати в Markdown, JSON або iCalendar (`.ics`) чи надрукувати. Локально використовуються mock-провайдер і файлова SQLite-база; для production доступний PostgreSQL.

## Основні матеріали

- [Паспорт проєкту](docs/passport.md)
- [Беклог](docs/backlog.md)
- [Набір оцінювання](eval/cases.json) та [відкладені кейси](eval/heldout.json)
- [Правила використання AI](AI_USAGE.md)
- [Архітектура](docs/architecture.md)
- [Надійність і відмовостійкість](docs/reliability.md)
- [Оцінювання та eval-кейси](docs/evaluation.md)
- [Останній звіт оцінювання](docs/evaluation-report.md)
- [Контракт API](docs/api.md)
- [OpenAPI snapshot](docs/openapi.json)
- [Розгортання](docs/deployment.md)
- [Вимірювання провайдера](docs/measurements.md)
- [Стани інтерфейсу](docs/ui-states.md)

## Сценарій демонстрації на 2 хвилини

1. **Перевірка здоров’я та конфігурації:** відкрийте `GET /health` (локально `http://127.0.0.1:8000/health` або на Render `https://tripplanner-ai-8f3n.onrender.com/health`) — переконайтеся, що `status: "ok"`, `checks.ready: true`, `prompt_version: "plan-v8"`, і видно стан `circuit_breakers`.
2. **Вхід без витоку доступу:** спроба викликати захищений API без сесії повертає `401 unauthorized`; зареєструйтеся на `/register` та увійдіть на `/login` (HttpOnly cookie + CSRF-захист).
3. **Основний сценарій генерації:** перейдіть на `/new`, натисніть «Заповнити приклад: Львів» (або введіть своє місто, дати, бюджет та інтереси), пройдіть кроки «Подорож» → «Побажання» → «Перевірка» та натисніть «Створити план». Спостерігайте реальні етапи задачі (`preparing` → `generating` → `validating` → `completed`) через SSE.
4. **Результат, прозорість джерел і редагування:** на `/trips/{id}` перегляньте маршрут по днях із перевіреними назвами місць, серверним розподілом денного бюджету, погодою/валютою та явним блоком неперевірених даних (`missing_data`). Відредагуйте активність (збережеться нова ревізія версії `v2`), перевірте відновлення попередньої версії та експорт у Markdown / JSON / `.ics`.
5. **Обмеження та контрольовані помилки:** введіть некоректні дані (наприклад, дату завершення раніше початку або бюджет `0`) — застосунок повертає `422 invalid_request` ще до виклику моделі; для перевірки відмовостійкості встановіть `MOCK_FAILURE_MODE=timeout|rate_limit|invalid_json` або запустіть `python -m pytest -q` і `python eval/run.py --k 3`.

## Відомі обмеження

- **Без бронювань і реальних цін:** сервіс формує орієнтовний план маршруту; актуальні ціни квитків, житла, наявність місць і години роботи не підтверджуються (завжди фіксуються в `missing_data`), а денний бюджет — це рівний ліміт із загальної суми.
- **Рекомендована тривалість для одноразової AI-генерації:** 1–8 календарних днів (`100% pass^3` на `normal`/`negative`/`adversarial` кейсах, `p95 = 43.4 с`). Для тривалих поїздок (10–31 день) за обмеженої кількості перевірених POI зростає ризик відхилення через дублювання днів або перевищення 45 с deadline (див. [docs/evaluation-report.md](docs/evaluation-report.md)).
- **Горизонт прогнозу погоди:** Open-Meteo надає прогноз максимум на 16 днів; для дальших дат може додаватися лише історична кліматична норма 1991–2020 (явно не видається за прогноз).
- **Офлайн-довідник без мережі:** вбудований довідник покриває 4 міста (Прага, Барселона, Краків, Львів); для інших напрямків потрібна доступність публічних OpenStreetMap Overpass/Nominatim, які не мають SLA.
- **Render Free і ефемерний диск:** сервіс може засинати після простою, а локальні файли/логи зникають при рестарті — постійні дані (акаунти, сесії, задачі, версії, квоти, бюджет, circuit breaker) зберігаються в зовнішньому Neon PostgreSQL.
- **Опційні інтеграції:** блок Google Places/Routes працює лише із серверним `GOOGLE_MAPS_API_KEY`; без нього інтерфейс коректно продовжує роботу на відкритих джерелах OpenStreetMap.

## Render: адреса, вхід і запуск

Публічна адреса Render: [https://tripplanner-ai-8f3n.onrender.com](https://tripplanner-ai-8f3n.onrender.com). Головна сторінка, `/login`, `/register`, `/assets/*` і `/health` відкриті. Для роботи з API увійдіть або створіть обліковий запис; сесія зберігається браузером у захищеному HttpOnly cookie (`/health` його не потребує).

Render запускає рівно один вебпроцес без `--reload` за командою з [Procfile](Procfile), слухаючи `0.0.0.0:$PORT`. Production потребує зовнішній PostgreSQL (наприклад, Neon); увімкніть `RUN_WORKER_IN_WEB=true`, щоб цей єдиний процес обробляв чергу. Вставте `DATABASE_URL` і `LLM_API_KEY` лише у Render → **Environment**. Не передавайте ключ у браузер і не додавайте його до Git.

### Налаштування Render

1. Створіть PostgreSQL у Neon або сумісному сервісі та збережіть connection string як секрет.
2. У Render створіть **Web Service** з цього репозиторію, Python runtime 3.11, Build Command `pip install -r requirements.txt`, Start Command `uvicorn tripplanner.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips=* --no-access-log`, Health Check Path `/health/ready`. Render встановить `PORT`; один екземпляр Web Service використовує SQLite тільки локально, а в production обов’язковий PostgreSQL.
3. Додайте production змінні з таблиці нижче. Для хмарної генерації виберіть `LLM_PROVIDER=openai_compat`, NVIDIA NIM endpoint або інший OpenAI-сумісний endpoint та окремий `LLM_API_KEY`. Встановіть `OPENAI_COMPAT_FREE_TIER=true` лише якщо саме ваш акаунт/модель справді мають безкоштовний тариф; для платного тарифу встановіть `false` і введіть актуальні ціни токенів. Smoke-тест примусово перемикає свій тимчасовий акаунт на `mock`, не витрачаючи хмарні токени.
4. Натисніть **Create Web Service**. Після старту перевірте `/health`, `/health/ready`, увійдіть, створіть план та перегляньте Render **Logs**. Деталі ефемерного диска, sleep, перерваних завдань, оновлення й відкату — у [docs/deployment.md](docs/deployment.md).

Безкоштовний Render має ефемерну файлову систему: сервіс може заснути після простою, а локальні файли, зокрема JSONL-логи, зникають після перезапуску або нового deploy. Production використовує PostgreSQL, тому облікові записи, задачі, квоти й бюджет зберігаються там; зависла задача після завершення lease стає `interrupted`, а не запускається повторно. Без зовнішньої БД локальні дані та квоти не переживають втрату інстансу. Після повернення зі сну перший запит може бути повільним.

### Змінні середовища

Нижче наведені всі runtime-змінні застосунку. Значення для production виділені жирним; альтернативні SMTP, Ollama та Google Maps інтеграції необов’язкові. Render автоматично задає `PORT` і зазвичай `RENDER_GIT_COMMIT`.

| Змінна | Призначення / значення |
|---|---|
| `APP_ENV` | `development`, `test` або **`production`** |
| `HOST`, `PORT` | Хост і порт запуску; production **`0.0.0.0`** та Render `$PORT` |
| `CORS_ALLOWED_ORIGINS` | Список точних origin через кому; порожнє значення для same-origin UI, `*` заборонений |
| `PUBLIC_BASE_URL` | Публічна HTTPS-адреса застосунку, наприклад `https://<сервіс>.onrender.com` |
| `STORAGE_BACKEND` | **`postgres` у production**; локально `sqlite` або `memory` |
| `DATABASE_URL` | **PostgreSQL connection string**; Render secret |
| `SQLITE_PATH` | Локальний файл SQLite |
| `APP_LOG_PATH` | Файл JSONL-журналу; у Render він ефемерний |
| `APP_LOG_MAX_BYTES`, `APP_LOG_BACKUP_COUNT` | Максимальний розмір JSONL та кількість ротаційних копій |
| `SESSION_COOKIE_SECURE` | У production **`true`** |
| `SESSION_TTL_HOURS` | Час життя сесії (типово 336 годин) |
| `EMAIL_BACKEND`, `EMAIL_FROM` | `development`/`smtp`; SMTP-відправник |
| `EMAIL_VERIFICATION_TTL_MINUTES`, `PASSWORD_RESET_TTL_MINUTES` | TTL одноразових email-токенів |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` | Необов’язковий SMTP; пароль лише як Render secret |
| `APP_ADMIN_EMAIL` | Необов’язкова адреса адміністратора глобального AI-режиму |
| `WORKER_POLL_SECONDS`, `WORKER_LEASE_SECONDS` | Частота опитування черги та тривалість lease |
| `RUN_WORKER_IN_WEB` | **`true` для одного Render Web Service**; для окремого worker залиште `false` |
| `AI_ENABLED` | **`true`**, аварійне вимкнення генерації — `false` |
| `AI_JOBS_PER_USER_PER_DAY` | Ліміт нових планів на акаунт/UTC-добу (рекомендовано для демо `3`) |
| `MAX_CONCURRENT_AI_REQUESTS` | Максимальна паралельність викликів у процесі |
| `DAILY_BUDGET_USD` | Спільний денний бюджет AI у PostgreSQL |
| `LLM_PROVIDER` | **`openai_compat`** для хмарного API; `mock` для безключового режиму; `ollama` локально; `auto` — автоматичний вибір |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | OpenAI-сумісний endpoint, секретний ключ і model ID |
| `OPENAI_COMPAT_FREE_TIER` | `true` тільки для підтверджено безкоштовного тарифу; інакше `false` і задайте ціни |
| `INPUT_COST_PER_MILLION_TOKENS`, `OUTPUT_COST_PER_MILLION_TOKENS` | Актуальні ціни провайдера для платного режиму |
| `LLM_TIMEOUT_SECONDS`, `LLM_OVERALL_DEADLINE_SECONDS` | Тайм-аут одного запиту та загальний deadline |
| `LLM_MAX_CONTEXT_TOKENS`, `LLM_MAX_OUTPUT_TOKENS` | Ліміти контексту та відповіді |
| `PROVIDER_MAX_RETRIES`, `PROVIDER_RETRY_BASE_DELAY_SECONDS`, `PROVIDER_RETRY_MAX_DELAY_SECONDS` | Межа повторів і backoff |
| `CIRCUIT_BREAKER_FAILURE_THRESHOLD`, `CIRCUIT_BREAKER_RECOVERY_SECONDS` | Поріг та час відновлення circuit breaker |
| `PLAN_CACHE_TTL_SECONDS` | TTL перевіреного кешу планів |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS`, `OLLAMA_OVERALL_DEADLINE_SECONDS` | Необов’язкова локальна/приватна Ollama |
| `GOOGLE_MAPS_API_KEY` | Необов’язковий серверний ключ Places/Routes |
| `NOMINATIM_BASE_URL` | Endpoint резервного пошуку координат місць; за замовчуванням OpenStreetMap Nominatim |
| `RECORDED_MODE`, `RECORDED_PATH` | Offline replay/record fixture; у production лишайте `disabled` |
| `MOCK_FAILURE_MODE`, `MOCK_DELAY_SECONDS` | Тестове відтворення помилок; у production `none` та типова затримка |
| `RENDER_GIT_COMMIT` | Render задає автоматично; інакше commit читається через `git rev-parse` |

Сумісні застарілі назви: `PROVIDER`, `OPENAI_COMPAT_BASE_URL`, `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_MODEL`, `PROVIDER_TIMEOUT_SECONDS`, `OVERALL_DEADLINE_SECONDS`, `MAX_CONTEXT_TOKENS`, `MAX_OUTPUT_TOKENS`. Для нових конфігурацій використовуйте назви `LLM_*`.

### Тести та smoke-перевірка Render

```bash
python -m pytest -q
python eval/run.py --k 3
python scripts/smoke.py https://<сервіс>.onrender.com
```

Smoke перевіряє `/health`, `/health/ready`, відмову без авторизованої сесії, тестовий вхід, створення та polling одного mock-плану, експорт Markdown/JSON і контрольований `422`. При успіху тестовий план і тимчасовий акаунт видаляються; якщо процес перервано до очищення, залишкові тестові дані потрібно видалити з БД.

### Перевірка перед розгортанням і відкат

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
python eval/run.py --k 3
python -m uvicorn tripplanner.main:app --host 127.0.0.1 --port 8000
```

Після deploy перевірте `/health`, Render **Logs** і зовнішній `scripts/smoke.py`. Для відкату в Render відкрийте **Events/Deploys**, виберіть останній робочий deploy та використайте **Rollback**; не відкочуйте/не видаляйте PostgreSQL разом із кодом.

## Локальний запуск

Потрібен Python 3.11 або новіший.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
uvicorn tripplanner.main:app --reload
```

Команда копіює шаблон лише якщо `.env` ще немає, і не перезаписує наявні локальні налаштування. За замовчуванням `LLM_PROVIDER=auto`: без `LLM_API_KEY` застосунок працює на локальному `mock`-провайдері й не викликає зовнішній AI API, а за наявності ключа автоматично переходить на OpenAI-сумісну модель; якщо безкоштовні довідкові API недоступні, застосунок використовує локальний довідник або позначає дані як непідтверджені. Відкрийте `http://127.0.0.1:8000/`; Swagger UI доступний за адресою `http://127.0.0.1:8000/docs`.

### Запуск у Docker

Потрібні Docker Engine і Docker Compose v2:

```powershell
docker compose up --build
```

Демо працює на `http://127.0.0.1:8000`, використовує mock-провайдер і зберігає SQLite та журнали у named volume. Перевірте `/health/ready`. Повний production deployment із PostgreSQL і окремим worker описано в [інструкції розгортання](docs/deployment.md).

Стилі інтерфейсу підключаються як локальний CSS-файл, тому Node.js не потрібен для запуску застосунку. Джерело стилів — SCSS із Tailwind utilities у `frontend/styles.scss`; для перезбірки після редагування стилів потрібен Node.js 18+:

```powershell
npm install
npm run build:css
```

Компіляція оновить `tripplanner/static/css/styles.css`, який обслуговується застосунком за адресою `/assets/css/styles.css`.

Інтерфейс автоматично враховує системну світлу/темну тему; кнопку у верхній панелі можна використати для перемикання, і вибір буде збережено в браузері. У формі валюти можна вибрати популярний код або ввести власний ISO-код із трьох літер (конвертація не виконується), а кнопки тривалості швидко задають дати поїздки. Побажання мають лічильники. За бажанням можна окремо ввімкнути запам’ятовування форми лише на цьому пристрої; паролі та налаштування AI до неї не потрапляють.

На сторінці `/register` створіть обліковий запис, після чого перейдіть на `/login` і увійдіть. Пошта та зовнішня база для локального запуску не потрібні. У формі натисніть «Заповнити приклад: Львів», перевірте заповнені поля, пройдіть кроки «Подорож» → «Побажання» → «Перевірка» та натисніть «Створити план». Черга, генерація й перевірка відображаються за подіями worker.

Інтерфейс має окремі HTML-шаблони в `tripplanner/static/pages/`, стилі в `tripplanner/static/css/styles.css` та ES-модулі в `tripplanner/static/js/app.js` і `tripplanner/static/js/modules/`. Спільна навігація і стилі залишаються однаковими між сторінками; кожен маршрут (`/login`, `/dashboard`, `/trips`, `/new`, `/trips/{id}`) можна відкривати або оновлювати окремо. FastAPI обслуговує всі ресурси з того самого origin, тому окремий CORS-доступ для інтерфейсу не потрібен.

За замовчуванням SQLite зберігає облікові записи, сесії, налаштування й подорожі у `data/tripplanner.sqlite3`; файл не додається до Git. Локальний worker запускається разом із вебзастосунком. Інтерфейс відновлює поточну задачу після оновлення сторінки, а дані переживають перезапуск сервера.

Після входу доступні окремі сторінки: огляд `/dashboard`, список `/trips`, акаунт `/account`, створення `/new` і деталі подорожі `/trips/{id}`. Посилання можна відкривати напряму й оновлювати; активна задача відображається на своїй сторінці та оновлюється в реальному часі.

## Режим AI

**Чому обрано `nvidia/nemotron-3.5-super-vl-120b-a12b`:** за результатами живих прогонів на наборі з 21 кейсу (`docs/passport.md`, `docs/evaluation-report.md`) легші хмарні моделі (`bolt-e4b`, `lightning-30b-a3b`) частіше порушували строгу JSON-схему і доменні правила на багатоденних маршрутах, тоді як локальна `qwen2.5:3b` (Ollama) потребує до 300 с на CPU. `nvidia/nemotron-3.5-super-vl-120b-a12b` із `enable_thinking=false` і компактним `plan-v8` дала `100% pass^3` на `normal`/`negative`/`adversarial` і відкладеному наборі (`held-out`), вкладаючись у `p95 = 43.4 с` без платних бронювальних API.

За замовчуванням `LLM_PROVIDER=auto`: якщо в `.env` є ключ, автоматично використовується OpenAI-сумісна модель; без ключа застосунок працює на локальному mock-провайдері й не викликає зовнішній AI API. Шаблон `.env.example` уже містить NVIDIA NIM endpoint і модель. Для типового NIM free-tier запуску достатньо вставити ключ у `LLM_API_KEY` і перезапустити сервер. Переконайтеся, що у вашому NVIDIA акаунті доступна вказана модель; якщо ні, задайте доступну модель у `LLM_MODEL`. Для іншого OpenAI-сумісного провайдера замініть також `LLM_BASE_URL`. `OPENAI_COMPAT_FREE_TIER=true` використовуйте лише для справді безкоштовного тарифу; для платного тарифу змініть його на `false` і вкажіть чинні ціни токенів.

Mock формує маршрути з перевірених місць у локальних довідниках чотирьох міст; актуальні ціни й наявність не підтверджуються. Для поїздок до семи днів план містить три активності на день, для довших — дві. Дашборд не показує серверні перемикачі генератора: у картці маршруту є компактна позначка походження сформованого плану. Збережений раніше режим акаунта може перевизначати `LLM_PROVIDER` для нових завдань; його можна змінити через API налаштувань, описаний у [документації API](docs/api.md). `APP_ADMIN_EMAIL` потрібен лише для доступу адміністратора до глобального режиму за замовчуванням.

1. Створіть локальний `.env` на основі `.env.example`; файл не додається до Git. Не перезаписуйте наявний `.env`.
2. Для NVIDIA NIM задайте серверні `LLM_API_KEY`, `LLM_BASE_URL` і доступну `LLM_MODEL`; для іншого OpenAI-сумісного API замініть endpoint і модель. Також налаштуйте актуальні ціни або підтверджений `OPENAI_COMPAT_FREE_TIER=true`. Ключ не вводиться у форму чи браузер.
3. Перезапустіть сервер і створіть план. Нові акаунти без збереженого особистого режиму використовують `LLM_PROVIDER`; `mock` працює без ключа. Якщо акаунт уже зберіг власний режим, змініть його через `PUT /api/v1/settings/account-provider` за інструкцією в документації API. Дашборд показує походження плану, але не налаштування сервера.
4. `APP_ADMIN_EMAIL` необов’язковий: він надає адміністратору доступ до API глобальних налаштувань. Особистий вибір акаунта не змінює глобальні налаштування.

Ключ зберігається лише на сервері. Старі назви `PROVIDER` і `OPENAI_COMPAT_*` залишаються сумісними, але для нової конфігурації використовуйте `LLM_*`. У хмарний сервіс передаються напрямок, дати, бюджет, кількість мандрівників та побажання з форми. Режим `memory` залишається тимчасовим; SQLite і PostgreSQL зберігають вибір режиму та історію між запусками.

Для deterministic replay задайте `RECORDED_MODE=replay` і залиште `LLM_PROVIDER=mock`; у `RECORDED_PATH` має вже бути fixture, що збігається з запитом, prompt і версією провайдера. `RECORDED_MODE=record` записує відповіді вибраного провайдера локально, тому для реального provider потрібні його налаштування. Для демонстрації без fixture використовуйте звичайний `mock`.

Для аварійного вимкнення генерації задайте `AI_ENABLED=false` і перезапустіть сервіс; нові запити отримають зрозумілу помилку, а worker не виконає запити, що залишились у черзі. Типовий ліміт — 10 нових планів на користувача за UTC-добу (`AI_JOBS_PER_USER_PER_DAY`); повтор того самого ключа ідемпотентності не витрачає квоту. Шлюз має обмеження паралельності, bounded retry з jitter, circuit breaker і спільний атомарний денний бюджет USD. Стан breaker і lease для єдиного half-open probe зберігаються у спільному store та відображаються в `/health`; лише режим `STORAGE_BACKEND=memory` має процесний scope. Перевірений результат може повторно використовуватися тільки тим самим власником і лише за збігу контексту, моделі, версій промпту/схеми та параметрів; TTL задається `PLAN_CACHE_TTL_SECONDS`.

Події генерації й етапи worker записуються у `APP_LOG_PATH` (типово `logs/app.jsonl`); файли обертаються за розміром і кількістю резервних копій. JSONL містить лише allowlist полів, не включає сирий текст запитів/відповідей, адреси користувачів, секрети чи stack trace. Розмір і кількість файлів задаються `APP_LOG_MAX_BYTES` та `APP_LOG_BACKUP_COUNT`.

### Локальна генерація через Ollama

У застосунку є режим Ollama, який викликає модель локально через OpenAI-сумісний endpoint. Типова перевірена компактна модель — `qwen2.5:3b` (~1,9 ГБ; завантажується командою `ollama pull qwen2.5:3b`).

1. Перевірте значення `OLLAMA_BASE_URL=http://127.0.0.1:11434/v1` та `OLLAMA_MODEL=qwen2.5:3b` у серверному `.env`.
2. Переконайтеся, що Ollama запущена на тому самому комп’ютері/сервері, де працює TripPlanner, і що `ollama list` показує цю модель.
3. Перезапустіть TripPlanner і створіть план. Якщо акаунт має збережений особистий режим, задайте `ollama` через `PUT /api/v1/settings/account-provider`; для акаунта без такого вибору достатньо `LLM_PROVIDER=ollama`.
4. Створіть новий план. На сторінці результату джерелом буде позначено «Локальна модель Ollama».

Для локального режиму не потрібні хмарний API key і ціни токенів. Вартість запитів до провайдера — $0; залишаються електроенергія, використання ресурсів ПК і місце на диску. Для повільнішої локальної генерації встановлено окремий тайм-аут до 300 секунд (`OLLAMA_TIMEOUT_SECONDS`) і загальний ліміт 330 секунд (`OLLAMA_OVERALL_DEADLINE_SECONDS`). Щоб довгі плани вкладалися в контекст локальної моделі, для поїздок понад 7 днів створюються дві стислі активності на день; для коротших — три. Виклики `127.0.0.1` працюють лише якщо застосунок і Ollama на одному хості. Для Docker або віддаленого сервера потрібна доступна з нього приватна адреса; не виставляйте порт Ollama `11434` відкрито в інтернет. Якість і швидкість залежать від моделі та комп’ютера, а сам факт роботи моделі локально не робить відповіді перевіреними фактами. Перевірте [ліцензію Qwen2.5:3b](https://ollama.com/library/qwen2.5:3b), особливо для комерційного використання.

Якщо Ollama або хмарний OpenAI-сумісний провайдер завершує генерацію тимчасовою помилкою або двічі повертає некоректний/повторюваний план, застосунок може показати резервний шаблонний маршрут з окремою позначкою, а не видати його за відповідь моделі. Без налаштованого `GOOGLE_MAPS_API_KEY` блок Google Places/Routes недоступний; відкриті дані OpenStreetMap можуть бути неповними.

Підказки міст і прогноз погоди використовують Open-Meteo; якщо Open-Meteo не знаходить введене місце, координати шукаються через OpenStreetMap Nominatim. Пошук Nominatim виконується лише під час створення плану, кешується та обмежений одним запитом за секунду; джерело можна замінити через `NOMINATIM_BASE_URL`. У результаті показується атрибуція OpenStreetMap. Прогноз доступний максимум на 16 днів; для дат поза цим горизонтом прогнозу немає. Це довідкові дані: готельні ціни/наявність, авіаквитки, вхідні квитки та години роботи поки не підключені. У формі можна вказати місто відправлення, щоб план врахував звідки починається подорож; це ще не пошук авіаквитків.

### Що потрібно для цін і бронювання

Для реальних пропозицій потрібні окремі серверні інтеграції; ключів Google Maps або OpenStreetMap для цього недостатньо. Вибір залежить від країн, де працюватиме сервіс, доступу до партнерської програми, правил показу й того, чи потрібен лише пошук або повне бронювання:

- **Авіаквитки:** [Amadeus Self-Service Flight Offers Search](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-offers-search) та пошук аеропортів/міст. Для продажу квитка перевірте окремі вимоги Amadeus до ticketing/production access; пошуковий API сам по собі не гарантує можливість оформити бронювання.
- **Готелі:** [Expedia Rapid Lodging](https://developers.expediagroup.com/rapid/lodging) (пошук, тарифи, перевірка ціни та бронювання) або [Booking.com Demand API](https://developers.booking.com/demand/docs/open-api/demand-api) (потрібні партнерський доступ та облікові дані). Не можна показувати ціни як підтверджені без перевірки доступності й тарифу перед переходом/бронюванням.
- **Квитки на екскурсії та активності:** партнерський API/affiliate-доступ [Viator](https://partnerresources.viator.com/) або [GetYourGuide](https://www.getyourguide.supply/); доступність, ціна й умови залежать від партнера та регіону.
- **Маршрути, мапа та довідка міста (безкоштовно без ключів):** інтерактивна мапа [Leaflet](https://leafletjs.com/) + OpenStreetMap прямо на сторінці плану, орієнтовна піша дистанція через [OSRM](https://project-osrm.org/), опис і фото міста з [Wikipedia](https://www.mediawiki.org/wiki/API:REST_API), державні свята через [Nager.Date](https://date.nager.at/) та довідка країни з [REST Countries](https://restcountries.com/). За наявності `GOOGLE_MAPS_API_KEY` додатково працюють [Google Places API (New) і Routes API](https://developers.google.com/maps/documentation/routes).
- **Курс валют (без ключів):** офіційний курс НБУ для `UAH` (`bank.gov.ua`) та [Frankfurter](https://www.frankfurter.app/) для інших валют; це не курс картки/банку й не гарантія кінцевої вартості.
- **Експорт і дорожні інструменти:** календар `.ics` (`GET /api/v1/jobs/{job_id}/export?format=ics`), копіювання плану для месенджерів і чеклист речей у дорогу, що зберігається в браузері.

Жодна інтеграція не гарантує однакове покриття всіх країн. Перед production потрібно отримати sandbox/production credentials, прийняти умови партнера, налаштувати ліміти та зберігати ключі лише в серверних змінних середовища. Ключі не вставляйте в браузер або репозиторій. Коли буде обрано постачальників авіа, готелів і активностей, можна додати окремі адаптери, результати пошуку, перевірку актуальної ціни та безпечні посилання на бронювання.

### Google Places та пішохідні маршрути

Щоб увімкнути окремий блок популярних місць і піший маршрут у готовій подорожі:

1. Створіть Google Cloud project, увімкніть billing та APIs **Places API (New)** і **Routes API**.
2. Створіть API key, обмежте його цими двома APIs і відповідними IP-адресами серверів.
3. Додайте `GOOGLE_MAPS_API_KEY` до локального `.env` на основі [.env.example](.env.example) і перезапустіть сервер.
4. Налаштуйте квоти й бюджетні сповіщення в Google Cloud; вартість залежить від запитаних полів та чинних тарифів Google Maps Platform.

Ключ використовується лише на сервері. Google Places/Routes завантажуються окремо для сторінки готової подорожі: ці відповіді не передаються AI та не записуються до SQLite/PostgreSQL. Показується до п’яти популярних місць і оптимізований пішохідний маршрут між ними; це не розклад зупинок кожного дня. Оптимізація waypoint може мати вищу вартість за тарифом Google Routes API. Якщо ключа немає або Google API недоступний, форма й наявні дані OpenStreetMap продовжують працювати.

## Перевірки

```bash
python -m pytest
python eval/run.py --k 3
```

Тести й eval за замовчуванням працюють без реальних AI-запитів. Порівняння збережених eval-звітів описано в [документації оцінювання](docs/evaluation.md). Для Ollama задайте `OLLAMA_BASE_URL` і встановлену `OLLAMA_MODEL`, а потім виберіть її у своєму акаунті. Щоб автоматично використовувати хмарний OpenAI-сумісний endpoint як глобальний режим за замовчуванням, задайте `LLM_PROVIDER=openai_compat`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` і актуальні ціни токенів (або `OPENAI_COMPAT_FREE_TIER=true` для безкоштовного ліміту). Працюють NVIDIA NIM (`https://integrate.api.nvidia.com/v1`), Groq (`https://api.groq.com/openai/v1`), Google Gemini OpenAI-compat (`https://generativelanguage.googleapis.com/v1beta/openai/`), OpenRouter `:free` (`https://openrouter.ai/api/v1`) та інші сумісні сервіси; точний model ID і ліміти звіряйте у вибраного провайдера. Приклад наведено у файлі [.env.example](.env.example).

## Безкоштовний PostgreSQL для демо: Neon

Neon — варіант безкоштовного PostgreSQL для навчального демо. За поточною офіційною сторінкою тарифів Free має до 100 CU-hours і 1 GB на проєкт, до 20 GB на акаунт; база автоматично засинає після 5 хвилин бездіяльності. Це може додати затримку першого запиту, а квоти та умови тарифу можуть змінюватися. Neon надає лише базу: для вебсервісу та окремого worker потрібен хостинг.

1. Створіть проєкт у [Neon](https://neon.com/) і виберіть регіон поблизу хостингу застосунку.
2. У Dashboard натисніть **Connect** і скопіюйте pooled connection string; використовуйте його як є, включно з параметрами SSL. Документація: [Connect from any app](https://neon.com/docs/connect/connect-from-any-app). Не надсилайте рядок у чат і не додавайте до Git.
3. Скопіюйте `.env.example` у `.env` та задайте `STORAGE_BACKEND=postgres`, `DATABASE_URL=<connection string>`, `APP_ENV=development` для локального тесту.
4. У першому терміналі запустіть API, у другому — worker:

```bash
# Термінал 1 (в активованому .venv): HTTP-сервер
python -m uvicorn tripplanner.main:app --host 127.0.0.1 --port 8000

# Термінал 2 (в активованому .venv): фоновий обробник задач
python -m tripplanner.worker
```

Термінал worker залишається зайнятим — це нормально: процес працює у фоні й чекає на нові задачі. Після підключення з’явиться повідомлення `PostgreSQL job worker is ready and waiting for jobs`; готовий маршрут з’явиться у браузері, а не в терміналі worker. Під час обробки worker виводить етапи задачі. Якщо повідомлення про готовність не з’явилося, перевірте помилки підключення, `DATABASE_URL` і доступність PostgreSQL.

Для production додайте `APP_ENV=production` і `SESSION_COOKIE_SECURE=true` та передавайте `DATABASE_URL` у secret manager платформи. Окремо перевірте бюджет і правила зберігання даних у провайдера.

## PostgreSQL і окремий worker

На обраному хостингу створіть web і worker сервіси з одного Docker-образу та додайте до **обох сервісів** ті самі змінні:

- `APP_ENV=production`
- `STORAGE_BACKEND=postgres`
- `DATABASE_URL` — приватний connection string Neon або іншої PostgreSQL-бази; не додавайте його до репозиторію.
- `SESSION_COOKIE_SECURE=true`
- `LLM_PROVIDER=mock` для безкоштовного тесту або конфігурація `LLM_PROVIDER=openai_compat` з актуальними цінами й секретним ключем.

Команда вебсервісу:

```text
uvicorn tripplanner.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips=* --no-access-log
```

Створіть другий worker-сервіс із цього самого репозиторію та спільними змінними, але задайте команду:

```text
python -m tripplanner.worker
```

Схема створюється ідемпотентно під час запуску вебзастосунку й worker. Вебсервіс приймає запити та SSE, worker виконує задачі; обидва мають бачити ту саму PostgreSQL-базу. Перевірте `/health/ready` і пройдіть шлях створення/перезапуску на тестовому деплої.

Поточний демо-сервіс розгорнуто на Render + Neon PostgreSQL за адресою [https://tripplanner-ai-8f3n.onrender.com](https://tripplanner-ai-8f3n.onrender.com) (`/health` повертає `200 OK`, `storage: "postgres"`, `prompt_version: "plan-v8"`, `ai_mode: "live"`, `model: "nvidia/nemotron-3.5-super-vl-120b-a12b"`, `circuit_breaker: closed`; зовнішній `scripts/smoke.py` пройшов успішно). Окремо для надсилання листів відновлення пароля в production налаштовується SMTP і підтверджена адреса відправника.

## Безкоштовна SMTP-пошта для транзакційних листів

Для листів підтвердження та відновлення пароля можна налаштувати [Brevo SMTP](https://developers.brevo.com/docs/smtp-integration). У Brevo відкрийте **Settings → SMTP & API → SMTP**, скопіюйте SMTP login і створіть SMTP key. У `.env` задайте `EMAIL_BACKEND=smtp`, `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`, `SMTP_USERNAME`, `SMTP_PASSWORD` (саме SMTP key), `SMTP_STARTTLS=true`, `EMAIL_FROM` з підтвердженим відправником і публічний `PUBLIC_BASE_URL`.

Не підміняйте SMTP key ключем Brevo API. Офіційна SMTP-документація дозволяє 587/2525 для STARTTLS або 465 для TLS. Free-план рекламується як безкоштовний, однак поточна статична сторінка тарифів не показує чітко денний ліміт для transactional SMTP; перевірте дозволену кількість листів і доступність SMTP у своєму кабінеті перед production. Не вважайте заявлені 300 листів/день гарантованим SLA.

Офлайн-оцінювання (без HTTP і реального API). Результати зберігаються в каталозі `eval/runs/`, який ігнорується Git:

```bash
python eval/run.py --k 3
```

Для керованого відтворення або запису використовуйте `RECORDED_MODE=replay|record|passthrough`. Режим `record` локально зберігає хеш ключа та згенеровану відповідь. Використовуйте лише синтетичні дані й не публікуйте каталог `recordings/`.
