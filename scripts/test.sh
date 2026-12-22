#!/usr/bin/env bash
# All tests, in the same PostgreSQL that the server uses. Needs only Docker. GitHub runs them in the same way.
# Only some of them: scripts/test.sh tests/test_store.py
set -euo pipefail
cd "$(dirname "$0")/.."
postgres="$(grep -o 'pgvector/pgvector:[^ ]*' infrastructure/docker-compose.yml)"
docker build --quiet --tag knowledge-tests --file - service <<END > /dev/null
FROM ghcr.io/astral-sh/uv:0.14 AS uv
FROM $postgres
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml /
RUN uv venv --python 3.12 /venv && uv pip install --python /venv -r /pyproject.toml --extra test
ENV PATH=/venv/bin:\$PATH PYTHONPATH=/service PYTHONDONTWRITEBYTECODE=1
WORKDIR /service
END
docker run --rm --volume "$PWD/service:/service:ro" knowledge-tests python -m pytest -q --durations=5 -p no:cacheprovider "$@"
