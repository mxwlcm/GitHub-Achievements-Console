FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SOURCE_ROOT=/app \
    DATA_DIR=/app/data

WORKDIR /app

RUN mkdir -p /app/app /app/web /app/data /app/scripts

COPY scripts/ /app/scripts/
COPY cloud-docker/app/ /app/app/
COPY cloud-docker/web/ /app/web/

EXPOSE 8080

CMD ["python", "app/server.py"]
