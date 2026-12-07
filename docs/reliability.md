# Надійність і контроль витрат

## Межі надійності

Вебзастосунок перевіряє запит, створює довговічну задачу та повертає `202 Accepted`. Worker обробляє задачу з lease, записує фактичні етапи, а результат зберігається лише після перевірки. SQLite використовується локально; production потребує PostgreSQL, спільного для web і worker. `GET /health`, `/health/live` і `/health/ready` розділяють стан застосунку, процесу й сховища.

Для публічного Render URL сторінки входу/реєстрації, `/health` і статика відкриті, а API даних і генерації захищені сесійною автентифікацією. `AI_ENABLED`, ліміт користувача, денний бюджет і circuit breaker мають залишатися активними.

## Карта зовнішніх залежностей і збоїв

| Залежність | Режим збою | Як виявляється | Що робить код | Що бачить користувач | Код помилки | Як відтворити |
|---|---|---|---|---|---|---|
| **Хмарний LLM (`OpenAICompatProvider`, NVIDIA NIM)** | Timeout, HTTP 429, 5xx, невалідний JSON або порушення доменних правил | `asyncio.timeout` (`LLM_TIMEOUT_SECONDS=30s`, `LLM_OVERALL_DEADLINE_SECONDS=45s`), HTTP-статус, `PlanDraft.model_validate_json`, `validate_plan_draft` | Bounded retry лише для timeout/429/5xx із backoff+jitter+`Retry-After`; для `invalid_output` — 1 повтор із конкретним validation feedback; circuit breaker (`3` збої → `open` на `30s`); деградація на позначений `fallback` (якщо налаштовано) або контрольована помилка | Повідомлення про тимчасову недоступність/ліміт із кнопкою «Повторити» або план із явною позначкою `fallback` | `provider_timeout` (504), `rate_limited` (429), `provider_unavailable` (503), `invalid_output` (502) | `MOCK_FAILURE_MODE=timeout\|rate_limit\|unavailable\|invalid_json` або `tests/test_providers.py`, `tests/test_orchestrator.py` |
| **Локальний LLM (`OllamaProvider`, `qwen2.5:3b`)** | Повільний CPU, процес вимкнений, повторюваний план | `OLLAMA_TIMEOUT_SECONDS=300s`, `OLLAMA_OVERALL_DEADLINE_SECONDS=330s`, `validate_plan_draft` | 1 повтор із feedback, потім детермінований `MockProvider` із `source="fallback"` (ніколи не маскується під модель) | Позначка «Резервний маршрут» із поясненням | `provider_timeout` / `source="fallback"` | Вимкнути Ollama або `tests/test_orchestrator.py::test_ollama_timeout_uses_labeled_fallback` |
| **Open-Meteo (geocoding, forecast, archive)** | Timeout, 5xx, горизонт > 16 днів | Тайм-аут клієнта, перевірка покриття всіх дат | Fallback координат на Nominatim; якщо прогнозу немає — додає `live_weather` у `missing_data`, забороняє вигадувати погоду | Позначка відсутності живого прогнозу, кліматична довідка (якщо є) | Не блокує сценарій (`missing_data`) | Дати > 16 днів або `tests/test_live_travel.py` |
| **OpenStreetMap Overpass / Nominatim** | 429 / повільна відповідь / порожні POI | Тайм-аут клієнта, rate-limit `1 req/s` для Nominatim, кеш геокодингу | Fallback на локальний перевірений `city_guides` (Прага, Барселона, Краків, Львів); без перевірених місць модель не має права їх вигадувати | Маршрут із перевірених офлайн-точок або `503 location_search_unavailable` у пошуку міста | `location_search_unavailable` (503) для пошуку | `tests/test_live_travel.py` (`httpx.MockTransport` із `503`) |
| **Frankfurter / НБУ (курси валют)** | Timeout, 5xx, непідтримувана валюта | Тайм-аут / статус HTTP | Залишає `budget_conversion=None`, обов’язково вимагає `currency_conversion` у `missing_data` | Бюджет без конвертації + позначка відсутності курсу | Не блокує сценарій (`missing_data`) | `tests/test_live_travel.py` |
| **REST Countries / Wikipedia / Nager.Date / OSRM** | Timeout, 404, 5xx | Ізольовані `try/except` на кожен адаптер | Необов’язкові довідкові блоки пропускаються без падіння генерації | План відображається без відповідної довідкової картки | Не блокує сценарій | `tests/test_live_travel.py` |
| **Google Places / Routes API (опційно)** | Відсутній ключ, 403/429/5xx | Перевірка `GOOGLE_MAPS_API_KEY`, статус HTTP | Повертає контрольований `503`, не впливає на основну генерацію й не передає дані в LLM | Повідомлення про недоступність блоку Google Maps, OSM-мапа працює далі | `maps_not_configured` (503), `maps_provider_unavailable` (503) | Запит без `GOOGLE_MAPS_API_KEY` або `tests/test_google_maps.py` |
| **SQLite / PostgreSQL (сховище, черга, бюджет, breaker)** | Втрата з’єднання, падіння worker, конфлікт версій | `/health/ready`, lease expiration (`WORKER_LEASE_SECONDS=90s`), `expected_version` | `/health/ready` → `503`; задача з простроченим lease стає `interrupted` без автоповтору AI; редагування з застарілою версією → `409` | Статус `interrupted` з кнопкою нового запиту або пропозиція оновити версію | `plan_version_conflict` (409), `503` на `/health/ready` | `tests/test_worker.py`, `tests/test_api.py` |

## Розрахунок найгіршого часу виконання (Worst-Case Budget)

