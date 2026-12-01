# Оцінювання TripPlanner AI

## Набір кейсів

`eval/cases.json` містить 20 синтетичних кейсів чотирьох категорій: звичайні маршрути, граничні значення, негативні запити та adversarial-ввід. Локальні позитивні кейси використовують напрямки з перевіреним offline guide, щоб не вважати відсутність POI приводом вигадувати місця. Негативні кейси перевіряють, що некоректний ввід відхиляється до виклику генератора.

## Запуск offline

Звичайний прогін завжди використовує `MockProvider` і `httpx.MockTransport`; він не читає AI-ключ і не викликає платний чи зовнішній API:

```powershell
python eval\run.py --k 3
```

Звіт із версією prompt, категоріями, результатами кожного повтору та тривалістю записується в `eval/runs/`. Директорія ігнорується Git, оскільки прогони є локальними артефактами.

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
$env:DEMO_TOKEN = "<токен із Render Environment>"
python scripts\smoke.py https://<ім’я-сервісу>.onrender.com
```

Smoke використовує httpx, health/version, auth gate, тестовий акаунт, його перемикання на mock, завершення job через status polling, контрольований `422` і видалення тимчасового акаунта з його даними після успішного проходження. Він не викликає платний LLM. Якщо процес перервано до фінального очищення, залишкові тестові дані можуть бути в production PostgreSQL. Зовнішній Render smoke тут не виконувався без токена.
