# Everything the tests and the command line need, in one image. The working copy is mounted, not copied in:
#   podman build -t jlcq-dev .
#   podman run --rm --network none -v "$PWD:/src:ro" jlcq-dev pytest -q -p no:cacheprovider
FROM docker.io/library/node:24-slim AS node
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
# The CAD kernel of the `step` extra links to these
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libexpat1 && rm -rf /var/lib/apt/lists/*
WORKDIR /deps
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --group dev --extra step --no-cache
ENV PATH=/deps/.venv/bin:/usr/local/bin:/usr/bin:/bin PYTHONPATH=/src/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
