FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.11-slim-bookworm
RUN useradd --system --create-home careerp && mkdir -p /data && chown careerp /data
WORKDIR /app
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV PYTHONPATH=/app/backend CAREERPILOT_DATA_DIR=/data PLAYWRIGHT_BROWSERS_PATH=/opt/playwright PYTHONUNBUFFERED=1
RUN python -m playwright install --with-deps chromium
COPY backend/ backend/
COPY --from=frontend /build/dist frontend/dist/
USER careerp
EXPOSE 8765
CMD ["sh", "-c", "python -m alembic -c backend/alembic.ini upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8765 --no-access-log"]

