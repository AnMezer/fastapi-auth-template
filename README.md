# Auth Template

Шаблон FastAPI-проекта с авторизацией.

## Требования
- Python 3.13+
- uv
- Docker

## Запуск инфраструктуры

```bash
docker compose -f infra/docker-compose.yml up -d
```

## Запуск проекта
uv run uvicorn src.main:app --reload --port 8001
