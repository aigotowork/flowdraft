FROM public.ecr.aws/docker/library/node:24.21.0-bookworm-slim AS web-build
WORKDIR /web
ENV COREPACK_ENABLE_STRICT=0
COPY web/package.json web/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

FROM web-build AS web-review
CMD ["pnpm", "dev", "--host", "0.0.0.0", "--port", "5173"]

FROM public.ecr.aws/docker/library/python:3.11-slim-bookworm
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src/ ./src/
COPY --from=web-build /src/flowdraft/static/ ./src/flowdraft/static/
RUN pip install --no-cache-dir .
ENV FLOWDRAFT_HOME=/data FLOWDRAFT_PROVIDER=mock HOST=0.0.0.0 PORT=8767 PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8767
CMD ["sh", "-c", "flowdraft serve --host ${HOST:-0.0.0.0} --port ${PORT:-8767}"]
