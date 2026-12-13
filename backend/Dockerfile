FROM python:3.11-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential gcc g++ \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app PATH="/home/urban/.local/bin:$PATH"
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 urban \
    && useradd --uid 10001 --gid urban --create-home --shell /usr/sbin/nologin urban \
    && mkdir -p /app/data/archive && chown -R urban:urban /app
COPY --from=builder /install /usr/local
COPY --chown=urban:urban backend/ ./backend/
COPY --chown=urban:urban app/ ./app/
COPY --chown=urban:urban migrations/ ./migrations/
COPY --chown=urban:urban scripts/ ./scripts/
COPY --chown=urban:urban alembic.ini ./alembic.ini
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/metrics', timeout=3)" || exit 1
CMD ["/bin/sh", "-c", "celery -A app.worker worker --loglevel=info --concurrency=1 --pool=solo & exec uvicorn backend.main:app --host 0.0.0.0 --port 8000"]
