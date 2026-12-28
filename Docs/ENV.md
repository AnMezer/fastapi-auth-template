# Настройки (infra/.env)

Скопируй `infra/.env.example` в `infra/.env` и правь только его. `infra/.env` в git не коммитится, `infra/.env.example` - пример с демо-значениями; новый ключ добавляй в оба файла. `DATABASE_URL` и `REDIS_URL` не задаются: приложение собирает их из `POSTGRES_*` и `REDIS_*`.

## Режим БД

- `DB_BACKEND` - какую БД использовать: `postgres` или `sqlite`.
- `SQLITE_DB_PATH` - файл SQLite в режиме `sqlite`, путь от корня репозитория (например `db.sqlite3`).

## PostgreSQL (режим `postgres`)

- `POSTGRES_USER` - пользователь БД, он же создаётся в контейнере.
- `POSTGRES_PASSWORD` - пароль пользователя БД.
- `POSTGRES_DB` - имя базы данных.
- `POSTGRES_SERVER` - адрес БД для приложения: `localhost`, если приложение на хосте.
- `POSTGRES_OUTER_PORT` - порт БД на хосте (в контейнере всегда 5432).
- При `DB_BACKEND=postgres` пустые `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` дают ошибку старта.

## Пул соединений (только `postgres`)

- `DB_POOL_SIZE` - постоянных соединений в пуле (по умолчанию 5).
- `DB_MAX_OVERFLOW` - дополнительных соединений сверх пула (10).
- `DB_POOL_RECYCLE` - пересоздавать соединение через N секунд (1800).
- `DB_POOL_TIMEOUT` - ждать свободное соединение не дольше N секунд (30).

## Redis (опционально)

- `REDIS_ENABLED` - `True` включает Redis для blacklist, lockout и rate limit, `False` оставляет in-memory.
- `REDIS_PASSWORD` - пароль Redis, обязателен при `REDIS_ENABLED=True`.
- `REDIS_SERVER` - адрес Redis для приложения (`localhost`, если приложение на хосте).
- `REDIS_OUTER_PORT` - порт Redis на хосте (в контейнере 6379).
- `REDIS_PORT` - порт Redis в контейнере, приложением не читается (справочно).

## Docker Compose

- `COMPOSE_PROFILES` - какие сервисы поднимать: `postgres,redis`, `postgres`, `redis` или пусто (ничего).

## Авторизация

- `SECRET_KEY` - ключ подписи JWT, длинная случайная строка (от 32 символов), в проде свой.
- `JWT_ISSUER` - `iss` в токенах; токены с чужим `iss` отклоняются.
- `JWT_AUDIENCE` - `aud` в токенах; токены с чужим `aud` отклоняются.

## API

- `ENABLE_DOCS` - `True` включает `/docs`, `/redoc`, `/openapi.json`, `False` выключает.
- `API_PREFIX` - префикс бизнес-ручек (по умолчанию `/api/v1`), `/health` остаётся в корне.
- `ALLOWED_ORIGINS` - разрешённые CORS-origin: через запятую или JSON-списком, пусто - CORS выключен, `*` не использовать.

## Суперпользователь

- `CREATE_SUPERUSER` - `True` создаёт суперпользователя при старте приложения.
- `SUPERUSER_EMAIL` - email суперпользователя (по нему же вход).
- `SUPERUSER_PASSWORD` - пароль суперпользователя.
- `SUPERUSER_LOGIN` - логин из примера, приложением не используется (вход по email), но поле обязательное.

## Логирование

- `LOG_LEVEL` - `DEBUG`, `INFO`, `WARNING`, `ERROR` или `CRITICAL`.
- `LOG_OUTPUT` - куда писать: `console`, `file` или `both`.
- `LOG_FILE` - путь к файлу логов (по умолчанию `logs/app.log`).
- `LOG_MAX_BYTES` - размер файла до ротации в байтах (10 МБ).
- `LOG_BACKUP_COUNT` - сколько архивных копий хранить (5).
