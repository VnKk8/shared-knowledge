# syntax=docker/dockerfile:1
FROM python:3.12.16-slim-bookworm

LABEL org.opencontainers.image.source=https://github.com/VnKk8/shared-knowledge

WORKDIR /app
COPY pyproject.toml .
COPY knowledge knowledge
RUN pip install --no-cache-dir . && rm -rf build *.egg-info && useradd --create-home --uid 1000 knowledge

USER knowledge
# Mem0 wants a folder of its own, and may not send usage data anywhere.
ENV PYTHONUNBUFFERED=1 MEM0_TELEMETRY=false MEM0_DIR=/home/knowledge/mem0 KNOWLEDGE_HOST=0.0.0.0
EXPOSE 8100
HEALTHCHECK --interval=10s --timeout=5s --retries=3 --start-period=30s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=4).close()"]
CMD ["python", "-m", "knowledge.api"]