- Типовий хмарний режим: `LLM_TIMEOUT_SECONDS=30s`, `PROVIDER_MAX_RETRIES=1` (затримка backoff `0.25s..2s` + jitter), загальний `LLM_OVERALL_DEADLINE_SECONDS=45s`.
- Навіть за одного повтору шлюзу (`ProviderGateway`) або одного повтору валідації (`PlanOrchestrator`) запит жорстко обрізається загальним `request_deadline` (`<= 45s` для хмарного режиму, `<= 330s` для локальної Ollama), а при відкритому circuit breaker відхиляється миттєво (`< 5ms`) без витрати квоти та бюджету.

## Захист зовнішнього виклику

- `AI_ENABLED=false` блокує нові запити та виконання задач, які ще очікують у черзі.
- `AI_JOBS_PER_USER_PER_DAY` обмежує кількість нових задач користувача на UTC-добу. `Idempotency-Key` дозволяє безпечно повторити запит без повторної задачі.
- `MAX_CONCURRENT_AI_REQUESTS` обмежує паралельні виклики в межах процесу worker.
- `LLM_TIMEOUT_SECONDS` обмежує один виклик; `LLM_OVERALL_DEADLINE_SECONDS` задає загальний deadline. Для Ollama є окремі `OLLAMA_TIMEOUT_SECONDS` і `OLLAMA_OVERALL_DEADLINE_SECONDS`.
- `PROVIDER_MAX_RETRIES` обмежує повтори тимчасових помилок timeout, unavailable і 429. Повтор враховує `Retry-After`, максимальну затримку та jitter; некоректний результат не повторюється через gateway, а проходить максимум одну повторну генерацію з feedback оркестратора.
- Circuit breaker має стани `closed`, `open` і `half_open`. У SQLite/PostgreSQL стан і lease probe спільні для web/worker та видимі через `/health`; memory backend має лише процесний scope.
- `DAILY_BUDGET_USD` — спільна межа резервування вартості. Перед викликом резервується оцінка з лімітів токенів і налаштованих тарифів. Встановлюйте актуальні тарифи конкретної моделі; `OPENAI_COMPAT_FREE_TIER=true` припускає нульову тарифну вартість і має застосовуватися лише до підтверджено безкоштовного облікового запису.
- Для confirmed free-tier резервована вартість може бути нульовою; у такому разі від надмірного використання все одно захищають акаунт-сесії, per-user добовий ліміт і `AI_ENABLED`. Не позначайте платний endpoint як free-tier.

## Деградація та повторний запуск

За тимчасового збою Ollama або OpenAI-сумісного провайдера застосунок може повернути локальний перевірений mock-план із джерелом `fallback`. Це не видається за відповідь моделі. `mock` не викликає AI API; поза локальними довідниками може відхилити маршрут, якщо немає перевірених місць. `recorded` працює лише за наявності запису, який збігається з запитом, prompt і provider fingerprint.

Якщо worker втратив lease або процес зупинився, задача стає `interrupted`. Автоматичного повторного AI-виклику немає. Користувач може перевірити збережений стан і явно створити нову задачу. Скасування не зберігає результат, якщо воно оброблене до фінального запису.

## Кеш і спостережуваність

Кеш зберігає лише перевірений структурований результат; ключ містить `owner_id`, контекст, provider/model, версії промпту й схеми та параметри генерації. TTL керується `PLAN_CACHE_TTL_SECONDS`; редагування плану створює нову ревізію і не змінює первісний ключ кешу.

`APP_LOG_PATH` містить ротаційний JSONL із суворим allowlist і типізованою перевіркою полів. Сирі запити/відповіді, email, ключі, токени сесій, stack trace і довільний текст не записуються в цей файл. `APP_LOG_MAX_BYTES` та `APP_LOG_BACKUP_COUNT` обмежують розмір і кількість резервних файлів. Записи `recorded` — окремі локальні test fixtures, а не телеметрія; використовуйте тільки синтетичні дані та не публікуйте каталог `recordings/`.

SSE-відповідь має `Cache-Control: no-cache` і `X-Accel-Buffering: no`. Клієнт паралельно опитує job status кожні 5 секунд, тому стан оновлюється і в разі буферизації SSE-проксі. У production allowlisted JSON-події також пишуться в `stdout` для Render Logs; access log вимкнений командою запуску.

Render Free може засинати після простою, а файлова система сервісу ефемерна. Production вимагає PostgreSQL: акаунти, сесії, задачі, квоти й денний бюджет зберігаються у БД, але локальні логи, кеші процесу та тимчасові файли не є довговічними. Після втрати lease worker позначає задачу `interrupted` і не повторює запит автоматично.

## Перевірка збоїв

```powershell
python -m pytest tests\test_providers.py tests\test_orchestrator.py tests\test_worker.py tests\test_observability.py -q
```

Для ручної демонстрації контрольованих помилок встановіть у локальному `.env` один із `MOCK_FAILURE_MODE=delay|timeout|rate_limit|unavailable|invalid_json|stream_interrupted`, перезапустіть сервер і створіть задачу. Поверніть `MOCK_FAILURE_MODE=none` після перевірки. Ці режими не вимагають мережі або AI-ключа.

## Відомі межі

Паралельний ліміт задається на процес, тому для горизонтального масштабування потрібен єдиний worker або розподілений semaphore. Денний бюджет у SQLite/PostgreSQL спільний між процесами, але це консервативна оцінка до виклику, а не білінг провайдера. Відкриті безкоштовні довідкові API не мають SLA. Реальні production навантажувальні тести, керований PostgreSQL і cloud failover у цьому репозиторії не запускалися.
