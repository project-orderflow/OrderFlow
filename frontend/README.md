# OrderFlow Frontend

Операторская панель для работы с каталогом, заказами, складом и оплатой. Стек приложения — React 19, TypeScript, Vite, Ant Design, React Router, TanStack Query, React Hook Form и Zod.

## Какой режим запускать

| Задача | Команда | Адрес |
| --- | --- | --- |
| Проверить весь локальный стенд с PostgreSQL и WooCommerce | `.\scripts\start.ps1 -SeedDemoUsers` из корня репозитория | [OrderFlow](http://localhost/) |
| Разрабатывать интерфейс с горячей перезагрузкой и работающим Backend | `npm run dev:local` из `frontend` | [Vite](http://localhost:5173/) |
| Посмотреть и импортировать тестовые заказы без Backend | `npm run dev:offline` из `frontend` | [Тестовые заказы](http://127.0.0.1:5174/orders) |

Для Docker-стенда нужны Docker Desktop с запущенным Linux engine, Docker Compose v2 и PowerShell. Для работы через npm используй Node.js 24 и npm. Контейнер фронтенда уже включает Node.js для сборки.

## Полный запуск через Docker

Команды этой секции выполняются **из корня OrderFlow**, где лежат `docker-compose.yml` и папка `scripts`.

1. Запусти Docker Desktop и дождись готовности движка. При первом запуске создай корневой `.env` из шаблона.

   ```powershell
   if (!(Test-Path .env)) { Copy-Item .env.example .env }
   notepad .env
   ```

2. Проверь `JWT_SECRET_KEY`, `POSTGRES_PASSWORD` и `DATABASE_URL`. Укажи в URL тот же пароль PostgreSQL и имя хоста `postgres`. Для магазина нужны `WC_DB_PASSWORD` и `WC_DB_ROOT_PASSWORD`. Для локального запуска оставь `VITE_API_URL=/api`. При пустых настройках WooCommerce скрипт подготавливает локальное подключение и генерирует пароль нового администратора магазина. Храни `.env` локально. [Корневой README](../README.md#backend-и-postgresql)

3. Собери и запусти стенд с демо-пользователями.

   ```powershell
   .\scripts\start.ps1 -SeedDemoUsers
   ```

   Скрипт запускает проекты Compose `orderflow` и `orderflow-shop`. Первый содержит Frontend, Backend и PostgreSQL. Второй — WordPress с WooCommerce, MySQL и обработчик очереди webhook. Backend при старте применяет миграции Alembic. При первом запуске нового магазина скрипт загружает демо-каталог. При запуске локального магазина он настраивает webhook создания и обновления заказов. При повторном запуске используются существующие Docker volumes.

| Что открыть после запуска | Адрес |
| --- | --- |
| Панель OrderFlow | [localhost](http://localhost/) |
| Swagger Backend | [localhost:8000/docs](http://localhost:8000/docs) |
| Проверка API через Nginx | [localhost/api/health](http://localhost/api/health) |
| Витрина WooCommerce | [localhost:8080](http://localhost:8080/) |
| Админка WooCommerce | [localhost:8080/wp-admin](http://localhost:8080/wp-admin/) |

Демо-аккаунты OrderFlow — `admin@orderflow.local`, `operator@orderflow.local` и `warehouse@orderflow.local`. Для новых аккаунтов seed использует `ORDERFLOW_DEMO_PASSWORD` из корневого `.env`. Пароли существующих аккаунтов сохраняются. В админку нового WooCommerce входи как `orderflow-admin` с паролем из `WC_ADMIN_PASSWORD`.

При обычном повторном запуске достаточно `.\scripts\start.ps1`. Если уже работает полный стенд и поменялся только фронтенд, его можно пересобрать отдельно.

```powershell
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml up -d --no-deps --build frontend
```

### Первый запуск с российского IP

При запуске с российского IP команда `.\scripts\start.ps1` может не пройти с первого раза, если Docker Desktop не получает доступ к Docker Hub. Особенно это заметно при первой загрузке образов, например `wordpress:latest` и `wordpress:cli`. Признаки сетевого сбоя — `failed to resolve source metadata`, `lookup registry-1.docker.io: no such host`, тайм-аут при подключении к реестру. Скрипт при этом может вывести общее сообщение с предложением проверить пароли MySQL. Если выше в логе есть ошибка DNS или соединения с Docker Hub, начни с проверки сети.

```powershell
docker info
Resolve-DnsName registry-1.docker.io
docker pull wordpress:latest
```

Если загрузка снова срывается, проверь соединение и настройки **Docker Desktop → Settings → Proxies**, особенно если в твоей сети нужен прокси. Когда `docker pull` пройдёт, повтори `.\scripts\start.ps1 -SeedDemoUsers`. Существующие данные остаются в volumes. Для обычного повторного запуска сохраняй их и избегай `docker compose down -v`. [Настройки Docker Desktop](https://docs.docker.com/desktop/settings-and-maintenance/settings/#proxies) · [Сетевые адреса Docker Desktop](https://docs.docker.com/desktop/enterprise/allow-list/)

### Состояние, логи и остановка

```powershell
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml ps
docker compose --env-file .env -p orderflow-shop -f docker-compose.woocommerce.yml ps
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml logs -f --tail=100 backend
```

Остановить оба проекта с сохранением данных можно командами ниже.

```powershell
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml stop
docker compose --env-file .env -p orderflow-shop -f docker-compose.woocommerce.yml stop
```

## Разработка через Vite

При первой установке и после изменений `package-lock.json` выполни `npm ci`. Из корня репозитория перейди в `frontend` и запусти Vite.

```powershell
Set-Location frontend
npm ci
npm run dev:local
```

Открой адрес из терминала, обычно `http://localhost:5173`. Vite использует уже запущенный Backend на `127.0.0.1:8000`. PostgreSQL и интеграции поднимает Docker-стенд.

- `/products`, авторизация и настройки работают через API.
- `/orders` и `/inventory` по умолчанию открывают тестовые экраны в браузере. Для серверных данных открой [заказы](http://localhost:5173/orders?mode=api) и [склад](http://localhost:5173/inventory?mode=api). Подставь фактический порт Vite, если он отличается.
- `npm run dev` предназначен для подключения другого API. Задай действительный адрес в `VITE_API_URL` в `frontend/.env.local` и перезапусти Vite. Этот режим ожидает внешний формат каталога с `status` и `source` и обновлением через `PUT`. Для Backend из этого репозитория используй `dev:local`.

В Docker при сборке передаётся `VITE_API_URL=/api`. Nginx отправляет `/api/*` в `http://backend:8000/*` и удаляет префикс. Например, `/api/auth/login` приходит в Backend как `/auth/login`. Vite в `dev:local` делает то же самое через прокси на порту 8000. При изменении адреса API пересобери Docker-фронтенд или перезапусти Vite.

### Тестовые заказы и склад без БД

1. В `dev:local` один раз войди и загрузи каталог на странице **Товары**. Копия каталога привязана к адресу Vite и текущей сессии. После остановки Backend она остаётся доступной в том же браузере, пока сохранена эта сессия.
2. Открой `/inventory`. В тестовой приёмке выбери существующий SKU и прими, например, 5 единиц.
3. Открой `/orders` → **Добавить тестовый заказ**. Выбери активный товар с положительным доступным остатком. Для заказа на 3 единицы из 5 склад покажет 5 фактически, 3 в резерве и 2 доступно.
4. Открой карточку заказа и проверь товар и количество. Перезагрузка страницы сохраняет записи в браузере.

`dev:offline` на `127.0.0.1:5174` позволяет открыть сохранённые заказы или перенести список через **Экспортировать JSON** и **Импортировать JSON**. Каталог для создания новых заказов подготавливай в `dev:local`. Разные адреса и порты имеют отдельные хранилища. Импорт переносит отдельные заказы и пропускает дубликаты. Остатки и резервы между адресами хранятся отдельно.

## Что работает в OrderFlow

| Раздел | Возможности |
| --- | --- |
| Вход, регистрация и настройки | Регистрация в приложении создаёт аккаунт с ролью `OPERATOR`. В настройках можно изменить имя и пароль и посмотреть сведения о системе. Вкладка **Интеграции** доступна `ADMIN` для подключения WooCommerce и синхронизации каталога. |
| Товары | Каталог загружается из Backend. `ADMIN` может создавать, редактировать и удалять товары. `OPERATOR` и `WAREHOUSE` могут просматривать каталог. |
| Заказы | Список, поиск по внешнему номеру, фильтры по источнику и статусу, пагинация и кнопка **Обновить заказы**. Список обновляется примерно каждые 10 секунд в активной вкладке и при возврате на неё. В карточке показаны клиент, позиции, суммы, источник и внешний ID. |
| Склад и резерв | Фактический, зарезервированный и доступный остатки, поиск по SKU или названию, выделение низкого остатка и история движений. Приёмка по SKU с подтверждением доступна `ADMIN` и `WAREHOUSE`. `OPERATOR` может просматривать остатки. В заказе видны статус резерва, выделенное количество и причина сбоя с подробностями от Backend. |
| ЮKassa | `ADMIN` и `OPERATOR` могут создать тестовый платёж для заказа с активным резервом и статусом `pending`, `on-hold` или `processing`. В карточке видны сумма, провайдер, статус и внешний ID. После успешной оплаты повторное создание блокируется. |
| Сборка, упаковка и история заказа | Экраны `/picking` и `/packing` реализованы во Frontend и ожидают маршруты `/fulfillment/*`. В текущем Backend этих маршрутов ещё нет. Блок **История заказа** отображает события, когда API передаёт поле `events`. |

Для интеграции очередей Frontend ожидает `GET /fulfillment/{picking|packing}` и `POST /fulfillment/{picking|packing}/{order_id}/{start|complete}`. При подтверждении действия UI передаёт `{ "version": ... }`. При ответе `409` интерфейс сообщает об изменении состояния другим оператором и обновляет данные очереди. События в карточке сортируются по `occurred_at`.

### Сквозная проверка заказа из WooCommerce

1. Войди в OrderFlow под `ADMIN` или `WAREHOUSE` и прими несколько единиц нужного SKU на складе.
2. В админке тестового WooCommerce открой **WooCommerce → Settings → Payments → Take offline payments**. Включи **Cash on delivery**. В **Manage** оставь **Enable for shipping methods** пустым. Для виртуальных товаров также включи **Accept for virtual orders**. Сохрани настройки. [Инструкция WooCommerce](https://woocommerce.com/document/cash-on-delivery/)
3. Оформи заказ на витрине с тем же SKU и запиши его номер. Локальный обработчик проверяет очередь webhook раз в минуту. Найди заказ в [OrderFlow](http://localhost/orders) по внешнему номеру и открой карточку.
4. Сверь позиции и статус резерва. При заказе на 1 штуку из 5 на складе должно стать 5 фактически, 1 зарезервирована и 4 доступны. Для проверки освобождения резерва отмени заказ в WooCommerce. После webhook статус резерва изменится на `released`, а доступный остаток вернётся к 5.

Если новый заказ не появился, проверь доставку webhook.

```powershell
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml logs --since 5m backend | Select-String 'POST /webhooks/woocommerce/order-'
```

Для первого импорта нового заказа ожидается `201 Created`. Повторная доставка может вернуть `200 OK`, при этом в списке остаётся один заказ.

### Тестовая оплата через ЮKassa

Для оплаты через карточку укажи в корневом `.env` `YOOKASSA_SHOP_ID` и `YOOKASSA_SECRET_KEY` **тестового** магазина. Для возврата в локальный OrderFlow используй `YOOKASSA_RETURN_URL=http://localhost/`. После изменения настроек повторно запусти стенд.

1. Выставь в тестовом WooCommerce валюту **RUB** и создай новый заказ с активным резервом. Существующие заказы сохраняют исходную валюту. [Поддерживаемая валюта ЮKassa](https://yookassa.ru/questions/q275/)
2. В OrderFlow открой карточку заказа и нажми **Создать тестовый платёж → Подтвердить → Перейти к тестовой оплате**. Используй тестовую карту, например `5555 5555 5555 4444`, будущий срок действия и CVC `123`. [Документация тестового режима ЮKassa](https://yookassa.ru/developers/payment-acceptance/testing-and-going-live/testing)
3. Проверь, что карточка показывает **Оплачен** после обработки события `payment.succeeded`. Для автоматической доставки ЮKassa нужен доступный HTTPS-адрес вебхука `/api/webhooks/yookassa`. На localhost после успешной тестовой оплаты обработчик можно проверить через [Swagger](http://localhost:8000/docs). Вызови `POST /webhooks/yookassa` с JSON `{"event":"payment.succeeded","object":{"id":"ВНЕШНИЙ_ID_ПЛАТЕЖА"}}`, взяв ID из блока **Оплата**. Backend сверит платёж у ЮKassa. В карточке нажми **Обновить статус оплаты**. [Документация уведомлений ЮKassa](https://yookassa.ru/developers/using-api/webhooks)

## Проверки и сборка

Выполняй из `frontend`.

| Команда | Что проверяет |
| --- | --- |
| `npm run check` | ESLint, тесты Node.js, TypeScript и сборка Vite |
| `npm run test:run` | Тесты сессии, форматов API, локальных заказов, склада и оплаты без запуска Backend |
| `npm run check:api` | `/health` и нужные операции в OpenAPI на `http://127.0.0.1:8000` |
| `npm run check:api -- http://localhost/api` | Те же контракты через Nginx |
| `npm run check:api -- http://localhost:5173/api` | Те же контракты через запущенный `dev:local` |
| `npm run build` | Сборка Vite в `dist/`. Docker использует этот скрипт с `--mode local-api`. |
| `npm run preview` | Локальный просмотр уже собранного `dist/` с адресом API, зашитым при сборке |

Чтобы `check:api` также проверил авторизацию и живые ответы каталога, склада и заказов, передай `ORDERFLOW_CHECK_EMAIL` и `ORDERFLOW_CHECK_PASSWORD` через окружение тестового терминала. Для приёмки, импорта заказов и платежа используй сквозные сценарии выше.

## Архитектура и API

- `src/main.tsx` запускает приложение. В `src/app` настроены провайдеры, защищённые маршруты и переключение режимов.
- `src/pages` содержит экраны, `src/widgets` — общую навигацию и layout, `src/entities` — модели, API-адаптеры и логику предметных областей. Схемы Zod проверяют ответы API и ввод там, где они подключены.
- `src/shared/api/client.ts` добавляет Bearer-токен и обрабатывает `401`. Клиент вызывает `POST /auth/refresh` с JSON `{ "refresh_token": "..." }`, сохраняет новую пару и один раз повторяет исходный запрос. Пара в `localStorage` хранится под ключом `orderflow.session`. Выход очищает локальную сессию и кэш запросов. `GET /auth/me` восстанавливает профиль и роль.
- Backend из этого репозитория использует `GET/POST /products` и `GET/PATCH/DELETE /products/{product_id}`. Адаптер `local-api` преобразует цену и флаг `active` для таблицы и форм.
- `GET /orders` читается постранично. Интерфейс применяет фильтры перед пагинацией таблицы. `GET /orders/{order_id}` возвращает детали, статус резерва и `items[].reserved_quantity`. Статусы резерва — `reserved`, `failed`, `released`, `consumed`, `not_reserved`. Для снятого и списанного резерва количество позиции показывает ранее выделенные единицы.
- Склад использует `GET /inventory`, `POST /inventory/receipts` с JSON `{ "sku": "...", "quantity": 5 }` и `GET /inventory/{product_id}/movements`. После успешной приёмки обновляются остатки и история движений.
- Платёж создаётся через `POST /orders/{order_id}/payments` с заголовком `Idempotence-Key`. Ключ попытки сохраняется для аккаунта и заказа. Карточка обновляет статус ожидающего платежа по тому же ключу, в том числе при возврате во вкладку. Для нового браузера или очищенного хранилища в текущем API отсутствует отдельный маршрут чтения платежа.

## Типичные проблемы

| Симптом | Что проверить |
| --- | --- |
| `docker` не распознаётся или недоступен `dockerDesktopLinuxEngine` | Установи и запусти Docker Desktop, дождись готовности Linux engine, проверь `docker info`. [Установка Docker Desktop на Windows](https://docs.docker.com/desktop/setup/install/windows-install/) |
| Ошибка загрузки `wordpress` или `registry-1.docker.io` | См. [проверку первого запуска с российского IP](#первый-запуск-с-российского-ip). |
| Заказы или склад открылись в тестовом режиме | В `dev:local` добавь `?mode=api`. В Docker серверные экраны находятся на `/orders` и `/inventory`. |
| «Не удалось загрузить остатки» и сообщение об отсутствии API склада | Сверь маршруты в Swagger или выполни `npm run check:api -- http://localhost/api`. Обнови ветку и пересобери стенд, если в контейнере старая версия Backend. |
| Checkout показывает `There are no payment methods available` | Включи **Cash on delivery** в админке WooCommerce. Для виртуальной корзины поставь **Accept for virtual orders**. |
| Проблема со входом или ответ `502` на `/api/*` | Проверь доступность Backend и состояние контейнеров. Для входа убедись, что демо-аккаунт создан или зарегистрирован в текущей БД. |
| Запросы к внешнему API блокируются CORS | Разреши на внешнем Backend origin фронтенда. В Docker и `dev:local` запросы идут через прокси `/api` того же origin. |
