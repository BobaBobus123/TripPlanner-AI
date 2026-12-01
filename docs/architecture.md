# Архітектура TripPlanner AI

## Контекст

TripPlanner створює структуровані чернетки маршрутів. Користувач входить, формує запит, отримує фактичні етапи обробки та повертається до збереженого результату. Без ключів Open-Meteo надає геокодування, прогноз і можливу історичну кліматичну довідку; OpenStreetMap Nominatim резервно знаходить координати довільніших місць, а Overpass надає довідкові точки поблизу; REST Countries і Frankfurter — валюту країни та датований довідковий курс. Nominatim викликається лише під час створення плану, має кеш, обмеження одного запиту за секунду й налаштовуваний endpoint. Локальний довідник лишається офлайн-запасним варіантом для чотирьох міст. Жодне з цих джерел не підтверджує ціни, наявність або квитки.

```mermaid
flowchart LR
    User[Мандрівник] -->|HTTPS / браузер| Web[FastAPI + HTML]
    Web -->|Cookie-сесія + CSRF| Auth[Автентифікація]
    Web -->|202 / статус / SSE| Jobs[API задач]
    Jobs --> Planning[TripPlanningService]
    Planning -->|owner checks / use cases| DB[(SQLite локально / PostgreSQL production)]
    Worker[Фоновий worker] -->|claim / lease / події| DB
    Worker -->|структурований запит| Gateway[ProviderGateway: deadline / retry / semaphore / breaker]
    Gateway --> Provider[Провайдер маршрутів]
    Provider -->|чернетка| Worker
    Web -->|підказки напрямків| Geo[Open-Meteo Geocoding]
    Worker -->|геокодування / погода / POI / FX| Travel[Open-Meteo + Nominatim fallback + Overpass + REST Countries + Frankfurter]
    Web -->|свіжий запит після завершення плану| MapsAPI[Google Places + Routes]
    Worker -->|валідація / план / завершення| DB
    Web -->|SSE та відновлення стану| User
```

Локально `STORAGE_BACKEND=sqlite` зберігає облікові записи, сесії, завдання, події й плани у файлі та запускає worker у процесі вебзастосунку. Для production вебзастосунок і окремий worker використовують спільний PostgreSQL через `DATABASE_URL`.

## Потік запиту

1. `AuthService` створює обліковий запис із Argon2-хешем пароля. Після успішного входу створюється серверна сесія; підтвердження пошти не є обов’язковим.
2. FastAPI перевіряє `PlanRequest`, стан `AI_ENABLED`, добову квоту користувача, генерує fingerprint і атомарно створює завдання за унікальністю `(user_id, idempotency_key)`.
3. Worker забирає чергу через `FOR UPDATE SKIP LOCKED`, записує lease та подію `preparing`.
4. Оркестратор перевіряє owner-scoped кеш; за cache miss ProviderGateway застосовує спільний семафор, deadline, обмежені retry та circuit breaker. Його стан і lease єдиного half-open probe атомарно зберігаються у спільному сховищі API та worker. Текст моделі не віддається через SSE.
5. Транзакція зберігає план і переводить задачу в `completed`. Скасування синхронізується блокуванням рядка, тому пізній результат не перезаписує `cancelled`.
6. SSE читає журнал `job_events`, підтримує `Last-Event-ID`, heartbeat і перепідключення. API статусу є джерелом відновлення після оновлення сторінки.
7. Після втрати lease активна задача позначається `interrupted`, а не запускається повторно: повторний платний виклик без згоди користувача не виконується.
8. Пошук підказок міст виконується через автентифікований `GET /api/v1/destinations/search`; при помилці зовнішнього геокодера користувач може ввести назву вручну.
9. Після завершення плану браузер запитує `GET /api/v1/jobs/{job_id}/google-maps`. Сервер перевіряє власника, запитує до п’яти місць у Places API (New) і будує один піший маршрут у Routes API. Google-відповідь не передається AI та не записується до плану чи бази даних.

## Контейнери й протоколи

```mermaid
flowchart TB
    Browser[Браузер: український інтерфейс] -->|JSON, Cookie, CSRF| API[FastAPI]
    Browser -->|DEMO_TOKEN → HttpOnly demo cookie| API
    Browser -->|SSE / Last-Event-ID| API
    API --> Auth[AuthService / Argon2]
    API --> Store[TripPlannerStore]
    Worker[python -m tripplanner.worker] --> Store
    Store --> SQLite[SQLiteTripPlannerStore: локально]
    Store --> Postgres[PostgresTripPlannerStore: Neon or PostgreSQL]
    Worker --> Orchestrator[PlanOrchestrator]
    Orchestrator --> Gateway[ProviderGateway]
    Gateway --> Provider[PlanProvider]
    Orchestrator --> Cache[Owner-scoped plan cache]
    Web -->|edit / export| Plans[Plan API]
    Plans -->|owner check / revision transaction| DB
    Provider --> Mock[MockProvider]
    Provider --> Compat[OpenAI-сумісний провайдер]
    Settings[Змінні середовища] --> API
    Settings --> Worker
```

