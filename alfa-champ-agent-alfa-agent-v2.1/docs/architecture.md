# Архитектура Alfa Agent v2.1

## Decision pipeline

```mermaid
flowchart TD
    A["Business events + constraints"] --> B["BusinessState + provenance"]
    B --> C["Agent PLAN + DB RAG"]
    C --> D["Agent PROPOSE"]
    D --> E["ActionRegistry compiler"]
    E --> F["Hard precheck"]
    F --> G["Bayesian world model"]
    G --> H["Monte Carlo × 5 000"]
    H --> I["Postcheck + client-only ranking"]
    I --> J["Agent explanation"]
    J --> K["Controlled experiment"]
    K --> L["Outcome + conclusion"]
    L --> G
```

Qwen3-4B — заменяемый policy/explanation-слой, а не калькулятор и не источник
бизнес-фактов. Он выполняет только три структурированные задачи: `PLAN`, `PROPOSE`,
`CRITIQUE_AND_EXPLAIN`. Любой его кандидат компилируется через ActionRegistry;
неизвестные действия, чужая отрасль, лишний параметр и выход за диапазон отвергаются.
Backend остаётся владельцем hard rules, численных прогнозов, ранжирования и lifecycle.

ActionRegistry фиксирует ровно три отрасли — `horeca`, `beauty`, `ecommerce` — и девять
разрешённых действий. Protocol, JSON Schema и registry связаны SHA256 contract hash.
Обученный адаптер принимается только при точном совпадении контракта, base model,
immutable revision и release gate `PASS`. При отсутствии или ошибке весов работает
детерминированный fallback с тем же ActionRegistry.

## Почему Bayesian и Monte Carlo используются вместе

`BayesianPriorService` отвечает за обучение распределений. Исходные моменты берутся
из проверяемых YAML-priors. Фактический `actual_target_delta` завершённого эксперимента
обновляет primary effect спринта через Normal-Inverse-Gamma posterior. Сила prior
не даёт одному наблюдению резко переобучить модель.

`MonteCarloSimulator` отвечает за прогноз риска. Он получает эффекты уже после
Bayesian update и выполняет 5 000 воспроизводимых сэмплов. На этом уровне считаются
вероятность KPI, финансовые квантили и safety probabilities. `CVaR10` — средний убыток
в худших 10% прогонов; единичный максимальный наблюдаемый убыток хранится отдельно.
Замена Monte Carlo одним posterior mean уничтожила бы оценку хвостовых рисков.

## RAG-контур

`KnowledgeService` при старте идемпотентно синхронизирует YAML-корпус с таблицей
`knowledge_documents`. Текст кодируется стабильным signed hashing по словам и
символьным триграммам. В отличие от реализации из ветки прототипа:

- `hash()` Python не используется, поэтому векторы одинаковы после перезапуска;
- seeding завершается `flush/commit` и действительно сохраняет строки;
- retrieval вызывается внутри `DecisionService`;
- evidence входит в карточку, trace и ranking;
- источник и confidence доступны через API и UI.

Для текущих 14 документов полный cosine scan проще и надёжнее pgvector. Интерфейс
сервиса позволяет позже заменить индекс без изменения контракта решения.

## Feedback loop

```mermaid
sequenceDiagram
    participant U as Пользователь
    participant API as Decision API
    participant DB as PostgreSQL / SQLite
    participant B as Bayesian service
    U->>API: Создать черновик
    API->>DB: protocol + tasks + forecast
    U->>API: Выполнить чек-лист и подтвердить запуск
    API->>DB: launched_at + RUNNING
    U->>API: Baseline + test + control + расходы
    API->>DB: outcome + reward
    API->>B: Recompute from persisted outcomes
    B->>DB: posterior μ/σ + outcome IDs
    API-->>U: Новый posterior
```

Пересчёт идемпотентен: повторная запись результата того же эксперимента обновляет
существующий `ExperimentOutcome`, а не увеличивает sample count дважды.

## Доверенные границы

- `BusinessStateAdapter` читает события; policy/RAG получают только агрегаты.
- Qwen получает compact state и server-side shortlist, но не raw transactions или PII.
- `ActionRegistry` компилирует недоверенный JSON модели в типизированный `CandidateSpec`.
- `HardPrecheck` выполняется до world model и не может быть отменён LLM.
- `BayesianPriorService` принимает только сохранённые factual outcome.
- `MonteCarloSimulator` владеет численной арифметикой и seed.
- `CandidateRanker` оптимизирует только ценность и риск клиента; `BankEffect` исключён
  из score и показывается отдельно для оценки экономики продукта.
- `CRITIQUE_AND_EXPLAIN` получает уже рассчитанные display facts и не может поменять
  победителя, числа или hard rules. Сохраняется Decision Trace, а не raw chain-of-thought.
- `ProductGateway` не запускает внешние банковские действия.
- `ExperimentService` не выставляет `RUNNING` до выполнения обязательных задач и
  отдельного подтверждения запуска; replay не содержит raw transactions и открытого PII.
- `IndustryWorkspaceService` — единый backend-источник KPI, сценариев, ползунков,
  миссий и peer-лидерборда для трёх отраслей.
- `StoryService` проверяет отраслевую видимость, хранит просмотры и не позволяет
  откликаться на собственный запрос коллаборации.
- регистрация сохраняет хеш ИНН и последние четыре цифры, а не открытые реквизиты.

## Хранение

Основные таблицы:

- факты: `businesses`, `business_events`, `metric_snapshots`;
- решения: `decision_requests`, `sprint_candidates`, `simulation_runs`;
- feedback: `experiments`, `experiment_outcomes`, `bayesian_posteriors`;
- engagement: `stories`, `story_views`, `collaboration_responses`;
- знания: `knowledge_items`, `knowledge_documents`;
- каталог и версии: `alfa_products`, `model_versions`.

SQLite — zero-setup режим. Docker Compose использует PostgreSQL 16 и Alembic.

Веса PEFT намеренно отсутствуют в Git. `scripts/install_trained_adapter.py` безопасно
распаковывает возвратный ZIP, проверяет пути, размеры, SHA256 и манифест, делает backup
текущего адаптера и записывает `runtime_manifest.json`. Runtime включается только через
явный `AGENT_PROVIDER=local_peft`; `/api/agent/status` сообщает фактическую готовность.
