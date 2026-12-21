FROM docker.io/library/python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    MRUI_HOST=0.0.0.0 \
    MRUI_INPUTS_DIR=/data/inputs \
    MRUI_RESULTS_DIR=/data/results \
    MRUI_QUEUE_DB_PATH=/data/queue/huey.db \
    MRUI_SNRAWARE_WEIGHTS=/data/weights/snraware_small.pt \
    MRUI_SCORE_QMRI_WEIGHTS=/data/weights/score-qmri.pt

RUN useradd --create-home --uid 1000 mrui \
    && mkdir -p /data/config \
    && echo '{}' > /data/config/users.json \
    && chown -R mrui:mrui /data \
    && chmod 700 /data

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY mrui/ mrui/
RUN uv sync --frozen --no-dev --no-editable --no-cache

ENV MRUI_ALGORITHMS_DIR=/algorithms
USER mrui
EXPOSE 8000
HEALTHCHECK --start-period=60s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('MRUI_PORT', '8000') + '/api/health', timeout=5)"
CMD ["prod"]
