# TinyCUA server + web UI on Linux, with Xvfb (virtual screens) and
# bubblewrap (worker sandbox). See README.md "Run in Docker".

FROM node:24-slim AS web
WORKDIR /web
COPY src/tinycua-web/package.json src/tinycua-web/package-lock.json ./
RUN npm ci
COPY src/tinycua-web/ ./
RUN npm run build

# Debian 13 ships bubblewrap >= 0.11, which has the --overlay options the
# sandbox needs (Debian 12 / Ubuntu 24.04 ship older versions without them).
FROM debian:trixie-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bubblewrap xvfb ca-certificates git curl procps libatomic1 \
    && rm -rf /var/lib/apt/lists/*

ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# System libraries for the Playwright Chromium the runtime downloads at startup.
RUN uv tool run playwright install-deps chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache

WORKDIR /app/src
COPY src/tinycua-sdk/ tinycua-sdk/
COPY src/tinycua/ tinycua/
COPY src/tinycua-backend/ tinycua-backend/
RUN cd tinycua-backend && uv sync --frozen --no-dev
COPY --from=web /web/dist tinycua-web/dist

RUN useradd --create-home --uid 1000 tinycua \
    && mkdir -p /data /workspace \
    && chown tinycua:tinycua /data /workspace
USER tinycua

ENV TINYCUA_DATA_DIR=/data \
    PATH=/app/src/tinycua-backend/.venv/bin:$PATH
VOLUME /data
EXPOSE 8765

# Listens on all interfaces inside the container; compose publishes the port
# on the host's loopback only, because the API has no authentication.
CMD ["tinycua-server", "--host", "0.0.0.0", "--port", "8765"]
