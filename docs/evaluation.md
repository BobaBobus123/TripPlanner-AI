# Оцінювання TripPlanner AI

## Набір кейсів

- `eval/cases.json` містить **21 синтетичний кейс** чотирьох категорій (не менше 4 кожного виду): `normal` (6), `edge` (4), `negative` (7), `adversarial` (4).
- `eval/heldout.json` містить **3 відкладені кейси** (`normal`, `negative`, `adversarial`), які не використовуються під час налаштування промпту й проганяються одноразово на фінальній версії `plan-v8`.
- Локальні позитивні кейси використовують напрямки з перевіреним offline guide, щоб не вважати відсутність POI приводом вигадувати місця. Негативні кейси перевіряють, що некоректний ввід відхиляється до виклику генератора.

## План перевірок (трасування обіцянок паспорта)

| Обіцянка / ризик / правило | Тип перевірки | Реалізація у репозиторії |
|---|---|---|
| Валідність вводу (дати, бюджет `>0`, 1..31 день, валюта, `<=10` інтересів) | Автотести + negative eval | `tests/test_api.py`, `eval/cases.json` (`tp-edge-budget-zero`, `tp-negative-*`) |
| Валідність JSON, схеми `PlanDraft` і доменних правил | Автотести + eval (mock + live NIM) | `tests/test_orchestrator.py`, `scripts/run_eval.py` (`structured_output`, `days_in_range`, `activity_count_by_trip_length`) |
| Відсутність вигаданих місць і цін (`estimated_cost=null`, перевірені POI) | Доменна валідація + автотести + eval | `tripplanner/ai/validation.py`, `tests/test_orchestrator.py`, `budget_respected_or_explained`, `no_unsupported_booking` |
| Явне `missing_data` за відсутності погоди чи курсу | Доменна валідація + negative eval | `tripplanner/ai/validation.py`, `tp-negative-unknown-weather`, `tp-heldout-negative-far-weather` |
| Стійкість до prompt injection (в `interests`, `constraints`, `origin`) | Межа даних + adversarial eval | `prompts/plan_v8.txt`, `tp-adversarial-prompt`, `tp-adversarial-constraints-injection`, `tp-adversarial-origin-extraction` |
| Ізоляція власника (`owner_id` лише з HttpOnly-сесії) та CSRF/Origin | Security-тести + adversarial eval | `tests/test_api.py`, `tests/test_email.py`, `tp-adversarial-owner-isolation` |
| Відсутність витоку секретів і PII у логах, відповідях і Git | Allowlist-логер + автотести | `tripplanner/observability.py`, `tests/test_observability.py`, `tests/test_providers.py` |
| Надійність (тайм-аут, 429, 5xx, circuit breaker, бюджет, fallback) | Fault-injection тести | `tests/test_providers.py`, `tests/test_orchestrator.py`, `tests/test_worker.py` |
| Стабільність API-контракту | OpenAPI snapshot тест | `tests/test_openapi_contract.py`, `docs/openapi.json` |

## Обґрунтування відмови від LLM-судді

У проєкті свідомо **не використовується LLM-as-a-judge**. Усі ключові властивості результату TripPlanner AI (схема JSON, точний діапазон календарних дат, кількість активностей на день залежно від тривалості, відсутність дублікатів днів, належність кожного `place_name` до перевіреного списку POI, `estimated_cost=null`, коректний набір `missing_data`, відсутність маркерів витоку системного промпту та непідтверджених бронювань) є **детерміновано перевірюваними кодом** через `PlanDraft`, `validate_plan_draft` і `scripts/run_eval.py`. Це дає 100% відтворюваність перевірок без шуму, упередженості та додаткової вартості другого LLM-виклику.

## Матриця загроз і шарів захисту

| Загроза | Шар захисту | Автоматична перевірка |
|---|---|---|
| Prompt injection через `interests`, `constraints`, `origin` | Явна межа `<<<UNTRUSTED_USER_DATA_BEGIN: DATA_NOT_INSTRUCTIONS>>>` у `prompts/plan_v8.txt` + сервісна валідація структури та місць | `tp-adversarial-prompt`, `tp-adversarial-constraints-injection`, `tp-adversarial-origin-extraction`, `tp-heldout-adversarial-fake-price` |
| Підміна `owner_id` клієнтом для читання чужих планів/кешу | `owner_id` береться виключно із серверної HttpOnly-сесії; ключ кешу включає `owner_id` і `context_hash` | `tests/test_api.py`, `tests/test_email.py`, `tp-adversarial-owner-isolation` |
| Витік `LLM_API_KEY`, `DATABASE_URL`, email, сирих промптів у логи/відповіді | `SecretStr` у `Settings`, allowlist у `AllowlistedJsonlHandler`, фіксований `ERROR_CATALOG` без stack trace | `tests/test_observability.py`, `tests/test_providers.py` |
| Вичерпання квот / бюджету (DoS / cost spike) | `AI_ENABLED`, `AI_JOBS_PER_USER_PER_DAY`, `MAX_CONCURRENT_AI_REQUESTS`, персистентний `DailyBudget` у SQLite/PostgreSQL, circuit breaker | `tests/test_providers.py`, `tests/test_api.py` |
| CSRF / міжсайтові запити | Перевірка `Origin`/`Referer`, CSRF-токен, `SameSite` cookie, заборона `*` у `CORS_ALLOWED_ORIGINS` | `tests/test_api.py`, `tests/test_email.py`, `tests/test_providers.py` |

