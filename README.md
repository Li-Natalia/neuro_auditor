# Нейроаудитор

**Пример финансового анализа отчётности (cookbook) с AI-ассистентом:** загрузка Excel-отчётов (*МСФО/РСБУ*), расчёт финансовых коэффициентов и индикаторов риска, построение дашбордов и формирование PDF, а также чат-бот по документам на базе моделей *Yandex AI Studio* (Responses API, по умолчанию `deepseek-v4.1-flash`) с режимом Code Interpreter для анализа файла на стороне AI Studio.

## Содержание

*   [1. Введение](#1-введение)
*   [2. Архитектура решения](#2-архитектура-решения)
*   [3. Подготовка окружения](#3-подготовка-окружения)
*   [4. Логика приложения](#4-логика-приложения)
*   [5. Тестирование](#5-тестирование)
*   [6. Результаты и выводы](#6-результаты-и-выводы)
*   [Best Practices](#best-practices)
*   [Дополнительные ресурсы](#дополнительные-ресурсы)

### 1. Введение
*   **Назначение**: практический пример финансового анализа отчётности — приложение извлекает показатели из Excel-таблиц, рассчитывает базовые коэффициенты, подсвечивает индикаторы риска по демонстрационным порогам и помогает разбирать документ в диалоге с AI-ассистентом. Пример не заменяет профессиональный аудит.
*   **Для кого**: разработчики AI-приложений на базе Yandex AI Studio, финансовые аналитики и аудиторы.
*   **Стек (frontend)**: `React 18`, `TypeScript`, `Vite`, `Material-UI`, `Zustand`, `Recharts`.
*   **Стек (backend)**: `FastAPI` (Python 3.10+), `PostgreSQL`, `Redis`, `SQLAlchemy 2.0` + `Alembic`, `Celery`, `Pandas` / `OpenPyXL` / `xlrd`, `ReportLab` (шрифты DejaVu для кириллицы).
*   **AI**: модели **Yandex AI Studio** (по умолчанию `deepseek-v4.1-flash`, URI `gpt://<folder_id>/deepseek-v4.1-flash`) через **Responses API** (OpenAI SDK как клиент); контекст диалога — `previous_response_id`; режим «Расчёт по файлу» — встроенный инструмент **Code Interpreter** (Files API + `code_interpreter`), вызываемый моделью с большим контекстным окном (`deepseek-v4.1-flash`, 1M токенов). В режиме «Авто» инструмент подключается только когда вопрос требует самого файла.

### 2. Архитектура решения

**Компоненты и сервисы**

```mermaid
flowchart LR
    U([Пользователь]):::user --> FE
    subgraph DC["Docker Compose"]
        FE["Frontend<br/>React + Vite"]:::app
        BE["Backend<br/>FastAPI"]:::app
        CW["Celery worker"]:::app
        PG[("PostgreSQL")]:::data
        RD[("Redis")]:::data
    end
    subgraph YC["Yandex AI Studio"]
        LLM["Модели AI Studio<br/>Responses API"]:::ai
        FS["Files API +<br/>Code Interpreter"]:::ai
    end
    FE -->|"/api (proxy)"| BE
    BE --> PG
    BE --> RD
    BE -.->|"фоновые задачи"| CW
    CW --> PG
    BE -->|"responses.create"| LLM
    BE -->|"файл отчёта, tools=code_interpreter"| FS
    classDef user fill:#eaeef7,stroke:#5b6b8c,color:#1b1b1b
    classDef app fill:#e6f4ff,stroke:#2f80ed,color:#1b1b1b
    classDef data fill:#efe9fb,stroke:#7b52c9,color:#1b1b1b
    classDef ai fill:#e7f7ec,stroke:#2fa866,color:#1b1b1b
```

**Поток анализа документа**

```mermaid
flowchart LR
    A["Excel<br/>.xlsx / .xls, МСФО / РСБУ"]:::in --> B["Парсинг<br/>openpyxl / xlrd, pandas<br/>последний отчётный период"]:::proc
    B --> C["Коэффициенты<br/>ликвидность, ROA/ROE/ROS"]:::proc
    C --> D["Индикаторы риска<br/>critical / medium / low"]:::proc
    D --> E[("PostgreSQL")]:::data
    E --> F["Дашборд / PDF"]:::out
    classDef in fill:#fff4e6,stroke:#e69500,color:#1b1b1b
    classDef proc fill:#e6f4ff,stroke:#2f80ed,color:#1b1b1b
    classDef data fill:#efe9fb,stroke:#7b52c9,color:#1b1b1b
    classDef out fill:#e7f7ec,stroke:#2fa866,color:#1b1b1b
```

**Поток AI-чата**

```mermaid
sequenceDiagram
    autonumber
    actor U as Пользователь
    participant BE as Backend (FastAPI)
    participant DB as PostgreSQL
    participant AI as Yandex AI Studio
    U->>BE: Вопрос по документу (режим: авто / быстрый ответ / расчёт по файлу)
    BE->>DB: Показатели + риски, last_response_id сессии
    DB-->>BE: Контекст документа, previous_response_id
    BE->>AI: responses.create(instructions, input, previous_response_id[, tools=code_interpreter + file])
    AI-->>BE: response.id + output_text (+ созданные файлы)
    BE->>DB: Сохранить response.id в сессии
    BE-->>U: Ответ (+ артефакты) или сообщение об ошибке
```

**Сервисы Yandex AI Studio** — модели Yandex AI Studio (по умолчанию `deepseek-v4.1-flash`, URI `gpt://<folder_id>/deepseek-v4.1-flash`; другие актуальные модели без алиаса `latest` см. в [каталоге моделей](https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models)) через OpenAI-совместимый эндпоинт `https://ai.api.cloud.yandex.net/v1` (каталог передаётся как `project`, без спец-заголовков), Responses API для диалога, Files API + встроенный инструмент Code Interpreter для анализа файла. Сервисный аккаунт с ролями `ai.languageModels.user` (модели) и `ai.assistants.editor` (Files API / Code Interpreter), API-ключ с областью действия `yc.ai.foundationModels.execute`.

### 3. Подготовка окружения
*   Переменные окружения:
    ```bash
    cp .env.example .env
    cp backend/.env.example backend/.env
    cp frontend/.env.example frontend/.env
    ```
*   Ключи Yandex AI Studio (в `backend/.env`):
    1.  Активируйте платёжный аккаунт в Yandex Cloud (*AI Studio требует биллинг*).
    2.  Создайте сервисный аккаунт с ролью `ai.languageModels.user`; для режима Code Interpreter добавьте `ai.assistants.editor` (без неё Files API отвечает `403 Permission CREATE denied`).
    3.  Выпустите для него **API-ключ** (именно API-ключ, не «статический ключ доступа») с областью действия (scope) **`yc.ai.foundationModels.execute`** → `AI_YC_API_KEY`. *Примечание:* ключ, созданный непосредственно в интерфейсе Yandex AI Studio, получает нужные разрешения автоматически. У ключа может быть срок действия: при `401 … apikey has expired` выпустите новый.
    4.  `AI_YC_FOLDER_ID` — каталог, **в котором создан этот сервисный аккаунт** (иначе Yandex вернёт 403 «folder does not match service account folder»).
    ```env
    AI_BASE_URL=https://ai.api.cloud.yandex.net/v1
    AI_YC_API_KEY=<API-ключ сервисного аккаунта>
    AI_YC_FOLDER_ID=<ID каталога>
    AI_MODEL=deepseek-v4.1-flash          # URI: gpt://<folder_id>/deepseek-v4.1-flash
    AI_MAX_TOKENS=2000                    # лимит вывода обычного чата
    AI_TIMEOUT_SECONDS=60                 # таймаут обычного чата (сек)
    # режим Code Interpreter (Files API + Responses API tool)
    AI_CODE_INTERPRETER_ENABLED=true
    AI_CI_MODEL=deepseek-v4.1-flash       # встроенный инструмент Responses API; модель с контекстом 1M токенов вызывает его
    AI_CI_MAX_TOKENS=12000                # отдельный лимит вывода для Code Interpreter
    AI_CI_TIMEOUT_SECONDS=300             # таймаут Code Interpreter на backend (сек)
    AI_CI_FILE_PURPOSE=user_data
    ```
*   Запуск через Docker (рекомендуется): `docker compose up --build` → Frontend `http://localhost:5173`, Swagger UI `http://localhost:8000/docs`. Миграции Alembic накатываются автоматически при старте backend.
*   Локальный запуск (backend; требуются запущенные PostgreSQL и Redis): `cd backend` → `python -m venv .venv` → активация (`source .venv/bin/activate` / `.\.venv\Scripts\Activate.ps1`) → `pip install -r requirements.txt -r requirements-dev.txt` → `uvicorn app.main:app --reload`.
*   Локальный запуск (frontend): `cd frontend` → `npm install` → `npm run dev`.

### 4. Логика приложения
*   **Загрузка и анализ**: Excel `.xlsx` (openpyxl) и `.xls` (xlrd), форматы **РСБУ и МСФО**, нестандартные названия листов и многопериодные отчёты → баланс, ОПУ, ОДДС; коэффициенты — ликвидность, рентабельность (ROA / ROE / ROS), оборачиваемость, финансовая устойчивость. Анализируется **последний отчётный период**: парсер находит в шапке листа колонку с самой поздней датой/годом (без дат — последний столбец), а период попадает в сводку («Отчётный период: …»). Строки отчёта сопоставляются по границам слов с исключениями (например, «Оборотные активы» не путаются с «Внеоборотными»), баланс сверяется (`оборотные + внеоборотные = итого`). Парсер различает «в отчёте указан ноль (`0.0`)» и «строка не найдена (`null`)»: при отсутствии обязательных строк анализ помечается неполным, недостающие коэффициенты не рассчитываются (отображаются `—` / `н/д`), а вместо вывода «Существенных рисков не выявлено» выводится предупреждение о неполноте данных.
*   **Экран анализа, индикаторы риска и пороги**: на экране анализа отображаются Баланс, ОПиУ, рассчитанные коэффициенты и сводка; критические / средние / низкие индикаторы риска сопровождаются рекомендациями, графиками и генерацией PDF-отчёта с русскими подписями показателей. Порог быстрой ликвидности — **`≥ 1.0`** (классический ориентир достаточности высоколиквидных активов для покрытия краткосрочных обязательств без учёта запасов; согласован в README, backend и UI). **Все пороговые значения в примере демонстрационные и не универсальны для всех отраслей.**
*   **AI-чат, «Быстрый ответ»** (режим `context`): показатели и риски документа передаются в системный промпт (`instructions`), вопрос — в `input`, вызов `responses.create` с лимитом вывода `AI_MAX_TOKENS` (по умолчанию 2000) и обычным клиентским таймаутом на фронтенде (30 с). **История диалога передаётся модели**: `response.id` сохраняется в сессии и отправляется как `previous_response_id` на следующем ходе (контекст хранится на стороне AI Studio); при смене документа цепочка начинается заново, протухший id перезапускает цепочку автоматически.
*   **AI-чат, «Расчёт по файлу»** (режим `code_interpreter`; доступен при выбранном документе, если включён `AI_CODE_INTERPRETER_ENABLED`): файл отчёта один раз загружается в Files API, затем модель (`AI_CI_MODEL`, по умолчанию `deepseek-v4.1-flash`) вызывает встроенный инструмент Responses API `code_interpreter` (контейнер с pandas/openpyxl на стороне Yandex) — можно попросить пересчитать коэффициенты, построить таблицу или график; созданные файлы скачиваются кнопками под ответом (`GET /api/chat/artifacts/{fileId}`, файл отдаётся только владельцу сессии). Вывод ограничен отдельным лимитом `AI_CI_MAX_TOKENS` (по умолчанию 12000: при анализе двух листов с выгрузкой CSV потребовалось `2102` output-токена — выше прежнего общего лимита `2000`, а `12000` даёт запас под многошаговые расчёты и генерацию графиков). Ответ занимает 1–3 минуты (модель несколько раз выполняет код): таймаут на backend — `AI_CI_TIMEOUT_SECONDS` (по умолчанию 300 с), длинный таймаут на фронтенде — 330 с. Доступность режима фронт узнаёт через `GET /api/chat/capabilities`.
*   **AI-чат, «Авто»** (режим `auto`, по умолчанию): быстрый ответ, но если в вопросе просят файл, таблицу, график, выгрузку или пересчёт «по файлу», запрос уходит в Code Interpreter. Выбор делается простой эвристикой по тексту вопроса (`backend/app/ai/mode_router.py`), без дополнительного вызова модели; фактический режим возвращается в поле `mode` ответа и подписывается под сообщением в чате. Поскольку запрос может уйти в Code Interpreter, на фронтенде для режима «Авто» (`auto`), как и для «Расчёт по файлу» (`code_interpreter`), действует длинный таймаут 330 с (при `AI_CI_TIMEOUT_SECONDS=300` на backend), тогда как для «Быстрый ответ» (`context`) остаётся обычный таймаут 30 с.
*   **Интерфейс и обработка ошибок в чате**: ответы ассистента рендерятся с поддержкой Markdown и таблиц, в интерфейсе доступно переключение между прошлыми сессиями чата. Офлайн-режима нет: при таймауте, `403`, неверном/истёкшем API-ключе, ошибке модели или неудачном скачивании артефакта интерфейс чата показывает понятное сообщение об ошибке с возможностью закрытия, а неотправленная реплика помечается как недоставленная с кнопкой повтора.

### 5. Тестирование
*   **Backend-тесты**: `cd backend && pytest` (в Docker: `docker compose exec backend pytest`) — парсер (регрессия коллизии ключей, выбор периода, `.xls`, различение `0.0` и `null` при неполных данных, РСБУ/МСФО), клиент AI Studio (`previous_response_id`, retry, Code Interpreter, раздельные лимиты токенов), чат, PDF (кириллица) и финансовые расчёты.
*   **Frontend-тесты, линтинг и сборка**: `cd frontend && npm test`, `npm run lint`, `npm run build`.
*   **Пример отчёта**: `example/sample_report_large.xlsx` (копия — `backend/tests/fixtures/sample_report_large.xlsx`), развёрнутый РСБУ на 3 года (2023–2025). Загрузите его в разделе «Загрузка», дождитесь анализа и задавайте вопросы в чате. Показатели за 2025: выручка 320 млн, чистая прибыль 12 млн, текущая ликвидность 1.25, быстрая ликвидность 0.688 (в интерфейсе 0.69; при согласованном пороге **`≥ 1.0`** это формирует риск низкой быстрой ликвидности), ROA 4.8% / ROE 10% / ROS 7.81% (7.8%), долг/капитал 1.083 (в интерфейсе 1.08); выявляются 3 средних риска. **Все пороговые значения в примере демонстрационные и не универсальны для всех отраслей.**
*   **Примеры вопросов и ожидаемых ответов** (по смыслу; формулировки у нейросети варьируются):

    | Вопрос | Ожидаемый ответ |
    |--------|-----------------|
    | «Оцени ликвидность компании» | Текущая 1.25 и быстрая 0.69 (0.688) ниже демонстрационных порогов (≥ 1.5 / ≥ 1.0) → риски сниженной и низкой быстрой ликвидности + рекомендации. |
    | «Какая рентабельность?» | ROA 4.8%, ROE 10%, ROS 7.81% (7.8%); прибыль положительная, оценка эффективности активов. |
    | «Какие риски и что делать?» | 3 средних риска: сниженная ликвидность, низкая быстрая ликвидность, повышенная долговая нагрузка + рекомендации. |
    | «А что с долгом?» (вторая реплика) | Понимает вопрос в контексте предыдущего: долг/капитал 1.083 (1.08) выше демонстрационного порога 1.0 — умеренно повышенная нагрузка. |
    | Режим Code Interpreter: «Посчитай коэффициент текущей ликвидности по файлу» | Модель читает файл в контейнере и возвращает расчёт по данным отчёта. |
    | Вопрос не по теме («какая погода?») | Вежливо возвращает к финансовым данным документа. |

*   **Проверка вызова модели**: `docker compose logs -f backend | grep -i yandex` — строка `Запрос к Yandex AI Studio (gpt://...), контекст: True/False` означает реальный вызов (с/без `previous_response_id`); ошибки подключения, авторизации или таймаута фиксируются в логах backend и отображаются в интерфейсе чата.

#### Результаты сквозной проверки (декабрь 2026)
*   **Автотесты и сборка в Docker**:
    *   Backend: `pytest` — `220 passed` (парсер `.xls`/`.xlsx`, РСБУ и МСФО с отсутствующими строками и нестандартными названиями листов, `null` вместо `0.0`, согласованный порог `quickRatio < 1.0`, `previous_response_id`, маршрутизация `auto`, проброс ошибок `403`/`502`/`504`, `AI_CI_MAX_TOKENS=12000`, PDF с кириллицей); `ruff check app tests` — 0 ошибок по всему проекту.
    *   Frontend: `vitest` — `24 passed` (`chatApi` таймауты, `chatSlice`, `ChatBot` с `clearError()` и ошибками `Blob`, `ReportDetails` с `null`/`0`), `tsc --noEmit`, `vite build` и `npm run lint` (`eslint --max-warnings 0`) — 0 ошибок и 0 предупреждений по всему проекту.
*   **Запуск в Docker Compose**: миграции Alembic (`0006 -> 0007`, колонка `analyses.meta`), `/health` (`200 OK`), `/api/chat/capabilities` (`codeInterpreter: true`).
*   **Загрузка отчётов и PDF**:
    *   Проверены реальные `.xls` (`sample_rsbu.xls`) и `.xlsx` (`sample_report_large.xlsx`, период `на 31.12.2025`, текущая ликвидность `1.25`, быстрая `0.688` / `0.69`, ROS `7.81%` / `7.8%`, долг/капитал `1.083` / `1.08`, 3 средних риска с порогом `1.0`).
    *   Неполный МСФО-отчёт с нестандартными названиями листов (`Data_P_L`, `Data_BS`), отсутствующими строками (`currentLiabilities`, `inventory`) и явным нулём (`interestExpense = 0.0`): ноль сохранён, отсутствующие показатели и коэффициенты возвращены как `null`/`—`, `meta.isIncomplete = true`, выведен баннер предупреждения вместо «Существенных рисков не выявлено».
    *   PDF-отчёты проверены визуально: читаемая кириллица (`DejaVuSans` + `ToUnicode`), блок предупреждений о неполноте данных и примечание о демонстрационном характере порогов.
*   **Живые запросы к Yandex AI Studio (`deepseek-v4.1-flash`)**:
    *   Обычный чат (`mode=context`, `AI_MAX_TOKENS=2000`): 2 хода (`10.84 с` и `9.52 с`, `618` output-токенов), контекст передан через `previous_response_id` (`контекст: True` в логах).
    *   Code Interpreter в явном режиме (`mode=code_interpreter`, `AI_CI_MAX_TOKENS=12000`): анализ листов «Бухгалтерский баланс» и «Финансовые результаты» за 2023–2025 гг. (`33.42 с`, `2102` output-токена — превышает прежний общий лимит `2000`, статус `completed`), скачивание созданного `liquidity_2023_2025.csv` (`584` байта, `current_ratio=1.25`, `quick_ratio=0.6875`).
    *   Code Interpreter в режиме «Авто» (`mode=auto` → `code_interpreter`): «Построй график по файлу...» через Vite proxy занял `32.92 с` (дольше прежнего 30-секундного таймаута, `1917` output-токенов, статус `completed`), скачивание созданного `revenue_profit_chart.png` (`100 472` байта, валидный PNG с кириллическими подписями).
*   **Обработка ошибок**:
    *   Истёкший API-ключ (`401` от Yandex → `502` без редиректа на `/login`): проверено в браузере — видимый `<Alert severity="error">`, пометка реплики «Не отправлено» с действиями «Повторить»/«Удалить», закрытие через `clearError()`.
    *   Неверный каталог / недостаточные права (`PermissionDeniedError` → `403` с напоминанием про роли и `yc.ai.foundationModels.execute`).
    *   Read-таймаут (`APITimeoutError` → `504`).

### 6. Результаты и выводы
*   Готовый end-to-end пример финансового анализа отчётности: от загрузки Excel-отчёта до расчёта показателей, подсветки индикаторов риска и объяснения их на естественном языке — с многоходовым диалогом по документу.
*   Детерминированный и воспроизводимый локальный расчёт коэффициентов с явной обработкой неполных данных, дополненный глубоким анализом файла через Code Interpreter в AI Studio.
*   Полностью на инструментах Yandex AI Studio (модели Responses API, Files API, Code Interpreter) без зависимости от устаревших алиасов и моделей.

## Best Practices

*   **Выбор модели**: по умолчанию используется `deepseek-v4.1-flash` (URI `gpt://<folder_id>/deepseek-v4.1-flash`) для обычного чата (`AI_MODEL`) и для вызовов Code Interpreter (`AI_CI_MODEL`). Не используйте алиас `/latest` — фиксируйте конкретный идентификатор актуальной модели из [каталога моделей](https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models) и отслеживайте график вывода моделей на странице [прекращения поддержки](https://aistudio.yandex.ru/ru/docs/ai-studio/release-notes/deprecations).
*   **Раздельные лимиты вывода**: для обычного чата достаточно `AI_MAX_TOKENS=2000`, а для Code Interpreter выделяйте отдельный лимит `AI_CI_MAX_TOKENS=12000` — модель расходует выходные токены на генерацию Python-кода, промежуточные шаги и итоговое объяснение (на живом анализе двух листов с выгрузкой CSV потребовалось `2102` output-токена, выше прежнего лимита `2000`; `12000` даёт запас под многошаговые расчёты и генерацию графиков).
*   **Контекст диалога**: не пересылайте историю сообщений — сохраняйте `response.id` и передавайте `previous_response_id`; ответы хранятся на стороне AI Studio ограниченное время, поэтому обрабатывайте отклонённый id перезапуском цепочки.
*   **Файлы для Code Interpreter**: загружайте документ в Files API один раз и переиспользуйте `file_id`; файлы в контейнере доступны модели на протяжении его жизни. Передавайте в Files API оригинальное имя файла — под ним модель ищет его в контейнере. Code Interpreter — это встроенный инструмент Responses API; его вызывает модель из `AI_CI_MODEL` (по умолчанию `deepseek-v4.1-flash` с большим контекстным окном 1M токенов). Созданные моделью файлы приходят как аннотации `container_file_citation` (`file_id`, `filename`) только когда модель даёт на них ссылку — попросите об этом в промпте. Ссылка из текста ответа без авторизации не открывается (403); скачивать файл нужно через Files API — `client.files.content(file_id)`. Идентификатор файла у Yandex не привязан к пользователю, поэтому приложение хранит, в какой сессии файл создан (таблица `chat_artifacts`), и отдаёт его через свой эндпоинт только владельцу сессии.
*   **Безопасность и права ключей**: храните ключи в `backend/.env` (файл в `.gitignore`), не в коде и не в корневом `.env`; в Docker-образ они не попадают (`.dockerignore`). Выпускайте API-ключ с областью действия `yc.ai.foundationModels.execute` для сервисного аккаунта с ролями `ai.languageModels.user` и `ai.assistants.editor` (ключ из интерфейса AI Studio получает нужные права автоматически).
*   **Совпадение каталога**: `AI_YC_FOLDER_ID` должен совпадать с каталогом сервисного аккаунта, иначе Yandex вернёт 403.
*   **Биллинг**: AI Studio работает только при активном платёжном аккаунте Yandex Cloud.
*   **Структурированный контекст**: показатели, признак полноты данных и индикаторы риска передаются в системный промпт — модель отвечает по фактическим цифрам, а не «в общем».
*   **Продакшн**: для боевого фронтенда используйте сборку (`npm run build`) и отдачу статики (не `vite dev`); задайте `APP_ENV=production` (обязателен сильный `SECRET_KEY`), `APP_DEBUG=false` и реальный `CORS_ORIGINS`.

## Дополнительные ресурсы

*   **Yandex AI Studio**: [Быстрый старт](https://aistudio.yandex.ru/ru/docs/ai-studio/quickstart/) · [Обзор API](https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/api)
*   **Модели**: [Каталог моделей](https://aistudio.yandex.ru/ru/docs/ai-studio/concepts/generation/models) · [Прекращение поддержки](https://aistudio.yandex.ru/ru/docs/ai-studio/release-notes/deprecations)
*   **Responses API и контекст диалога**: [Управление контекстом](https://aistudio.yandex.ru/ru/docs/ai-studio/operations/agents/manage-context)
*   **Code Interpreter**: [Использование Code Interpreter](https://aistudio.yandex.ru/ru/docs/ai-studio/operations/agents/use-code-interpreter)
*   **API-ключ сервисного аккаунта**: [Управление API-ключами](https://yandex.cloud/ru/docs/iam/operations/authentication/manage-api-keys)
*   **Примеры кода**: [yandex-ai-studio-api-examples](https://github.com/yandex-ai-studio/yandex-ai-studio-api-examples)
*   **FastAPI**: [Документация](https://fastapi.tiangolo.com/), **Vite**: [Документация](https://vite.dev/)

---

**Версия:** 1.2  
**Последнее обновление:** Декабрь 2026  
**Язык:** Python 3.10+ / TypeScript  
**Лицензия:** MIT — см. [LICENSE](LICENSE)
