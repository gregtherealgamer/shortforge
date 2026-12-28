FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STORAGE_DIR=/srv/storage \
    WHISPER_MODEL=small \
    WHISPER_DEVICE=cpu \
    WHISPER_COMPUTE_TYPE=int8

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgomp1 ca-certificates fonts-dejavu-core && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt requirements-reframe.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-reframe.txt
COPY app ./app
RUN mkdir -p /srv/storage/uploads /srv/storage/clips

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
