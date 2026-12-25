FROM python:3.11 as plint
ADD submitjob/ submitjob
RUN pip3 install flake8 && flake8 submitjob/job.py

# Node.js 24 brings npm 11: npm 10 checks package-lock.json without the range-scoped overrides
# of package.json, so its npm ci refuses the lock file
FROM node:24 as nodelint
ADD gateway.js gateway.js
ADD package.json package.json
ADD package-lock.json package-lock.json
ADD lib/ lib
ADD test test
ADD .eslintrc.json .eslintrc.json
WORKDIR /
# npm ci installs exactly what package-lock.json pins, the versions the licence scan saw
RUN npm ci && npm run lint && npm run test

FROM flink:1.20.4 as flink

# The functions of shacl2flink's SPARQL_ENGINE=ladder. No Maven: they need the
# jars of Flink only.
FROM eclipse-temurin:11-jdk as sparqludf
COPY --from=flink /opt/flink/lib /flink-lib
ADD sparql-udf/ /sparql-udf
WORKDIR /sparql-udf
RUN ./build.sh /flink-lib sparql-udf.jar

# The planner of the Build's plan check (shacl2flink's make test-flink-plan,
# #1236): this Flink, the ladder's functions and the connector jars of the
# validation's tables, without the gateway, Node.js or PyFlink.
# docker build --target plan; the image below doesn't use this stage.
FROM flink AS plan
COPY --from=sparqludf /sparql-udf/sparql-udf.jar /opt/flink/lib/
RUN --mount=type=cache,id=maven-repo,target=/root/.m2/repository,sharing=locked \
    --mount=type=bind,source=maven-jar.sh,target=/usr/local/bin/maven-jar.sh \
    sh /usr/local/bin/maven-jar.sh org/apache/flink flink-sql-connector-kafka 3.3.0-1.20 /opt/flink/lib && \
    sh /usr/local/bin/maven-jar.sh org/apache/flink flink-sql-connector-postgres-cdc 3.4.0 /opt/flink/lib

# Python for PyFlink, built here so that the compilers and -dev packages it needs stay out
# of the image (#1527): only /usr/local goes on. The newest Python PyFlink 1.20 supports. The
# shipped base already has the libraries its modules link to (libssl, zlib, libbz2, libffi,
# liblzma).
FROM flink AS python
ARG PYTHON_VERSION=3.11.18
# The Python packages, every one at its version and hash (requirements.in says how to lock them again)
COPY requirements.txt check_python_lock.py /tmp/
RUN apt-get update -y && \
    apt-get install -y --no-install-recommends build-essential libssl-dev zlib1g-dev libbz2-dev libffi-dev liblzma-dev && \
    wget -q --tries=5 --waitretry=10 --retry-connrefused --retry-on-http-error=429,500,502,503,504 \
      https://www.python.org/ftp/python/${PYTHON_VERSION}/Python-${PYTHON_VERSION}.tgz && \
    tar -xf Python-${PYTHON_VERSION}.tgz && \
    cd Python-${PYTHON_VERSION} && \
    ./configure --without-tests --enable-shared && \
    make -j6 && \
    make install && \
    ldconfig /usr/local/lib && \
    cd .. && rm -rf Python-${PYTHON_VERSION} Python-${PYTHON_VERSION}.tgz && \
    ln -s /usr/local/bin/python3 /usr/local/bin/python && \
    pip3 install --no-cache-dir --require-hashes -r /tmp/requirements.txt && \
    python /tmp/check_python_lock.py /tmp/requirements.txt && \
    python -c "import ssl, zlib, bz2, lzma, ctypes, pyflink"

FROM flink
COPY --from=sparqludf /sparql-udf/sparql-udf.jar /opt/flink/lib/