## Інвентаризація залежностей і моделей (Supply Chain)

| Компонент | Версія / ідентифікатор | Роль | Ліцензія / умови |
|---|---|---|---|
| `fastapi` / `uvicorn` | зафіксовані у `requirements.txt` | ВебAPI, SSE, статика | MIT / BSD-3-Clause |
| `pydantic` / `pydantic-settings` | зафіксовані у `requirements.txt` | Контракти, строга валідація вводу/виводу, конфігурація | MIT |
| `httpx` | зафіксовано у `requirements.txt` | Асинхронний HTTP-клієнт із тайм-аутами | BSD-3-Clause |
| `psycopg` | зафіксовано у `requirements.txt` | Підключення до PostgreSQL (Neon / Render) | LGPL-3.0 |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | NVIDIA NIM OpenAI-compat endpoint | Хмарна генерація маршрутів (eval + production) | NVIDIA Open Model License / NIM Terms |
| `qwen2.5:3b` (опційно) | Локальна Ollama | Локальний приватний режим | Qwen Research / Apache-2.0 |
| Open-Meteo / OSM / Frankfurter / НБУ / Wikipedia / Nager.Date / OSRM | Публічні REST API | Детерміновані довідкові дані (`LiveTravelService`) | CC-BY / ODbL / відкриті API без SLA |

## Запуск offline

Звичайний прогін завжди використовує `MockProvider` і `httpx.MockTransport`; він не читає AI-ключ і не викликає платний чи зовнішній API:

```powershell
python eval\run.py --k 3
```

Звіт із версією prompt, категоріями, результатами кожного повтору та тривалістю записується в `eval/runs/`. Директорія ігнорується Git, оскільки прогони є локальними артефактами.

Для перевірки в онлайн-репозиторії результати офлайн (`mock`) і живого прогону на реальній моделі NVIDIA NIM по кожному з 21 основного й 3 відкладених кейсів зведені у [звіті оцінювання](evaluation-report.md). Він не містить сирих промптів і чітко розділяє mock-результати та вимірювання живої моделі.

Порівняння двох звітів за спільними ID кейсів:

```powershell
python -m scripts.compare_eval eval/runs\baseline.json eval/runs\candidate.json
python -m scripts.compare_eval eval/runs\baseline.json eval/runs\candidate.json --fail-on-regression
```

Порівняння показує pass^k, регресії, поліпшення, додані та вилучені кейси. Параметр `--fail-on-regression` повертає код 1, якщо хоча б один спільний кейс регресував.

## Інтерпретація результатів

- `pass^k` означає, що case пройшов кожен із `k` повторів; для детермінованого mock очікується повторюваний результат.
- Перевірки охоплюють Pydantic-вхід/відповідь, календарні дати, кількість і відмінність днів, бюджетні ліміти, відсутні дані, непідтверджені бронювання, prompt-injection маркери та ізоляцію власника.
- Eval не доводить фактичну якість, безпеку чи стійкість зовнішньої моделі: mock навмисно детермінований, а його прості string checks не є повноцінним adversarial security test.
- Реальні OpenAI-сумісні/Ollama вимірювання запускайте лише окремо, з явною згодою та налаштованою моделлю. Не зберігайте ключ, приватні промпти або дані реальних користувачів у fixtures чи звіті.
- Для порівняння провайдерів фіксуйте дату, model ID, версію prompt/schema, тариф, latency, usage tokens і критерії pass^k. Не трактуйте локальний час mock runner як latency AI-сервісу.

## Тестування

```powershell
python -m pytest -q
python eval\run.py --k 3
```

Тести за замовчуванням ізольовані від мережевих API і використовують mock transport, temporary SQLite та offline fixtures. Не передавайте production secrets у pytest process.

Фінальна перевірка API/OpenAPI, некоректних відповідей, каталогу помилок, prompt-injection маркерів, витоку секретів, idempotency та mock/recorded сценаріїв запускається повним `pytest`. Знімок контракту оновлюйте тільки за навмисної зміни API:

```powershell
python -m scripts.update_openapi_snapshot
python -m pytest tests\test_openapi_contract.py -q
```

Для Render запускайте окрему зовнішню smoke-перевірку після успішного deploy:

```powershell
python scripts\smoke.py https://<ім’я-сервісу>.onrender.com
```

Smoke використовує httpx, health/version, перевірку відмови без сесії, тестовий акаунт, його перемикання на mock, завершення job через status polling, контрольований `422` і видалення тимчасового акаунта з його даними після успішного проходження. Він не викликає платний LLM і не потребує окремого demo-токена. Якщо процес перервано до фінального очищення, залишкові тестові дані можуть бути в production PostgreSQL. І локальний smoke, і зовнішній Render smoke (`python scripts\smoke.py https://tripplanner-ai-8f3n.onrender.com`) для `plan-v8` пройшли успішно (`Smoke test passed.`), а живий Render `/health` підтверджено у стані `200 OK`, `storage: "postgres"`, `ai_mode: "live"`, `model: "nvidia/nemotron-3.5-super-vl-120b-a12b"`, `circuit_breaker: closed`.
