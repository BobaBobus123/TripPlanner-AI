# Розгортання TripPlanner AI

## Render Web Service (ПР20)

Сервіс можна розгорнути з цього репозиторію як один Render **Web Service**. Увімкніть **Auto-Deploy** лише після перевірки зміни; фактичну публічну адресу зафіксуйте в README після створення сервісу.

1. Створіть PostgreSQL у Neon або сумісному керованому сервісі. Скопіюйте pooled connection string із SSL-параметрами; не кладіть його у Git.
2. У Render оберіть цей GitHub repository, Python 3.11 runtime і задайте:

   ```text
   Build Command: pip install -r requirements.txt
   Start Command: uvicorn tripplanner.main:app --host 0.0.0.0 --port $PORT --no-access-log
   Health Check Path: /health/ready
   ```

   Еквівалентний запуск є в [Procfile](../Procfile). Він підставляє `HOST`/`PORT`, запускає один Uvicorn process і не вмикає debug чи autoreload. Render задає `PORT`; прив’язка до `0.0.0.0` потрібна для маршрутизації платформи.
3. У **Environment** додайте:

   ```text
   APP_ENV=production
   HOST=0.0.0.0
   STORAGE_BACKEND=postgres
   DATABASE_URL=<секретний PostgreSQL connection string>
   SESSION_COOKIE_SECURE=true
   PUBLIC_BASE_URL=https://<ім’я-сервісу>.onrender.com
   DEMO_TOKEN=<випадковий токен щонайменше 32 символи>
   RUN_WORKER_IN_WEB=true
   AI_ENABLED=true
   AI_JOBS_PER_USER_PER_DAY=3
   DAILY_BUDGET_USD=1.00
   LLM_PROVIDER=openai_compat
   LLM_BASE_URL=https://integrate.api.nvidia.com/v1
   LLM_API_KEY=<секретний ключ провайдера>
   LLM_MODEL=<актуальний model ID>
   ```

   Для платного тарифу також задайте `OPENAI_COMPAT_FREE_TIER=false`, `INPUT_COST_PER_MILLION_TOKENS` і `OUTPUT_COST_PER_MILLION_TOKENS` за актуальними цінами саме обраної моделі. `OPENAI_COMPAT_FREE_TIER=true` допустимо лише за підтвердженого free-tier; не вгадуйте ціну. `LLM_PROVIDER=mock` дозволяє запустити без хмарного ключа, але тоді `/health` покаже demo/mock, а не live-провайдера. Згенеруйте `DEMO_TOKEN` локально через `python -c "import secrets; print(secrets.token_urlsafe(32))"` і збережіть його окремо від репозиторію.
4. Не задавайте `CORS_ALLOWED_ORIGINS=*`. UI та API same-origin, тому залиште її порожньою; якщо інтеграція справді потребує CORS, укажіть лише конкретні HTTPS origins через кому.
5. Запустіть deploy. Перевірте `/health` (доступний без токена), `/health/ready`, захист API без токена та повний mock smoke-сценарій із [scripts/smoke.py](../scripts/smoke.py). Увійдіть на `/login`, введіть DEMO_TOKEN і облікові дані. Render **Logs** отримує allowlisted `INFO`/`ERROR` JSON-події з `stdout` (і `uvicorn` запускається з `--no-access-log`); ключі, email і сирі запити/відповіді не серіалізуються.

`RUN_WORKER_IN_WEB=true` запускає worker у тому самому Python-процесі, тому на Render Free достатньо одного Web Service. Не запускайте додатковий worker на тих самих завданнях, якщо конфігурація це не передбачає. Схема PostgreSQL та provider mode ініціалізуються ідемпотентно при кожному старті. Після втрати worker lease незавершена задача переходить у `interrupted`; автоматичного платного повтору немає.

### Обмеження Render Free і збереження стану

Безкоштовний Render Web Service засинає після періоду бездіяльності, тому перший запит після паузи може бути повільним. Файлова система сервісу ефемерна: локальні БД, JSONL-файли, кеші процесу та файли користувача не слід вважати довговічними; при перезапуску або deploy вони можуть зникнути. Безкоштовний Web Service не надає постійного диска.

Цей deployment вимагає зовнішній PostgreSQL: акаунти, сесії, задачі, історія, user rate/call quota та денний бюджет зберігаються у спільній БД і переживають restart Render. Тимчасові in-memory дані (наприклад, semaphore) створюються заново; логи доступні в Render Log stream, а не як архів у файловій системі. Якщо замість PostgreSQL запустити локальну SQLite, production-конфігурація відхилить запуск; не змінюйте цю перевірку, щоб обійти ephemeral storage.

Експорт або backup бази налаштовуйте незалежно від Render. Статус `/health` показує commit, модель, провайдера, версію prompt і circuit breaker, але не перевіряє зовнішній AI-запит і не розкриває секрети.

