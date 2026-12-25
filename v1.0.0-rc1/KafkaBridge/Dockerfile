# slim: without compilers and libraries the bridges don't use, so fewer
# packages under the GPL to distribute with their source (#1527)
# Lint and tests, with the development dependencies; nothing of this stage ships
FROM node:24-slim AS test
COPY alerta/ /opt/alerta/
COPY debeziumBridge/ /opt/debeziumBridge/
COPY ngsildUpdates/ /opt/ngsildUpdates/
COPY mqttBridge /opt/mqttBridge
COPY timescaledb/ /opt/timescaledb/
COPY shims/ /opt/shims/
ADD package.json /opt/package.json
ADD package-lock.json /opt/package-lock.json
COPY lib/ /opt/lib/
COPY config/ /opt/config/
ADD test/ /opt/test/
ADD .eslintrc.json /opt/.eslintrc.json
WORKDIR /opt
# npm ci installs exactly what package-lock.json pins. The lockfile used to be
# copied to / instead of /opt, so `npm install` ignored it and every build took
# the newest release of every dependency -- mqtt.js 5.16.0 arrived that way and
# broke the bridge's reconnect without a single line of our code changing.
RUN npm ci && npm run lint && npm run test && touch /opt/tested

# The bridges with their runtime dependencies only: the same pinned versions, without the
# development dependencies, the tests and their configuration (#1527)
FROM node:24-slim
COPY alerta/ /opt/alerta/
COPY debeziumBridge/ /opt/debeziumBridge/
COPY ngsildUpdates/ /opt/ngsildUpdates/
COPY mqttBridge /opt/mqttBridge
COPY timescaledb/ /opt/timescaledb/
COPY shims/ /opt/shims/
ADD package.json /opt/package.json
ADD package-lock.json /opt/package-lock.json
COPY lib/ /opt/lib/
COPY config/ /opt/config/
WORKDIR /opt
# built only after the tests passed: BuildKit skips a stage nothing copies from
COPY --from=test /opt/tested /opt/tested
RUN npm ci --omit=dev && rm /opt/tested
# none of the development dependencies ships
RUN node -e 'const d = Object.keys(require("./package.json").devDependencies || {}).filter((m) => require("fs").existsSync("node_modules/" + m)); if (d.length) { console.error("development dependencies in the image: " + d.join(" ")); process.exit(1) }'
ENV NODE_ENV=production
USER 9999
