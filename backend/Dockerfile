# TalentOrbit API image. Build from the repository root:
#   docker build -f backend/Dockerfile -t talentorbit-api .
#
# Needs no persistent disk: resumes are held in the database only while they
# are processed (app/data_retention.py), so it runs on free hosting plans.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TESSERACT_CMD=/usr/bin/tesseract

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

RUN useradd --system --uid 10001 --no-create-home talentorbit
USER talentorbit
WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8000\")}/health', timeout=4)"

# Database migrations run on start (free plans have no pre-deploy step);
# set RUN_MIGRATIONS=0 to skip them.
CMD ["sh", "-c", "if [ \"${RUN_MIGRATIONS:-1}\" = 1 ]; then python -m alembic -c ../alembic.ini upgrade head || exit 1; fi; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
