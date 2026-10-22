FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libgomp1 is the OpenMP runtime pyarrow and duckdb link against.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/api

RUN pip install --no-cache-dir "uv==0.11.26"

# Dependencies first so a source-only change does not reinstall the world.
COPY pyproject.toml ./
RUN uv pip install --system --no-cache \
    "fastapi>=0.115" \
    "uvicorn[standard]>=0.34" \
    "pydantic>=2.10" \
    "pydantic-settings>=2.7" \
    "sqlalchemy>=2.0.36" \
    "alembic>=1.14" \
    "python-calamine>=0.3" \
    "pyarrow>=17.0" \
    "duckdb>=1.1" \
    "python-multipart>=0.0.20" \
    "argon2-cffi>=23.1" \
    "itsdangerous>=2.2" \
    "httpx>=0.28"

COPY app ./app

RUN mkdir -p /srv/api/data/storage

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
