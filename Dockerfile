FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app app \
    && mkdir -p /data /app/logs \
    && chown app:app /data /app/logs

COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock

COPY tripplanner ./tripplanner
COPY prompts ./prompts
COPY schemas ./schemas
COPY data ./data

USER app
EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn tripplanner.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=* --no-access-log"]
