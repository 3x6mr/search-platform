# One image for the API and the worker (Railway runs it as two services).
# Build from the repository root:  docker build -f infra/Dockerfile .
FROM python:3.12-slim-bookworm

# Tools the worker needs: ffmpeg (media), Tesseract (OCR), LibreOffice Writer (DOCX -> PDF)
# plus common fonts so converted documents keep their layout.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara \
      libreoffice-writer-nogui fonts-dejavu-core fonts-liberation fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 PATH="/app/api/.venv/bin:$PATH"

WORKDIR /app/api
# Dependencies first (cached between builds), then the code.
COPY api/pyproject.toml api/uv.lock api/.python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY api/app ./app
COPY infra/migrations /app/infra/migrations

# Never run as root: parsers handle untrusted files.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app
USER app

ENV LOG_FORMAT=json OCR_LANGUAGES=eng+ara
EXPOSE 8000
# Default: the API. The worker service overrides this with `python -m app.worker`.
CMD ["sh", "-c", "exec uvicorn app.asgi:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
