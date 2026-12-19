# Lockdress for judges: Postgres 16 + Python + Node in one image; the container runs scripts/judge-run.sh.
#   docker build -f docker/Dockerfile -t lockdress .
#   docker run --rm lockdress                 # make plug-test (kill -9 + resume + audit)
#   docker run --rm lockdress test            # pytest + npm test
FROM node:22-bookworm-slim AS node
FROM postgres:16-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && apt-get update -q && apt-get install -yq --no-install-recommends python3 python3-venv curl ca-certificates make git \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -m -u 1000 lockdress
WORKDIR /app
COPY --chown=lockdress:lockdress . /app
USER lockdress
ENV LOCKDRESS_PG_BIN=/usr/lib/postgresql/16/bin LOCKDRESS_JUDGE_DIR=/app/runs/judge PGPORT=55432
RUN python3 -m venv .venv && .venv/bin/pip install -q -e . pytest pytest-cov && npm ci --no-audit --no-fund \
 && (scripts/get-squawk.sh || true)
ENTRYPOINT ["scripts/judge-run.sh"]
CMD ["plug-test"]
