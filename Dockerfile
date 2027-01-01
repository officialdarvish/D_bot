# syntax=docker/dockerfile:1
# Official multi-architecture Xray image, pinned to the existing 26.9.9 release.
ARG XRAY_IMAGE=ghcr.io/xtls/xray-core:26.9.9@sha256:45338c4df61fda061c47ce62aafda6c5d7d59cbdefc33f2e335d8b0c748b748a
ARG XRAY_SOURCE=image
FROM ${XRAY_IMAGE} AS xray-image

FROM node:24-bookworm-slim AS frontend-build
WORKDIR /frontend
ARG NODE_BUILD_MAX_OLD_SPACE_SIZE=768
ENV NODE_OPTIONS="--max-old-space-size=${NODE_BUILD_MAX_OLD_SPACE_SIZE}"

ENV NEXT_TELEMETRY_DISABLED=1 \
    NPM_CONFIG_AUDIT=false \
    NPM_CONFIG_FUND=false \
    NPM_CONFIG_UPDATE_NOTIFIER=false \
    NPM_CONFIG_FETCH_RETRIES=5 \
    NPM_CONFIG_FETCH_RETRY_MINTIMEOUT=20000 \
    NPM_CONFIG_FETCH_RETRY_MAXTIMEOUT=120000 \
    NPM_CONFIG_FETCH_TIMEOUT=600000

COPY frontend/package*.json ./
RUN npm install -g npm@10.9.3 --no-audit --no-fund --registry=https://registry.npmjs.org
RUN npm ci --include=dev --no-audit --no-fund --registry=https://registry.npmjs.org \
    && test -x node_modules/.bin/next
COPY frontend ./
RUN npm run build

FROM python:3.11-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

ARG RECEIPTS_OCR_PACKAGES=
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates fonts-dejavu-core unzip ${RECEIPTS_OCR_PACKAGES} \
    && rm -rf /var/lib/apt/lists/*

# Stamp only the fresh static export from this source and backend version.
FROM runtime-base AS frontend-artifact
WORKDIR /artifact-source
COPY VERSION update.json ./
COPY frontend ./frontend
COPY app/core/frontend_artifact.py ./app/core/frontend_artifact.py
COPY --from=frontend-build /frontend/out ./frontend_out
RUN python app/core/frontend_artifact.py stamp --root /artifact-source \
    && python app/core/frontend_artifact.py verify --root /artifact-source

# Optional archive/local-file route; BuildKit skips it for the default image source.
FROM runtime-base AS xray-archive
ARG XRAY_VERSION=26.9.9
ARG TARGETARCH
COPY scripts/install-xray.sh /tmp/install-xray.sh
COPY build/xray/ /tmp/dbot-xray-local/
RUN --mount=type=cache,id=dbot-xray-archives,target=/var/cache/dbot-xray,sharing=locked \
    XRAY_VERSION="${XRAY_VERSION}" TARGETARCH="${TARGETARCH}" sh /tmp/install-xray.sh

FROM runtime-base AS xray-disabled
RUN mkdir -p /usr/local/bin && touch /usr/local/bin/xray && chmod 0444 /usr/local/bin/xray

FROM xray-${XRAY_SOURCE} AS xray-source

FROM runtime-base AS runtime
# Independent of Python requirements and application source: reuse Docker's Xray layers.
COPY --from=xray-source /usr/local/bin/xray /usr/local/bin/xray
RUN if [ -x /usr/local/bin/xray ]; then /usr/local/bin/xray version; fi

COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY VERSION update.json ./
COPY app ./app
COPY frontend/lib/miniapp-copy-catalog.json ./frontend/lib/miniapp-copy-catalog.json
COPY frontend/lib/panel-themes.json ./frontend/lib/panel-themes.json
COPY scripts ./scripts
# Stop incomplete source deployments before an image with broken bot buttons is released.
RUN python scripts/check_runtime_files.py
COPY --from=frontend-artifact /artifact-source/frontend_out ./frontend_out
RUN groupadd --system --gid 10001 appuser \
    && useradd --system --uid 10001 --gid 10001 --home-dir /app --no-create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app \
    && install -d -o appuser -g appuser -m 0700 /tmp/dbot-artifacts \
        /var/lib/dbot/receipt-license /var/lib/dbot/backup /var/lib/dbot/installation /var/lib/dbot/update

USER appuser
RUN python -m app.core.frontend_artifact verify

CMD ["python", "-m", "app.main"]
