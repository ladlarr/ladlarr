# syntax=docker/dockerfile:1
# Ladlarr: one image, UI built in, data in /config.
#
# The base images are build arguments so a registry mirror can be used, e.g.
#   docker build --build-arg NODE_IMAGE=mirror.gcr.io/library/node:22-alpine \
#                --build-arg PYTHON_IMAGE=mirror.gcr.io/library/python:3.12-slim .
ARG NODE_IMAGE=node:22-alpine
ARG PYTHON_IMAGE=python:3.12-slim

# ---- web UI ---------------------------------------------------------------
# The UI is plain static files, so build it once on the build machine even
# when the image targets another architecture.
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite writes to ../backend/ladlarr/static
RUN mkdir -p /src/backend/ladlarr && npm run build

# ---- app --------------------------------------------------------------------
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LADLARR__DATA_DIR=/config

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY backend/ladlarr ./backend/ladlarr
COPY --from=ui /src/backend/ladlarr/static ./backend/ladlarr/static
RUN pip install . && rm -rf /app/backend /root/.cache

# Runs as an unprivileged user; override with `user:` in compose to match the
# owner of your /config directory.
RUN useradd --uid 1000 --user-group --no-create-home --home-dir /config ladlarr \
 && mkdir -p /config && chown ladlarr:ladlarr /config
USER ladlarr
VOLUME /config
EXPOSE 5252

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/ping' % os.environ.get('LADLARR__SERVER__PORT', '5252'), timeout=4)"

ENTRYPOINT ["ladlarr"]
CMD ["serve"]
