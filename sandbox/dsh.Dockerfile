FROM node:24.14.1-bookworm-slim

WORKDIR /opt/dsh
COPY sandbox/dsh/package.json sandbox/dsh/package-lock.json ./
RUN npm ci --omit=dev --include=optional --no-audit --no-fund \
    && test "$(node node_modules/@deepseek-ai/dsh/lib/bin.js --version)" = '0.2.2-rc.5'
COPY sandbox/dsh/quantagent.patch.yml sandbox/dsh/entrypoint.mjs sandbox/dsh/workspace.mjs sandbox/dsh/mcp-stdio.mjs sandbox/dsh/model-budget.mjs ./

RUN install -d --owner=node --group=node -m 0700 /state /workspace
# Load native code from immutable image files rather than a noexec /tmp cache.
ENV DSH_HOME=/state NARB_DISABLE_NATIVE_CACHE=1
WORKDIR /workspace
USER node
RUN node -e 'require("/opt/dsh/node_modules/node-addon-require-builtin").getBindingInfo()'
ENTRYPOINT ["node", "/opt/dsh/entrypoint.mjs"]
