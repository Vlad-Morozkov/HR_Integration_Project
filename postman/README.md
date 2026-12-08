# Postman: HR Integration API

Коллекция покрывает все операции `/api/*` приложения FastAPI. Внешние вызовы из браузера, например получение свободных слотов непосредственно от Cal.com, не входят в контракт этого API.

## Быстрый старт

1. Запустите **отдельный** backend на пустой SQLite, без Gmail и Cal.com. Запускайте из чистой копии репозитория **без файла `.env`**. Пример для PowerShell (зависимости из `requirements.txt` уже установлены):

   ```powershell
   $db = Join-Path ([System.IO.Path]::GetTempPath()) ("hr-postman-" + [guid]::NewGuid().ToString("N") + ".db")
   $env:DATABASE_URL = "sqlite:///" + ($db -replace '\\', '/')
   $env:INTERNAL_API_KEY = "local-postman-only"
   Remove-Item Env:CALCOM_API_KEY, Env:CALCOM_EVENT_TYPE, Env:GMAIL_ADDRESS, Env:GMAIL_APP_PASSWORD -ErrorAction SilentlyContinue
   python -m uvicorn main:app --host 127.0.0.1 --port 8000
   ```

   Используйте новое окно PowerShell, чтобы не менять окружение уже запущенного сервера. API-ключ в примере условный, не используйте его на опубликованном сервере. Если порт занят, выберите другой и укажите его в `base_url`.

2. В настольном Postman выберите **Import**, добавьте файлы [коллекции](HR_Integration.postman_collection.json) и [окружения](HR_Local.postman_environment.json). Выберите окружение **HR Local (disposable)**.
3. В локальное значение `api_key` внесите ключ только что запущенного сервера; из примера это `local-postman-only`. Не сохраняйте реальные ключи в Git или общих значениях Postman.
4. Запустите папку **01 Smoke (read only)** через **Run**. Ожидается 200 для чтения и 401 в отдельной проверке запроса без ключа. Пустые списки на новой базе нормальны.

## Проверки с изменением данных

| Папка | Что проверить |
|---|---|
| **02 Candidate workflow (sandbox)** | Поставьте `allow_local_writes=true` и запустите всю папку по порядку. Создаёт уникальную должность и синтетическую заявку, проверяет отказ на дубле (409), меняет email, затем отклоняет заявку без отправки письма. ID автоматически передаются между запросами. |
| **03 Initialize demos (sandbox)** | `allow_local_writes=true` разрешает заполнить демо-данными пустую БД. Если должности уже есть, endpoint оставляет их без изменений. |
| **04 Calendar (sandbox)** | Только с заглушкой или отдельным тестовым Cal.com: `allow_local_writes=true` и `allow_calendar_writes=true`. Задайте тестовый `application_id` и свободный интервал `booking_start` / `booking_end` в ISO 8601, например шаблон `YYYY-MM-DDTHH:mm:ssZ`. Сначала создайте, потом отмените бронь. Пример рассчитан на один 30-минутный слот: более длинный интервал API делит на несколько броней и возвращает UID только первой. |
| **05 Webhook (sandbox)** | С `allow_local_writes=true` запрос с неверной подписью ожидает 401. Для второго запроса задайте `CALCOM_WEBHOOK_SECRET` на локальном сервере и заполните `webhook_signature`: это HMAC-SHA256 в hex от точных байтов raw body. Не меняйте пробелы или переносы в теле после вычисления. У webhook нет заголовка `X-API-Key`. |
| **06 Reset demos (destructive sandbox)** | Только на одноразовой БД и с отключёнными либо тестовыми интеграциями. Требует `allow_local_writes=true` и `allow_demo_reset=true`. Удаляет все заявки, должности и интервью, затем создаёт демо-данные. При настроенном Cal.com вызывает календарь. |

После теста верните флаги в `false`. Коллекция пропускает запросы к адресам, отличным от loopback. Эта проверка не заменяет изоляцию: локальный адрес сам по себе не доказывает, что база, почта или календарь не рабочие.

Формат и импорт: [Postman Collection v2.1](https://schema.postman.com/json/collection/v2.1.0/docs/index.html), [импорт в Postman](https://learning.postman.com/docs/getting-started/importing-and-exporting/importing-data), [локальные значения переменных](https://learning.postman.com/docs/use/send-requests/variables/variables/).
