# Настройки (infra/.env)

Скопируй `infra/.env.example` в `infra/.env` и правь только его. `infra/.env` в git не коммитится, `infra/.env.example` - пример с демо-значениями; новый ключ добавляй в оба файла. `DATABASE_URL` и `REDIS_URL` не задаются: приложение собирает их из `POSTGRES_*` и `REDIS_*`.

`TITLE`, `VERSION`, `DESCRIPTION` - необязательные метаданные приложения и OpenAPI (по умолчанию из `Settings`).

## Режим БД

- `DB_BACKEND` - какую БД использовать: `postgres` или `sqlite`.
- `SQLITE_DB_PATH` - файл SQLite в режиме `sqlite`; относительный путь считается от корня репозитория (например `db.sqlite3`), запуск из другого каталога его не меняет.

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

- `REDIS_ENABLED` - `True` включает Redis для blacklist, lockout и rate limit, `False` оставляет in-memory; при нескольких воркерах нужен `True`, иначе состояние у каждого процесса свое.
- `REDIS_PASSWORD` - пароль Redis, обязателен при `REDIS_ENABLED=True`.
- `REDIS_SERVER` - адрес Redis для приложения (`localhost`, если приложение на хосте).
- `REDIS_OUTER_PORT` - порт Redis на хосте (в контейнере 6379).

## Reverse proxy

- За обратным прокси задайте `FULLAUTH_TRUSTED_PROXY_HEADERS=X-Forwarded-For` (или другой доверенный заголовок) и `FULLAUTH_TRUSTED_PROXY_COUNT=1` (число доверенных прокси). Иначе rate limit видит IP прокси, и общий лимит логинов действует на всех клиентов. Без прокси оставляйте значения по умолчанию.

## Docker Compose

- `COMPOSE_PROFILES` - какие сервисы поднимать: `postgres,redis`, `postgres`, `redis` или пусто (ничего).
- Порты БД и Redis проброшены только на `127.0.0.1` (`POSTGRES_OUTER_PORT`, `REDIS_OUTER_PORT`).

## Авторизация

- `SECRET_KEY` - ключ подписи JWT, случайные 32+ байта, в проде свой; сгенерировать: `uv run fullauth secret`. Демо-значение из примера при старте пишет предупреждение `config.demo_secret_key`.
- `JWT_ISSUER` - `iss` в токенах; токены с чужим `iss` отклоняются.
- `JWT_AUDIENCE` - `aud` в токенах; токены с чужим `aud` отклоняются.
- `ACCESS_TOKEN_EXPIRE_MINUTES` - срок жизни access-токена в минутах (по умолчанию 30).
- `REFRESH_TOKEN_EXPIRE_DAYS` - срок жизни refresh-токена в днях (30).
- `JWT_LEEWAY_SECONDS` - допуск по времени при проверке JWT в секундах (30; 0 отключает допуск).
- `PASSWORD_MIN_LENGTH` - минимальная длина пароля (8); короткие пароли отклоняются при регистрации и смене пароля.
- `PASSWORD_REQUIRE_UPPERCASE` - требовать заглавную букву в пароле (по умолчанию `False`).
- `PASSWORD_REQUIRE_LOWERCASE` - требовать строчную букву в пароле (`False`).
- `PASSWORD_REQUIRE_DIGIT` - требовать цифру в пароле (`False`).
- `PASSWORD_REQUIRE_SPECIAL` - требовать спецсимвол в пароле (`False`; допустимые символы: `!@#$%^&*(),.?":{}|<>`).
- Проверки `PASSWORD_*` действуют при регистрации и смене пароля; пароль суперпользователя из `SUPERUSER_PASSWORD` при старте не проверяется.
- Остальные переменные `FULLAUTH_*` опциональны: `FullAuthConfig` читает их из окружения и файла `.env` в текущей директории, но перечисленные выше поля передаются явно и имеют приоритет.

## API

- `ENABLE_DOCS` - `True` включает `/docs`, `/redoc`, `/openapi.json`, `False` выключает; в проде `False`.
- `API_PREFIX` - префикс бизнес-ручек (по умолчанию `/api/v1`), `/health` остаётся в корне; должен начинаться с `/` и не заканчиваться на `/`.
- `ALLOWED_ORIGINS` - разрешённые CORS-origin: через запятую или JSON-списком, пусто - CORS выключен. Каждый элемент вида `http://host[:port]` или `https://host[:port]` без пути; `*` и пути отклоняются при старте.

## Суперпользователь

- `CREATE_SUPERUSER` - `True` создаёт суперпользователя при старте приложения.
- `SUPERUSER_EMAIL` - email суперпользователя (по нему же вход), обязателен только при `CREATE_SUPERUSER=True`.
- `SUPERUSER_PASSWORD` - пароль суперпользователя, обязателен только при `CREATE_SUPERUSER=True`.

## Логирование

- `LOG_LEVEL` - `DEBUG`, `INFO`, `WARNING`, `ERROR` или `CRITICAL`.
- `LOG_OUTPUT` - куда писать: `console`, `file` или `both`.
- `LOG_FILE` - путь к файлу логов (по умолчанию `logs/app.log`); относительный путь считается от корня репозитория.
- `LOG_MAX_BYTES` - размер файла до ротации в байтах (10 МБ).
- `LOG_BACKUP_COUNT` - сколько архивных копий хранить (5).
