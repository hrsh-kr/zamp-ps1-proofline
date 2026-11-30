FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PROOFLINE_DATA_DIR=/data \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Dependencies first (cached layer), then the code.
COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install . && pip uninstall -y proofline-engine
COPY app ./app

RUN useradd --create-home --uid 10001 proofline && mkdir -p /data && chown proofline /data
USER proofline

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
