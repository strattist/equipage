FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e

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