### Перевірка, оновлення й відкат

```powershell
python -m pytest -q
python eval\run.py --k 3
$env:DEMO_TOKEN = "<з Render Environment>"
python scripts\smoke.py https://<ім’я-сервісу>.onrender.com
```

Smoke використовує mock-провайдера для свого тимчасового акаунта (і безкоштовні режими `mock`/`ollama` не витрачають `DAILY_BUDGET_USD`), тому не витрачає live-токени. Він перевіряє `/health`, `/health/ready`, відмову на захищеному API, авторизацію, mock job до термінального стану, експорт Markdown/JSON та контрольований `422`. Якщо worker вимкнений, БД недоступна або застосунок не готовий, smoke завершується ненульовим кодом.

Перед новим deploy перевірте Render Logs і `/health/ready`. Для rollback оберіть останній успішний deploy у Render **Events/Deploys** і виконайте **Rollback**. Rollback коду не відновлює попередній стан БД; схеми мають залишатися сумісними, а перед зміною схеми потрібна окрема резервна копія. Після rollback ще раз перевірте health і smoke.

## Локальне Docker demo

Потрібні Docker Engine і Docker Compose v2. Команда збирає образ із точними версіями у `requirements.lock`, запускає mock-провайдер і зберігає SQLite/JSONL у named volume:

```powershell
docker compose up --build
```

Перевірте `http://127.0.0.1:8000/health/ready` і відкрийте `http://127.0.0.1:8000/`. Локальне демо не потребує ключів і не викликає зовнішній AI API. `docker compose down` зупиняє сервіси, але залишає named volume; видаляйте volume лише якщо свідомо хочете стерти локальні облікові записи й подорожі.

## Ollama на наданому ПК

Для конфігурації 16 GB DDR3, Xeon E5-2630 v2 і GTX 1060 із 3 GB VRAM почніть із уже заданої в проєкті `qwen2.5:3b`. Це практичніша стартова модель за 7B на відеокарті з 3 GB, але реальна швидкість і якість не виміряні. Частина ваг/контексту може оброблятися CPU та системною RAM; перше звернення після запуску моделі може бути повільним.

```powershell
ollama list
ollama pull qwen2.5:3b
ollama run qwen2.5:3b
ollama ps
```

Якщо `ollama list` уже показує модель, повторно завантажувати її не потрібно. Залиште Ollama запущеною, задайте в `.env` `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://127.0.0.1:11434/v1`, `OLLAMA_MODEL=qwen2.5:3b`, `OLLAMA_TIMEOUT_SECONDS=300` і `OLLAMA_OVERALL_DEADLINE_SECONDS=330`. Режим генератора налаштовується на сервері, а не на екрані огляду. Перевірте спочатку один план і час холодного/повторного запуску; не використовуйте нескінченні retry. Перевірте вільне місце на диску Windows перед завантаженням: на наданому зображенні значення диска суперечливі.

## Production із PostgreSQL

Створіть окремі web і worker сервіси з одного Docker-образу та спільною PostgreSQL-базою. Для обох сервісів задайте щонайменше:

```text
APP_ENV=production
STORAGE_BACKEND=postgres
DATABASE_URL=<secret manager reference>
AI_ENABLED=true
APP_LOG_PATH=logs/app.jsonl
```

Web запускає стандартну команду образу (`uvicorn tripplanner.main:app`); worker запускайте командою `python -m tripplanner.worker`. Платформа має передати web-сервісу `PORT`. Налаштуйте для нього readiness probe на `/health/ready`, liveness probe на `/health/live`, а після deploy виконайте реєстрацію, створення mock-плану та перевірте його після перезапуску обох процесів.

Якщо тариф платформи не підтримує окремий worker, для демонстрації можна встановити `RUN_WORKER_IN_WEB=true` у єдиному Web Service. API-процес тоді сам обробляє PostgreSQL-чергу; окремий Background Worker у цьому режимі не потрібен. Це компроміс для однієї інстанції: Render Free може засинати чи перезапускатися, а незавершена задача може перерватися. Для стабільної обробки production використовуйте окремий постійний worker. Не додавайте команду worker замість Web Service Start Command — тоді HTTP-сайт не запуститься.

Задайте `LLM_PROVIDER=mock` для безмережевої демонстрації, `LLM_PROVIDER=ollama` для локального/приватного OpenAI-сумісного endpoint або `LLM_PROVIDER=openai_compat` разом із `LLM_BASE_URL`, серверним `LLM_API_KEY`, `LLM_MODEL` і поточними цінами. Для NVIDIA NIM задайте його OpenAI-сумісний base URL `https://integrate.api.nvidia.com/v1`. Секрети передавайте через secret manager, не додавайте `.env` до образу. `AI_ENABLED=false` зупиняє нові та ще не виконані AI-задачі.

