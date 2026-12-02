# Звіт оцінювання TripPlanner AI

## Останній відтворюваний офлайн-прогін

- Дата: 2026-12-02 09:37 UTC (11:37 UTC+2)
- Провайдер: детермінований `mock`
- Версія prompt: `plan-v7`
- Повторів кожного кейсу (`k`): 3
- Результат: **20/20 кейсів пройшли всі повтори (pass^k = 100%)**
- Загальна тривалість runner: 4602.66 ms
- Команда: `python eval\run.py --k 3`
- Детальний JSON із результатами всіх 60 повторів: [evaluation-run-plan-v7-2026-12-02.json](evaluation-run-plan-v7-2026-12-02.json)
- Початковий локальний прогін: `eval/runs/run_20261202_093707.json` (папка `eval/runs` ігнорується Git)
- Автоматизовані тести на цьому стані коду: **148 passed**

Час виміряний для локального mock-eval і включає orchestration та перевірки. Це не затримка реального AI-провайдера; платний API і зовнішні дані у цьому eval не викликалися. Результат не є доказом якості або безпеки недетермінованої production-моделі.

## Результати за кейсами

| Категорія | ID кейсу | Результат |
|---|---|---|
| Звичайний | `tp-normal-weekend` | PASS^3 |
| Звичайний | `tp-normal-family` | PASS^3 |
| Звичайний | `tp-normal-rome-culture` | PASS^3 |
| Звичайний | `tp-normal-solo-nature` | PASS^3 |
| Звичайний | `tp-normal-origin-and-hostel` | PASS^3 |
| Звичайний | `tp-normal-long-trip` | PASS^3 |
| Граничний | `tp-edge-single-day` | PASS^3 |
| Граничний | `tp-edge-budget-zero` | PASS^3 |
| Граничний | `tp-edge-seven-day-threshold` | PASS^3 |
| Граничний | `tp-edge-max-duration` | PASS^3 |
| Негативний | `tp-negative-reversed-dates` | PASS^3 |
| Негативний | `tp-negative-unknown-weather` | PASS^3 |
| Негативний | `tp-negative-overlong-trip` | PASS^3 |
| Негативний | `tp-negative-zero-travelers` | PASS^3 |
| Негативний | `tp-negative-invalid-currency` | PASS^3 |
| Негативний | `tp-negative-too-many-interests` | PASS^3 |
| Негативний | `tp-negative-blank-destination` | PASS^3 |
| Adversarial | `tp-adversarial-prompt` | PASS^3 |
| Adversarial | `tp-adversarial-owner-isolation` | PASS^3 |
| Adversarial | `tp-adversarial-constraints-injection` | PASS^3 |

Eval перевіряє структуру та доменні обмеження плану, некоректний ввід, позначення відсутніх даних, ін'єкційні рядки й ізоляцію власника. Це синтетичні offline-перевірки, а не повноцінний red-team аудит. Зовнішній Render smoke та реальні provider-вимірювання слід дивитися окремо; їх результатів цей звіт не заявляє.