# nvm from the release archive of its tag, checked by its sha256: its install.sh would fetch nvm's files from
# raw.githubusercontent.com itself, without retries, and failed builds on that (#1665)
ARG NVM_VERSION=0.39.1
ARG NVM_SHA256=4b6f6af05f94839b1116d661adb7d3af4ac17a7f10c280cdf84be084c7ab3b61
RUN curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors -o /tmp/nvm.tar.gz \
        "https://github.com/nvm-sh/nvm/archive/refs/tags/v${NVM_VERSION}.tar.gz" && \
    echo "${NVM_SHA256}  /tmp/nvm.tar.gz" | sha256sum -c - && \
    mkdir -p "$HOME/.nvm" && tar -xzf /tmp/nvm.tar.gz -C "$HOME/.nvm" --strip-components=1 && rm -f /tmp/nvm.tar.gz
ENV NVM_DIR="$HOME/.nvm"
RUN NVM_DIR="$HOME/.nvm" && [ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh" && nvm --version
# nvm downloads Node.js from nodejs.org without retries: try again a few times
RUN . $HOME/.nvm/nvm.sh && for attempt in 1 2 3 4 5; do nvm install 24 && break; [ "$attempt" = 5 ] && exit 1; sleep 15; done && node --version
RUN mkdir -p /opt/gateway
ENV SIMPLE_FLINK_SQL_GATEWAY_ROOT=/opt/flink
ENV NODE_ENV=production
ENV NODEJSPATH=/.nvm/versions/node/v*/bin
ENV NODE_PATH=/.nvm/versions/node/v*/lib/node_modules
WORKDIR /opt/gateway
#ADD gateway.js gateway.js
COPY --from=nodelint gateway.js gateway.js
ADD package.json package.json
ADD package-lock.json package-lock.json
ADD lib/ lib
COPY --from=plint submitjob submitjob
# The jars from Maven Central go through the cache mount maven-repo (#1181),
# fetched by maven-jar.sh, which is bind-mounted and not part of the image.
RUN --mount=type=cache,id=maven-repo,target=/root/.m2/repository,sharing=locked \
    --mount=type=bind,source=maven-jar.sh,target=/usr/local/bin/maven-jar.sh \
    sh /usr/local/bin/maven-jar.sh org/apache/flink flink-sql-connector-kafka 3.3.0-1.20 jars
#RUN mkdir -p jars && cd jars && wget https://repo1.maven.org/maven2/org/apache/flink/flink-sql-connector-kafka/1.16.1/flink-sql-connector-kafka-1.16.1.jar
# exactly what package-lock.json pins, without the development dependencies
RUN . $HOME/.nvm/nvm.sh && npm ci --omit=dev
# and none of the development dependencies is in it
RUN . $HOME/.nvm/nvm.sh && node -e 'const d = Object.keys(require("./package.json").devDependencies || {}).filter((m) => require("fs").existsSync("node_modules/" + m)); if (d.length) { console.error("development dependencies in the image: " + d.join(" ")); process.exit(1) }'
ADD sql-client-defaults.yaml /opt/flink/conf/


# Python with PyFlink from the stage above, without its build tools
COPY --from=python /usr/local /usr/local
RUN ldconfig /usr/local/lib && python --version
# what ships has no compiler, linker or make (#1527)
RUN for tool in gcc g++ cc c++ make ld as; do if command -v "$tool"; then echo "$tool in the image" >&2; exit 1; fi; done
RUN mkdir -p /opt/flink/plugins/s3 && cp /opt/flink/opt/flink-s3-fs-hadoop-*.jar /opt/flink/plugins/s3
RUN --mount=type=cache,id=maven-repo,target=/root/.m2/repository,sharing=locked \
    --mount=type=bind,source=maven-jar.sh,target=/usr/local/bin/maven-jar.sh \
    sh /usr/local/bin/maven-jar.sh org/apache/flink flink-sql-connector-postgres-cdc 3.4.0 /opt/flink/lib

USER 9999
ENTRYPOINT [ "node ./gateway.js" ]
