# Playwright's image ships Python 3.12 + Chromium and its system deps.
FROM mcr.microsoft.com/playwright/python:v1.65.2-noble

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/data/app.db
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

# Exactly one worker: the monitor loop runs in-process (DECISIONS D6).
# `exec` makes uvicorn PID 1, so `docker stop` / a redeploy's SIGTERM shuts it down cleanly instead of timing out.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
