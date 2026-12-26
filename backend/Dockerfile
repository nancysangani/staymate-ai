# Production image. Build from the repository root:
#   docker build -t staymate-api backend
FROM python:3.13.18-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

COPY requirements-runtime.txt .
RUN pip install -r requirements-runtime.txt

# Named one by one, so that no local file can slip into the image.
COPY alembic.ini .
COPY app app
COPY migrations migrations

RUN useradd --system --uid 10001 staymate
USER staymate

EXPOSE 8000

# One worker, because rate limits are kept in memory. No access log, because
# it would record booking references. The host provides PORT.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --no-access-log"]
