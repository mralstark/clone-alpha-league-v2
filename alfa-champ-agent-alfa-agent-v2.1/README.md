# Альфа-Лига

Полностью запускаемый FastAPI-монолит для проверки и исполнения бизнес-решений:
отраслевой профиль, RAG по базе методик, hard rules, Bayesian feedback, 5 000
Monte Carlo-прогонов, управляемый эксперимент, stories и поиск коллабораций.
Внешняя LLM, API-ключи и обученные веса для deterministic golden path не требуются.
Проверенный Qwen3 PEFT-адаптер подключается отдельно и не получает право считать
деньги, менять hard rules или выбирать победителя после backend-ranking.

## Быстрый запуск

Требуется Python 3.12.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Открыть:

- `http://localhost:8000/` — регистрация при первом входе, затем переход в Лигу;
- `http://localhost:8000/web/alfa-reg.html` — регистрация бизнеса;
- `http://localhost:8000/web/alfa-accounting.html` — live-агрегаты;
- `http://localhost:8000/web/alfa-assistant.html` — decision pipeline;
- `http://localhost:8000/docs` — Swagger.

Приложение идемпотентно создаёт `coffee_demo`, RAG-корпус и исходные Bayesian priors.
После регистрации выбранный `business_id` сохраняется в браузере. Для нового бизнеса
локально строится воспроизводимый synthetic baseline; открытые ИНН и телефон в ответах
и decision trace не сохраняются.

## Архитектура

```text
Business events / constraints
  → BusinessState с provenance
  → Agent PLAN (schema) + RAG retrieval
  → Agent PROPOSE → ActionRegistry compiler
  → независимый hard precheck
  → Bayesian posterior world model
  → Monte Carlo × 5 000
  → hard postcheck + client-only ranking + evidence
  → Agent CRITIQUE_AND_EXPLAIN без смены backend-победителя
  → Decision Trace + одна рекомендация + исполнимый паспорт теста
  → draft → preparation → confirmed launch
  → test/control outcome → вывод → новый posterior
```

Bayesian inference не заменяет Monte Carlo:

- Bayesian-контур обновляет неизвестные распределения эффектов по фактическим outcome;
- Monte Carlo сэмплирует уже обновлённые распределения и считает вероятность KPI,
  P10/P50/P90, настоящий CVaR10, максимальный наблюдаемый убыток, вероятность
  нарушения неснижаемого остатка и capacity overflow.

CVaR10 — средний убыток в худших 10% Monte Carlo-сценариев. Он не подменяется
единственным worst sample: максимум наблюдаемого убытка сохраняется отдельно. Экономика
банка рассчитывается для прозрачности, но не участвует в выборе клиентского решения.

Если outcome ещё нет, используется исходный проверяемый YAML-prior. После каждого
`PATCH /api/experiments/{id}/outcome` Normal-Inverse-Gamma posterior пересчитывается
идемпотентно и сохраняется в `bayesian_posteriors`. Следующее решение использует его
автоматически.

RAG также включён в pipeline, а не существует отдельно:

- документы и векторы сохраняются в `knowledge_documents`;
- запрос строится из вопроса и агрегированного `BusinessState`;
- найденные документы добавляются в trace и карточки;
- релевантность источника участвует в ranking кандидатов;
- интерфейс показывает название, выдержку, источник и score.

Для небольшого MVP используется воспроизводимый dependency-free lexical embedder.
Это честная рабочая реализация без загрузки модели при старте. При росте корпуса его
можно заменить на sentence embeddings/pgvector без изменения API и decision pipeline.

## Проверка golden path

Состояние и RAG:

```bash
curl -s http://localhost:8000/api/businesses/coffee_demo/state
curl -sG http://localhost:8000/api/knowledge/search \
  --data-urlencode 'business_id=coffee_demo' \
  --data-urlencode 'query=Как увеличить повторные покупки бонусом?'
```

Решение:

```bash
curl -s -X POST http://localhost:8000/api/decisions \
  -H 'Content-Type: application/json' \
  -d '{
    "business_id": "coffee_demo",
    "mode": "EVALUATE",
    "request": "Дать бонус 7% за повторный визит на 10 дней с бюджетом 4500 рублей",
    "overrides": {
      "max_budget": 10000,
      "max_loss": 5000,
      "min_cash_reserve": 50000
    },
    "seed": 42
  }'
```

В интерфейсе результат не заканчивается прогнозом:

1. «Проверить данные» показывает provenance, период, точность и конкретные пробелы;
2. модель выбирает одну основную рекомендацию, а альтернативы прячет отдельно;
3. широкое рабочее окно показывает план, ответственных, сроки и критерий успеха;
4. эксперимент сначала создаётся как `DRAFT`, затем проходит обязательный чек-лист;
5. `RUNNING` появляется только после отдельного подтверждения реального запуска;
6. итог сравнивает baseline, test и control, учитывает дополнительные расходы;
7. система выдаёт `SCALE`, `ITERATE`, `CONTINUE` или `STOP` и следующий план действий.

