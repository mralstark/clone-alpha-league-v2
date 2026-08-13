# Аудит и фиксация контрактов

Дата аудита: 9 августа 2026 года.

## Исходное состояние

`ExpertDaniil/alfa-champ` был создан, но не содержал веток, commit’ов, README или исходного кода. Поэтому backend реализован как greenfield FastAPI-монолит; пользовательские изменения не удалялись и не переписывались.

Локальные исследовательские файлы Stage 0/1/2 не находились в GitHub-репозитории. Из них переиспользованы только проверенные факты для `/api/model/info` и архитектурные решения:

- base model — `Qwen/Qwen1.5-0.5B`;
- production baseline — LoRA-only;
- Stage 1 — `MIXED_ON_PRIMARY_METRIC` на пяти seed;
- staged LoRA→ReFT не включён в MVP;
- Stage 2 остаётся simulator-driven протоколом, а не заявлением о готовой RL-policy.

Весов LoRA в репозитории нет. `LocalQwenLoRAPolicy` реализован как optional provider; демонстрационный runtime использует `TemplatePolicy` или автоматически откатывается к нему.

## Разрешённые неоднозначности ТЗ

| Неоднозначность | Зафиксированный контракт |
|---|---|
| Stage 2 имеет 3 класса, backend также требует `NO_ACTION` | Stage 2 evaluator остаётся трёхклассовым; runtime backend поддерживает четвёртый безопасный исход `NO_ACTION`. |
| Policy предлагает пять спринтов, ответ содержит три карточки | Policy создаёт пять кандидатов; hard rules отделяют заблокированные; ranking возвращает до трёх лучших прошедших кандидатов. |
| «Интеграция с продуктами Альфы» без доказанного API | Только каталог, `ProductConnector` и mock-план. В каждом API-ответе статус `MOCK` и `requires_confirmation=true`. |
| LLM world model должен участвовать, но не считать числа | LLM/шаблон возвращает только причинные priors; арифметика, hard rules и Monte Carlo выполняются Python-кодом. |
| Resimulate должен быть мгновенным | Resimulate повторно запускает deterministic world prior + NumPy Monte Carlo, не вызывает Idea Policy/LLM. |

## Граница реальности

Реально работают: API, SQLite/PostgreSQL persistence, fixture, агрегирование состояния, action space, hard rules, YAML-priors, Monte Carlo, ranking, bank-effect assumptions, mock execution plan, experiments, outcomes и replay export.

Mock: доступ к системам Альфа-Банка, запуск рекламы, кассовых правил и материалов.

Optional/not bundled: локальные веса LoRA и транспорт remote LLM.

## Ревизия 11 августа 2026: ветка Bayesian/RAG

Идеи из отдельной ветки приняты частично, реализация заменена:

| Идея | Решение v0.2 |
|---|---|
| «Заменить Monte Carlo на Bayes» | Отклонено как неверное разделение ответственности. Bayes обновляет distributions; Monte Carlo считает риск по posterior. |
| RAG по БД | Реализован заново: стабильные векторы, commit при seed, retrieval внутри decision pipeline, evidence в API/UI/ranking. |
| pgvector/HNSW | Не заявляется для корпуса из 13 документов. Удалён ложный JSON+vector index контракт. |
| Hourly YAML updater | Удалён. Runtime не переписывает файл внутри контейнера; posterior хранится в БД. |
| Новый frontend | Восстановлен оригинальный дизайн, API-интеграция переподключена без timer-response. |
| Регистрация | Подключена к БД; PII минимизировано, создаётся отдельный synthetic baseline. |

Обучение новой нейросети для v0.2 не требуется. Natural-language policy остаётся
заменяемым провайдером, а доверенные численные решения работают без внешней модели.

## Ревизия 12 августа 2026: продуктовый workflow v0.3

Обратная связь команды сведена в один сквозной контракт:

| Проблема v0.2 | Решение v0.3 |
|---|---|
| Одинаковые метрики разных отраслей | Backend workspace-каталог отдельно для HoReCa, e-commerce и beauty. |
| Длинная плоская страница ползунков | Поиск, отраслевые сценарии и сворачиваемые группы action/test/risk/live. |
| Три равнозначных технических ответа | Одна основная рекомендация; альтернативы и P10/P50/P90 скрыты отдельно. |
| `RUNNING` сразу после клика | `DRAFT → PREPARING → READY → RUNNING`; запуск подтверждается отдельно. |
| Только выручка и ручные delta | Отраслевые KPI, baseline/test/control, расходы и внешние события. |
| Outcome заканчивается сохранением | Вывод `SCALE/ITERATE/CONTINUE/STOP` и следующий список действий. |
| Stories были только идеей | Таблицы stories/views/responses, отраслевой поиск, публикация и отклик. |

Новая нейросеть для этой ревизии также не требуется: изменение лежит в продуктовой
оркестрации, отраслевых данных и доверенном workflow вокруг уже работающих
RAG/Bayesian/Monte Carlo компонентов.
