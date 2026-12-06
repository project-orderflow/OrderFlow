# OrderFlow

Back-office платформа управления исполнением заказов.

## Backend и PostgreSQL

Команды выполняются из корня репозитория. Требуется Docker Desktop с Linux engine и Docker Compose v2.

### Первый запуск

Скопируй шаблон настроек и открой локальный файл:

```powershell
Copy-Item .env.example .env
notepad .env
```

Замени `JWT_SECRET_KEY` отдельным случайным секретом. Сгенерировать его можно командой:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`POSTGRES_PASSWORD` — пароль базы. Такой же пароль укажи в `DATABASE_URL` между `orderflow:` и `@postgres`. Это не JWT-секрет. Файл `.env` личный, его не коммитить.

Запусти PostgreSQL и backend:

```powershell
docker compose --env-file .env up --build -d postgres backend
```

При старте backend автоматически применяет ожидающие миграции Alembic. Текущие миграции уже выполнены. Запускать `alembic` вручную на Windows не нужно.

Проверь запуск:

```powershell
docker compose --env-file .env ps
Invoke-WebRequest http://localhost:8000/health
```

API: http://localhost:8000/docs

Создай одинаковые локальные demo-данные:

```powershell
docker compose --env-file .env exec backend python -m orderflow.seed
```

Для входа используй `admin@orderflow.local` и значение `ORDERFLOW_DEMO_PASSWORD` из `.env`.

## Frontend для локальной разработки

В отдельном терминале:

```powershell
Set-Location frontend
npm ci
npm run dev:local
```

`npm ci` нужен при первом запуске и после изменения `package-lock.json`. Открой URL, который покажет Vite, обычно http://localhost:5173.

## Логи backend в реальном времени

Из корня репозитория:

```powershell
docker compose --env-file .env logs -f --tail=100 backend
```

`Ctrl+C` остановит просмотр логов, контейнер продолжит работать.

## Обычный запуск и остановка

После перезагрузки компьютера:

```powershell
docker compose --env-file .env up -d postgres backend
```

Остановить сервисы, сохранив базу:

```powershell
docker compose --env-file .env down
```

Подробное руководство, включая работу с паролями и восстановление, находится в [backend/DOCKER.md](backend/DOCKER.md).

Чтобы запустить все сервисы, включая frontend в Docker/Nginx на http://localhost/:

```powershell
docker compose --env-file .env up --build -d
```

## Запуск OrderFlow и WooCommerce одной командой

WooCommerce запускается отдельным Compose-проектом: в Docker Desktop появятся
две группы — `orderflow` (OrderFlow) и `orderflow-shop` (WordPress и MySQL).
Чтобы Backend мог обращаться к магазину, проекты соединяются общей Docker-сетью
`orderflow-integrations`.

### Первый запуск магазина

При первом запуске создай `.env` из шаблона, если ещё не сделал это выше:

```powershell
Copy-Item .env.example .env
notepad .env
```

Проверь и замени локальные значения `JWT_SECRET_KEY`, `POSTGRES_PASSWORD` и
`DATABASE_URL` по инструкции выше. Если `.env` был создан до добавления
WooCommerce, добавь в него строки `WC_DB_PASSWORD` и `WC_DB_ROOT_PASSWORD` из
нового `.env.example`. Эти параметры
задают пароли только для локальных MySQL и WordPress контейнеров. Не отправляй
свой `.env` другим участникам и не коммить его.

После первоначальной настройки запускай оба Compose-проекта одной командой из
корня репозитория:

```powershell
.\scripts\start.ps1
```

Скрипт создаёт orderflow-integrations, запускает магазин, отдельный
woocommerce-webhook-worker и пересобирает OrderFlow. Worker через WP-CLI
обрабатывает очередь доставки заказных webhook раз в минуту, поэтому
заказы автоматически попадают в OrderFlow без ручного запуска действия в
админке. При первом запуске на пустой базе MySQL WP-CLI устанавливает
WordPress и WooCommerce, импортирует sample_products.csv без скачивания
внешних изображений и запускает первую синхронизацию с PostgreSQL.

