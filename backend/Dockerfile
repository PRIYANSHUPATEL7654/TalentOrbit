# TalentOrbit API image. Build from the repository root:
#   docker build -f backend/Dockerfile -t talentorbit-api .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TESSERACT_CMD=/usr/bin/tesseract \
    RESUME_STORAGE_DIR=/var/data/resumes

# Tesseract OCR for scanned PDF resumes.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY alembic.ini ./
COPY backend/app backend/app
COPY backend/migrations backend/migrations
COPY backend/scripts backend/scripts

# Runs as root so the hosting provider's persistent disk (mounted root-owned
# at /var/data on Render) is writable for stored resumes.
RUN mkdir -p /var/data/resumes
WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8000\")}/health', timeout=4)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
