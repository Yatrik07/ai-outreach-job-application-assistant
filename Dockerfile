FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_DATA_DIR=/app/runtime/data \
    APP_ENV_FILE=/app/runtime/.env \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0

WORKDIR /app

# Browser-tab attach needs a browser on the host, so the container never runs one.
# Chromium and its shared-library stack are intentionally not installed here — that
# is roughly half the image size for a feature the container cannot use. The
# screenshot and manual extraction modes work without it.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        curl \
        ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./

RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# The legacy PyQt desktop UI (main.py, ui/) is not copied — it needs PyQt6, which is
# not a dependency of the Streamlit app, and it cannot run headless in a container.
COPY config ./config
COPY modules ./modules
COPY utils ./utils
COPY streamlit_app.py ./streamlit_app.py
COPY LICENSE ./LICENSE
COPY readme.md ./readme.md

RUN mkdir -p /app/runtime/data/resumes && \
    useradd --create-home --shell /bin/bash appuser && \
    chown -R appuser:appuser /app

USER appuser

VOLUME ["/app/runtime"]

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD curl --fail http://localhost:8501/_stcore/health || exit 1

CMD ["streamlit", "run", "streamlit_app.py"]