Администратор нового магазина входит на http://localhost:8080/wp-admin с
логином `orderflow-admin` и паролем из `WC_ADMIN_PASSWORD` в локальном `.env`.
Если пароль пуст, скрипт генерирует его. Для локального магазина скрипт также
выпускает ключи WooCommerce с правами чтения, если оба ключа в `.env` пустые.
Ключи для уже настроенного магазина можно указать вручную, и скрипт их использует.

При повторном запуске используются те же Docker volumes, каталог и ключи.
Магазин, установленный до добавления автоматизации, сохраняет свой каталог.

Чтобы при запуске также создать три демо-аккаунта в текущей базе OrderFlow:

```powershell
.\scripts\start.ps1 -SeedDemoUsers
```

| Email | Роль |
| --- | --- |
| `admin@orderflow.local` | `ADMIN` |
| `operator@orderflow.local` | `OPERATOR` |
| `warehouse@orderflow.local` | `WAREHOUSE` |

Для новых демо-аккаунтов используется `ORDERFLOW_DEMO_PASSWORD` из `.env`.
При повторном запуске существующие аккаунты сохраняют свои роли и пароли.

При запуске .\scripts\start.ps1 локальный webhook настраивается автоматически:
скрипт сохраняет случайный WOOCOMMERCE_WEBHOOK_SECRET в .env, создаёт или
обновляет один активный webhook order.created с адресом
http://backend:8000/webhooks/woocommerce/order-created и тем же секретом,
который использует backend. Повторный запуск не создаёт дубликаты.
Ручная настройка в WooCommerce для локального магазина не нужна.

Для внешнего магазина (WOOCOMMERCE_BASE_URL не пустой) настрой webhook в
админке самого магазина: тема «Заказ создан», статус «Активно», URL доступный
этому магазину, секрет из WOOCOMMERCE_WEBHOOK_SECRET. Адрес
http://backend:8000 работает только между локальными контейнерами Docker.

### Проверка тестовым заказом

1. Запусти .\scripts\start.ps1 из корня репозитория и дождись сообщения
   «Окружение запущено».
2. Открой http://localhost:8080/wp-admin. Логин — orderflow-admin, пароль —
   WC_ADMIN_PASSWORD из .env.
3. Один раз включи оплату при доставке: WooCommerce → Настройки → Платежи →
   «Оплата при доставке» → Включить. Сохрани настройки.
4. Открой http://localhost:8080, добавь тестовые товары в корзину и оформи заказ.
5. Открой список заказов OrderFlow на http://localhost/orders. Заказ должен
   появиться после отправки webhook; обнови страницу, если список уже открыт.

Проверить доставку webhook в PowerShell можно из корня проекта:

    docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml logs --since 5m backend | Select-String 'POST /webhooks/woocommerce/order-created'

Ожидаемый результат для нового заказа — 201 Created; повторная доставка того
же заказа должна дать 200 OK и не создать второй внутренний заказ. Ответ
200 OK при старте может быть проверочным запросом WooCommerce, он сам по себе
не означает, что был создан заказ. Все доставки и их статус также доступны
в админке WooCommerce → Статус → Журналы; нужный журнал можно найти по
webhook.

Для повторной синхронизации каталога администратор OrderFlow может вызвать
POST /integrations/woocommerce/sync/products в Swagger на
http://localhost:8000/docs.

### После обновления из GitHub

Когда изменения влиты в `main`, из корня проекта выполни:

```powershell
git switch main
git pull --ff-only origin main
.\scripts\start.ps1
```

Для просмотра статуса и логов:

```powershell
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml ps
docker compose --env-file .env -p orderflow -f docker-compose.yml -f docker-compose.integrations.yml logs -f backend
```

Frontend доступен на http://localhost/, API — на http://localhost:8000/docs,
магазин — на http://localhost:8080. Не используй `docker compose down -v` при
обычном обновлении: эта команда удалит локальные данные.
