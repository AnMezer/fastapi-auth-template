# FastAPI Auth Template

Шаблон проекта на FastAPI с готовой системой аутентификации и авторизации на базе `fastapi-fullauth`.

## Стек
- Python 3.13
- FastAPI
- SQLAlchemy
- Alembic
- FastAPI-Fullauth
- uv
- Docker / Docker Compose
- PostgreSQL

## Требования
- `uv`
- `docker`, `docker compose`

## Запуск проекта

1. Настройка окружения:
   Скопируйте файл с примером переменных окружения и заполните необходимые значения.
   ```bash
   cp infra/.env.example infra/.env
   ```
2. Запуск инфраструктуры (база данных):
```bash
docker compose -f infra/docker-compose.yml up -d
```
3. Установка зависимостей:
```bash
uv sync
```
4. Применение миграций:
```bash
uv run alembic upgrade head
```
5. Запуск приложения:
```bash
uv run uvicorn src.main:app --reload --port 8001
```

Документация API доступна по адресу: http://127.0.0.1:8001/docs

## Тесты

```bash
uv run pytest
```

Тесты поднимают Postgres в Docker-контейнере автоматически (testcontainers, образ,
как в `infra/docker-compose.yml`), поэтому нужен только
запущенный Docker: поднимать `docker compose` перед тестами не требуется. Таблицы
`fullauth_*` очищаются перед каждым тестом.


## Линтер

```bash
uv run ruff check
```