Decision Lab дополнительно даёт управляемый стресс-тест: доли test/control,
минимальный различимый эффект, сдвиг спроса и себестоимости, резерв мощности. Эти
параметры меняют Monte Carlo, сохраняются вместе с решением, попадают в Decision Trace
и паспорт принятого спринта. Принятый спринт хранится в backend и отображается на
главном экране со статусом, чек-листом и следующим действием. Первый проход по Лиге и
лаборатории сопровождает обязательное интерактивное обучение; его можно повторить по
кнопке `?`.

Лига и AI-моделирование получают единый отраслевой каталог с разными метриками,
сценариями, миссиями и peer-лидербордом для HoReCa, e-commerce и beauty. Stories
хранят просмотры и отклики; пользователь может найти партнёра или опубликовать свой
запрос «Ищу коллаборацию».

## API

| Метод | Endpoint | Назначение |
|---|---|---|
| GET | `/api/health` | API и БД |
| POST | `/api/businesses` | Регистрация и synthetic baseline |
| GET | `/api/businesses/{id}/state` | Агрегированный BusinessState |
| GET | `/api/businesses/{id}/workspace` | Отраслевые KPI, сценарии, миссии и ползунки |
| GET | `/api/businesses/{id}/readiness` | Проверка готовности данных и список задач |
| GET | `/api/knowledge/search` | Реальный поиск по RAG-корпусу |
| GET | `/api/model/priors/{sprint_id}` | Текущие prior/posterior |
| GET | `/api/model/info` | Версии и честные ограничения |
| GET | `/api/agent/status` | Контракт, provider и готовность адаптера |
| POST | `/api/decisions` | Полный decision pipeline |
| GET | `/api/decisions/{id}` | Сохранённое решение |
| GET | `/api/decisions/{id}/trace` | Trace без chain-of-thought/raw transactions |
| POST | `/api/candidates/{id}/resimulate` | Контрфактуальный пересчёт |
| POST | `/api/experiments` | Создание черновика эксперимента |
| PATCH | `/api/experiments/{id}/tasks/{task_id}` | Чек-лист подготовки |
| POST | `/api/experiments/{id}/launch` | Отдельное подтверждение запуска |
| PATCH | `/api/experiments/{id}/outcome` | Outcome + Bayesian update |
| GET | `/api/experiments/{id}` | Состояние эксперимента |
| GET/POST | `/api/businesses/{id}/stories` | Stories и публикация коллаборации |
| POST | `/api/stories/{id}/views` | Фиксация просмотра |
| POST | `/api/stories/{id}/responses` | Отклик на коллаборацию |
| POST | `/api/training/export-replay` | Обезличенный JSONL feedback |

## Docker + PostgreSQL

```bash
docker compose up --build
```

Compose поднимает PostgreSQL 16, дожидается healthcheck, применяет Alembic и запускает
`uvicorn app.main:app`. pgvector не заявляется: текущий небольшой корпус ищется
детерминированно в Python, а хранится в PostgreSQL/SQLite.

## Подключение результата обучения

Веса намеренно не хранятся в Git. После того как друг вернул
`RETURN_TO_OWNER.zip`, выполните:

```bash
python scripts/install_trained_adapter.py /path/to/RETURN_TO_OWNER.zip
python -m pip install -r requirements-agent-runtime.txt
```

Импортёр проверит `PASS`, SHA256 всех файлов, точные protocol/ActionRegistry/contract,
base model и immutable revision. Затем установите `AGENT_PROVIDER=local_peft`,
перезапустите backend и проверьте `/api/agent/status`. При отсутствии или сбое адаптера
pipeline остаётся работоспособным через детерминированный fallback.

## Контроль качества

```bash
python -m compileall -q app tests scripts alembic
python -m pytest -q
ruff check app tests scripts alembic
node --check app/frontend/alfa-api.js
node --check app/frontend/alfa-assistant.js
node --check app/frontend/alfa-dashboard.js
node --check app/frontend/alfa-league.js
```

Набор покрывает API, регистрацию, PII-границу, RAG retrieval, воспроизводимость
векторов, hard rules, 5 000 Monte Carlo-прогонов, Bayesian update, повторное применение
posterior, отраслевые workspace-конфигурации, управляемый lifecycle экспериментов,
stories/коллаборации, frontend-раздачу и Alembic schema.

## Честные ограничения

- банковские продуктовые коннекторы остаются `MOCK` и требуют подтверждения;
- исходные priors, synthetic baseline и bank economics — демонстрационные допущения;
- Qwen3 LoRA поддерживается опционально и принимается только после release gate `PASS`;
- ReFT и staged LoRA→ReFT не входят в baseline по результатам Stage 1;
- replay пригоден для будущего обучения, но online RL не заявляется.

Подробности: [`docs/architecture.md`](docs/architecture.md) и
[`docs/audit.md`](docs/audit.md).