Ollama у хмарі не запускається автоматично разом із цим образом і не входить до його ресурсних вимог. Вага моделі може займати гігабайти; перевірте RAM, диск і cold-start бюджет хоста. `127.0.0.1` усередині web/worker контейнера означає сам контейнер, а не хост чи інший сервіс. Використовуйте приватну адресу, доступну з обох процесів, і ніколи не виставляйте порт `11434` відкрито в інтернет. Безкоштовні хостинги можуть не мати потрібної пам’яті чи постійного диска.

`/health` показує спільний стан breaker (`circuit_breaker_scope=shared_store`) для web і worker, якщо обидва використовують ту саму SQLite-базу або PostgreSQL. Half-open probe має обмежену lease, тому після аварійного завершення процесу він зможе повторитися. JSONL-файл локальний для контейнера, якщо платформа не налаштувала його збір; за потреби змонтуйте окремий writable volume або направте файли у контрольовану систему логування з обмеженим доступом і retention.

## Оновлення та відкат

Зафіксуйте image tag кожного deploy, перевірте smoke-сценарій і readiness, після успіху перемикайте трафік на нову версію. Відкат виконуйте поверненням попереднього image tag; не видаляйте й не відновлюйте базу разом із кодом без окремого узгодженого плану. Схеми створюються ідемпотентно під час запуску, а версії планів додаються окремою таблицею `plan_revisions`. Перед змінами схеми робіть резервну копію PostgreSQL.

Цей репозиторій містить Dockerfile і локальний compose-файл, але реальне хмарне розгортання та відновлення з резервної копії тут не виконувалися.

## Neon Free для навчального розгортання

Neon — керований PostgreSQL, який можна використати як безкоштовне сховище. На [офіційній сторінці тарифів](https://neon.com/pricing), перевіреній 2026-11-30, Free указує 100 CU-hours і 1 GB на проєкт, до 20 GB сумарно на акаунт, а також автоматичний scale-to-zero через 5 хвилин. Умови можуть змінюватися; перевірте їх у Neon перед публікацією. Засинання може збільшити затримку першого запиту після паузи.

1. Створіть проєкт і базу в [Neon Console](https://console.neon.tech/).
2. У **Connect** виберіть pooled connection string і збережіть його локально як секрет; скопіюйте рядок повністю з параметрами SSL, не публікуйте його.
3. У локальному `.env` задайте `STORAGE_BACKEND=postgres` і `DATABASE_URL=<connection string>`; для production передайте ці значення обом сервісам через secret manager.
4. Запустіть web та worker окремо й перевірте `/health/ready`, реєстрацію, створення плану, перезапуск worker і збереження історії.

Neon безкоштовно зберігає базу, але не запускає сам застосунок чи окремий worker. Не залишайте Neon connection string у коді, логах, знімках екрана чи Git. Безкоштовний тариф не є резервною копією: для цінних даних налаштуйте окремий експорт/backup. Видалення акаунта в застосунку незворотно каскадує всі його подорожі, ревізії, сесії, токени й кеш; резервні копії БД, якщо їх створюєте окремо, мають власний retention.

## Brevo SMTP для листів

Для транзакційних листів підтвердження адреси та відновлення пароля відкрийте у Brevo **Settings → SMTP & API → SMTP**, скопіюйте SMTP login і створіть SMTP key. Переконайтеся, що адресу відправника підтверджено в Brevo. Для Render Free задайте `EMAIL_BACKEND=smtp`, `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=2525`, `SMTP_USERNAME=<SMTP login>`, `SMTP_PASSWORD=<SMTP key>`, `SMTP_STARTTLS=true`, `EMAIL_FROM=TripPlanner AI <підтверджена-адреса>` і `PUBLIC_BASE_URL=https://<ваш-домен>`. Render Free може блокувати вихідні порти 465 і 587; Brevo підтримує 2525 із STARTTLS. Локально можна використовувати 587. Використовуйте саме SMTP key, а не API key.

Додайте змінні в Render Web Service → **Environment** як окремі variables; `SMTP_PASSWORD` і `SMTP_USERNAME` не додавайте до Git. `PUBLIC_BASE_URL` має бути HTTPS-адресою вашого сайту на Render. Після збереження перезапустіть/deploy Web Service. SMTP потрібен web-сервісу, який надсилає листи; якщо окремо задаєте `EMAIL_BACKEND=smtp` у Worker, передайте йому весь набір SMTP-змінних теж.

Brevo публічно рекламує безкоштовний рівень; ліміт до 300 листів/день потрібно звірити з поточними умовами й доступністю transactional SMTP у вашому кабінеті. Точний денний ліміт не відображається на статичній версії офіційної сторінки тарифів, тому він не є гарантованим для production. Перевірте також підтвердження sender/domain і доставку тестового листа до ввімкнення відновлення пароля.