Контролер не імпортує SDK провайдера й не довіряє `X-Owner-ID`. Сховище зберігає лише хеші сесійного bearer-токена; запити власника обмежуються перевіреним `user_id`. У production API-дані додатково закриті `DEMO_TOKEN`: вебформа обмінює його на HttpOnly cookie, а CLI може передати `X-Demo-Token`; порівняння секрету виконується через `secrets.compare_digest`. Health, login/register UI та статика відкриті. CSRF-токен повертається тільки після входу або через same-origin endpoint `/auth/me` і потрібен для всіх автентифікованих змінювальних запитів.

`TripPlanningService` ізолює прикладні сценарії створення задачі, quota/idempotency, owner-scoped читання, редагування з optimistic concurrency, ревізії, скасування, створення окремого варіанта з початкового запиту та видалення лише термінальних задач. FastAPI-контролер відповідає за HTTP-заголовки, статуси, error envelope, залежності авторизації й SSE; транзакції та збереження залишаються за `TripPlannerStore`.

## Межі та відомі обмеження

- Argon2, випадкові сесії, відкликання, CSRF/origin-перевірка та обмеження частоти входу реалізовані.
- Реєстрація не вимагає SMTP чи підтвердження пошти. Відновлення пароля використовує одноразовий хешований токен і відкликає сесії; видалення акаунта повторно перевіряє пароль і каскадно видаляє всі особисті дані та історію.
- Worker використовує lease й не повторює перервані задачі автоматично.
- У Render one-process demo worker працює всередині Web Service (`RUN_WORKER_IN_WEB=true`); ініціалізація PostgreSQL-схеми та режиму провайдера ідемпотентна. Прострочений lease після restart переводить задачу в `interrupted`, а не запускає повторний платний запит.
- `GET /health` повертає commit hash, версію prompt, активний режим/модель і breaker state без виклику моделі або секретів. У production allowlisted події надходять у stdout для Render Logs; довільні повідомлення та traceback не проходять у цей канал.
- CORS за замовчуванням вимкнений для same-origin UI; `CORS_ALLOWED_ORIGINS` приймає лише явний список origin, wildcard `*` заборонено.
- Редагування плану відбувається через прикладний API з optimistic concurrency `expected_version`; SQLite/PostgreSQL транзакційно записує незмінний знімок кожної ревізії, а історія та експорт ізольовані за власником.
- `AI_ENABLED`, добова квота користувача, спільний денний бюджет USD, семафор, обмежені retry/backoff і circuit breaker обмежують генерацію. Бюджет, кеш і стан breaker із lease half-open probe зберігаються у спільному сховищі; `/health` показує це спільне значення для SQLite/PostgreSQL та процесне — лише для `STORAGE_BACKEND=memory`.
- Кеш містить лише перевірену структуру плану, ізолюється за власником, ключує контекст, провайдера/модель, версії промпту/схеми й параметри генерації та має TTL.
- Події worker та AI записуються в ротаційний JSONL через суворий allowlist; повідомлення, stack trace, секрети й персональні дані не серіалізуються.
- Open-Meteo прогнозує погоду максимум на 16 днів; публічні дані Overpass можуть бути неповними й не є готельним інвентарем чи перевіркою доступності.
- OpenStreetMap Nominatim використовується як резервний геокодер тільки при створенні плану, не для autocomplete. Запити кешуються та обмежуються одним на секунду; у результаті відображається атрибуція OpenStreetMap. Для більшого навантаження потрібен власний/керований геокодер через `NOMINATIM_BASE_URL`.
- Промпт `plan-v7` і схема Pydantic вимагають окремі поля місця, блоку часу, дії, відповідності інтересу й логістики; сервер відхиляє активність, якщо точна назва відсутня в перевірених POI/локальному довіднику або блок часу не заданий у новій генерації.
- Архів Open-Meteo може повернути історичну норму 1991–2020 для далеких дат; UI не називає її прогнозом. Frankfurter надає лише курс для конвертації загального бюджету, а додаток розподіляє його як денний ліміт, не як фактичну оцінку витрат.
- Офлайн-довідник охоплює Прагу, Барселону, Краків і Львів; для інших міст без мережі застосунок не має гарантованого локального каталогу. Публічні API працюють без ключів, але не мають SLA та можуть бути обмежені.
- Google Places/Routes працює лише із серверним `GOOGLE_MAPS_API_KEY`; response формується на запит сторінки та залишається поза постійним сховищем. Потрібно дотримуватися правил атрибуції та зберігання Google Maps Platform.
- Актуальні авіаквитки, бронювання готелів і платні екскурсії ще не підключені; для них потрібні окремі партнерські API та серверні ключі.
- SQLite зберігається між перезапусками процесу; у production конфігурація вимагає PostgreSQL.
- Render Free має ефемерну файлову систему й засинає після простою. PostgreSQL зберігає задачі та квоти, а локальні логи/тимчасові файли не є довговічними.
- Інтерфейс не показує штучні відсотки. Повідомлення етапу створюється лише фактичним кодом worker/orchestrator.
- Реальні інтеграційні тести з керованим PostgreSQL і браузерні автоматизовані e2e ще потребують середовища/налаштування; локальні API та ручний браузерний сценарій перевіряються окремо.

Початковий файл діаграм: [docs/diagrams/architecture.mmd](diagrams/architecture.mmd).
