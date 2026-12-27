# Same Python as the local venv (requirements.txt is pinned to 3.14).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Kolkata

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

# Only the code is baked in. Data (/app/data), logs (/app/logs) and secrets (.env) come from
# docker-compose.yml, so rebuilding an image never touches your database or keys.
COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
