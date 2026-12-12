FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    MPLCONFIGDIR=/tmp/matplotlib \
    HEARTBEAT_PATH=/tmp/heartbeat

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY app/ app/
COPY prompts/ prompts/

RUN useradd --create-home --uid 1000 agents \
    && mkdir -p /data \
    && chown agents:agents /data
USER 1000:1000

VOLUME ["/data"]

HEALTHCHECK --interval=60s --timeout=10s --start-period=60s --retries=3 CMD ["python", "-m", "app.health"]

CMD ["python", "-m", "app.bot"]
