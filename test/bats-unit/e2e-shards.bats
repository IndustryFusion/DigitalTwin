#!/usr/bin/env bats
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Which K8s e2e shards a pull request runs, from the paths it changes.

bats_require_minimum_version 1.5.0

SCRIPT="${BATS_TEST_DIRNAME}/../../.github/scripts/e2e-shards.sh"
SUITES_DIR="${BATS_TEST_DIRNAME}/../bats"

select_for() {
    printf '%s\n' "$@" | bash "${SCRIPT}" select
}

@test "every suite directory belongs to exactly one shard" {
    assigned=""
    for shard in $(bash "${SCRIPT}" list); do
        assigned="${assigned} $(bash "${SCRIPT}" suites "${shard}")"
    done
    for dir in "${SUITES_DIR}"/test-*/; do
        name=$(basename "${dir}")
        count=$(echo "${assigned}" | tr ' ' '\n' | grep -cx "${name}" || true)
        [ "${count}" -eq 1 ] || { echo "${name} is in ${count} shards"; false; }
    done
}

@test "every suite a shard names exists" {
    for shard in $(bash "${SCRIPT}" list); do
        for suite in $(bash "${SCRIPT}" suites "${shard}"); do
            [ -d "${SUITES_DIR}/${suite}" ] || { echo "${shard}: ${suite} missing"; false; }
        done
    done
}

@test "an agent change runs only the device shard" {
    run select_for NgsildAgent/lib/utils.js NgsildAgent/test/foo.js
    [ "${output}" = '["device"]' ]
}

@test "a shacl2flink change runs the flink and flink-deploy shards" {
    run select_for semantic-model/shacl2flink/create_sql_checks_from_shacl.py
    [ "${output}" = '["flink","flink-deploy"]' ]
    run select_for semantic-model/shacl2flink/tests/bats/test-shacl-flink-deploy/test-shacl-flink-deploy.bats
    [ "${output}" = '["flink","flink-deploy"]' ]
}

@test "every path that selects flink selects flink-deploy, except the suites only flink runs" {
    for path in KafkaBridge/lib/mqttBridge.js DebeziumPostgresConnector/Dockerfile \
                .github/actions/debezium-archive/action.yml Fuseki/Dockerfile helm/charts/fuseki/values.yaml \
                helm/charts/scorpio/values.yaml helm/charts/alerta/values.yaml \
                semantic-model/shacl2flink/docs/files/shacl.ttl semantic-model/shacl2flink/Makefile \
                FlinkSqlGateway/Dockerfile FlinkOperatorWithCoreServices/pom.xml \
                FlinkSqlServicesOperator/beamsqlstatementsetoperator.py helm/charts/flink/values.yaml \
                helm/charts/sql-core/values.yaml helm/helmfile-shacl.yaml .env test/install-platform.sh; do
        run select_for "${path}"
        [[ "${output}" == *'"flink","flink-deploy"'* ]] || { echo "${path}: ${output}"; false; }
    done
    for path in test/bats/test-core-sql-services/test-alerta-bulk-filter.bats test/bats/test-jobs/platform-watchdog.bats; do
        run select_for "${path}"
        [[ "${output}" == *'"flink"'* && "${output}" != *flink-deploy* ]] || { echo "${path}: ${output}"; false; }
    done
}

@test "the flink-deploy shard has no suites below test/bats" {
    run bash "${SCRIPT}" suites flink-deploy
    [ "${status}" -eq 0 ]
    [ -z "${output}" ]
}

@test "the workflows run the deploy suite alone in flink-deploy, and both e2e targets in the nightly" {
    e2e="${BATS_TEST_DIRNAME}/../../.github/workflows/k8s-e2e.yaml"
    nightly="${BATS_TEST_DIRNAME}/../../.github/workflows/k8s-tests.yaml"
    makefile="${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink/Makefile"
    grep -q "if: matrix.shard != 'flink-deploy'" "${e2e}"
    grep -q "matrix.shard == 'flink-deploy' && 'test-flink-deploy-e2e' || matrix.shard == 'flink-throughput' && 'test-flink-throughput-e2e' || 'test-flink-e2e'" "${e2e}"
    grep -q "make test-flink-deploy-e2e" "${nightly}"
    grep -q "make test-flink-e2e" "${nightly}"
    # the deploy suite runs in test-flink-deploy-e2e only
    run awk '/^test-flink-e2e:/{t=1; next} /^[a-z0-9-]+:/{t=0} t && /test-shacl-flink-deploy/' "${makefile}"
    [ -z "${output}" ]
    run awk '/^test-flink-deploy-e2e:/{t=1; next} /^[a-z0-9-]+:/{t=0} t && /bats test-shacl-flink-deploy/' "${makefile}"
    [ -n "${output}" ]
}

@test "a change to the ladder's own files runs the ladder shard too" {
    local path
    for path in semantic-model/shacl2flink/lib/sparql_ladder.py semantic-model/shacl2flink/lib/sparql_ladder_sql.py \
                semantic-model/shacl2flink/tests/test_sparql_ladder_semantics.py \
                semantic-model/shacl2flink/tests/sparql-ladder-vectors.json \
                semantic-model/shacl2flink/tests/sparql-ladder-plan.json semantic-model/shacl2flink/sparql_ladder_joins.py \
                semantic-model/shacl2flink/tests/bats/test-shacl-flink-ladder/test-shacl-flink-ladder.bats \
                semantic-model/shacl2flink/lib/sparql_coverage.py \
                FlinkSqlGateway/sparql-udf/src/org/industryfusion/sparql/Expression.java; do
        run select_for "${path}"
        [ "${output}" = '["flink","flink-ladder"]' ] || { echo "${path}: ${output}"; false; }
    done
}

@test "other shacl2flink and gateway changes do not run the ladder shard" {
    local path
    for path in semantic-model/shacl2flink/lib/sparql_to_sql.py semantic-model/shacl2flink/create_rdf_table.py \
                FlinkSqlGateway/submitjob/job.py; do
        run select_for "${path}"
        [ "${output}" = '["flink","flink-deploy"]' ] || { echo "${path}: ${output}"; false; }
    done
    run bash "${SCRIPT}" suites flink-ladder
    [ "${status}" -eq 0 ] && [ -z "${output}" ]
}

@test "the profile's own files run the throughput shard, and only it" {
    local path
    for path in helm/environment/highthroughput.yaml helm/environment/highthroughput-ci.yaml \
                semantic-model/shacl2flink/tests/bats/test-shacl-flink-throughput/load.bats \
                semantic-model/shacl2flink/tools/inject_attributes.py; do
        run select_for "${path}"
        [ "${output}" = '["flink-throughput"]' ] || { echo "${path}: ${output}"; false; }
    done
    run bash "${SCRIPT}" suites flink-throughput
    [ "${status}" -eq 0 ] && [ -z "${output}" ]
}

@test "a Flink chart change runs the throughput shard too, a shared file does not" {
    run select_for helm/charts/flink/templates/flink-deployment.yaml
    [ "${output}" = '["flink","flink-deploy","flink-throughput"]' ]
    run select_for helm/charts/kafka/values.yaml
    [ "${output}" = '["device","broker","outage","flink","flink-deploy"]' ]
    run select_for semantic-model/shacl2flink/lib/utils.py
    [ "${output}" = '["flink","flink-deploy"]' ]
}

@test "the helmfiles, the shared values and the shacl2flink Makefile run the throughput shard too" {
    local path
    for path in helm/helmfile.yaml helm/values.yaml.gotmpl; do
        run select_for "${path}"
        [ "${output}" = '["device","broker","outage","flink","flink-deploy","flink-throughput"]' ] || { echo "${path}: ${output}"; false; }
    done
    for path in helm/helmfile-shacl.yaml semantic-model/shacl2flink/Makefile; do
        run select_for "${path}"
        [ "${output}" = '["flink","flink-deploy","flink-throughput"]' ] || { echo "${path}: ${output}"; false; }
    done
}

@test "the throughput shard installs and deploys with the CI-sized profile and runs its target" {
    e2e="${BATS_TEST_DIRNAME}/../../.github/workflows/k8s-e2e.yaml"
    makefile="${BATS_TEST_DIRNAME}/../../semantic-model/shacl2flink/Makefile"
    grep -q "PLATFORM_PROFILE: \${{ matrix.shard == 'flink-throughput' && 'highthroughput-ci' || 'default' }}" "${e2e}"
    # the install takes the profile as -e, the shacl2flink step (make flink-deploy) as HELMFILE_ENVIRONMENT
    # shellcheck disable=SC2016  # the workflow text is matched literally, nothing expands
    grep -q 'install-platform.sh -l -e "$PLATFORM_PROFILE" -c all' "${e2e}"
    # shellcheck disable=SC2016  # literal match, as above
    grep -q 'HELMFILE_ENVIRONMENT: \${{ env.PLATFORM_PROFILE }}' "${e2e}"
    grep -q "matrix.shard != 'flink-throughput'" "${e2e}"
    grep -q "matrix.shard == 'flink-throughput'$" "${e2e}"
    for env in highthroughput highthroughput-ci; do
        for helmfile in helmfile.yaml helmfile-shacl.yaml; do
            grep -q "^  ${env}:$" "${BATS_TEST_DIRNAME}/../../helm/${helmfile}" || { echo "${env} missing in ${helmfile}"; false; }
        done
    done
    run awk '/^test-flink-throughput-e2e:/{t=1; next} /^[a-z0-9-]+:/{t=0} t && /test-shacl-flink-scorpio-e2e|throughput\/(profile|load)\.bats/' "${makefile}"
    [ "$(wc -l <<<"${output}")" -eq 3 ]
}

@test "a bridge change runs every shard the bridges are part of" {
    run select_for KafkaBridge/lib/mqttBridge.js
    [ "${output}" = '["device","broker","outage","flink","flink-deploy"]' ]
}

@test "the outage suites run in a shard of their own, and last in the nightly" {
    run select_for test/bats/test-outages/kafka-outage.bats
    [ "${output}" = '["outage"]' ]
    [ "$(bash "${SCRIPT}" suites outage)" = test-outages ]
    nightly="${BATS_TEST_DIRNAME}/../../.github/workflows/k8s-tests.yaml"
    grep -qF "grep -v '/test-outages/'" "${nightly}"
    # a job of its own, the last one (nightly-guards.bats)
    [ "$(python3 -c "import yaml,sys; j=yaml.safe_load(open(sys.argv[1]))['jobs']; print(list(j)[-1], j['outages']['steps'][-1]['name'])" "${nightly}")" = "outages Run the outage suites" ]
}

@test "a Debezium connector change runs broker and flink" {
    run select_for DebeziumPostgresConnector/Dockerfile
    [ "${output}" = '["broker","flink","flink-deploy"]' ]
    run select_for .github/actions/debezium-archive/action.yml
    [ "${output}" = '["broker","flink","flink-deploy"]' ]
}

@test "an EMQX chart change runs device and broker" {
    run select_for helm/charts/emqx/values.yaml
    [ "${output}" = '["device","broker"]' ]
}

@test "a Fuseki change runs broker and flink" {
    run select_for Fuseki/Dockerfile helm/charts/fuseki/values.yaml
    [ "${output}" = '["broker","flink","flink-deploy"]' ]
}

@test "a KMS deployer change runs every shard that deploys a validation through its Job (gh-1328)" {
    for path in semantic-model/kms-deployer/kms_deployer/main.py semantic-model/kms-deployer/Dockerfile \
                helm/charts/kms-deployer/templates/rbac.yaml; do
        run select_for "${path}"
        [ "${output}" = '["flink","flink-deploy","flink-throughput"]' ] || { echo "${path}: ${output}"; false; }
    done
    run select_for semantic-model/kms-deployer/tests/test_main.py
    [ "${output}" = '[]' ]
}

@test "a Flink component or chart change runs only the flink and flink-deploy shards" {
    for path in FlinkSqlGateway/Dockerfile \
                FlinkSqlServicesOperator/beamsqlstatementsetoperator.py helm/charts/sql-core/values.yaml; do
        run select_for "${path}"
        [ "${output}" = '["flink","flink-deploy"]' ] || { echo "${path}: ${output}"; false; }
    done
}

@test "a change to Core Services runs the outage shard as well, which stops Core Services" {
    run select_for FlinkOperatorWithCoreServices/pom.xml
    [ "${output}" = '["outage","flink","flink-deploy"]' ]
    run select_for test/bats/test-outages/core-services-outage.bats
    [ "${output}" = '["outage"]' ]
}

@test "a broker-only chart change runs only the broker shard" {
    run select_for helm/charts/velero/values.yaml helm/charts/redis/values.yaml
    [ "${output}" = '["broker"]' ]
}

@test "a pgrest chart change runs only the device shard" {
    run select_for helm/charts/pgrest/values.yaml
    [ "${output}" = '["device"]' ]
}

@test "a change to the datamodel tools runs the device shard, which runs them" {
    run select_for semantic-model/datamodel/tools/jsonschema2shacl.js
    [ "${output}" = '["device"]' ]
}

@test "a change to the files the Fuseki suite uploads runs broker and flink" {
    run select_for semantic-model/shacl2flink/docs/files/shacl.ttl
    [ "${output}" = '["broker","flink","flink-deploy"]' ]
}

@test "other datamodel paths select no shard" {
    run select_for semantic-model/datamodel/README.md
    [ "${output}" = '[]' ]
}

@test "a scorpio chart change runs broker and flink" {
    run select_for helm/charts/scorpio/values.yaml
    [ "${output}" = '["broker","flink","flink-deploy"]' ]
}

@test "a change to the watchdog's end-to-end test runs broker and flink" {
    run select_for test/bats/test-jobs/platform-watchdog.bats
    [ "${output}" = '["broker","flink"]' ]
    run select_for test/bats/test-jobs/other.bats
    [ "${output}" = '["broker"]' ]
}

@test "a change to a suite runs the shard of that suite" {
    run select_for test/bats/test-scorpio/test-scorpio-mergepatch.bats
    [ "${output}" = '["broker"]' ]
    run select_for test/bats/test-core-sql-services/test-alerta-bulk-filter.bats
    [ "${output}" = '["flink"]' ]
}

@test "shared platform files run every shard" {
    for path in .env docker-compose.yml images/Dockerfile helm/common.yaml .github/workflows/e2e-labels.yaml \
                helm/install_operators.sh helm/flink-operator-values.yaml helm/charts/keycloak/values.yaml \
                test/install-platform.sh test/bats/lib/utils.bash Keycloak/Dockerfile; do
        run select_for "${path}"
        [ "${output}" = '["device","broker","outage","flink","flink-deploy"]' ] || { echo "${path}: ${output}"; false; }
    done
}

@test "paths the cluster never runs select no shard" {
    run select_for semantic-model/SemForge-SDK/semforge/cli.py semantic-model/opcua/nodeset2owl.py \
        README.md openspec/specs/x/spec.md test/bats-unit/e2e-shards.bats semantic-model/dataservice/startDataservice.py
    [ "${output}" = '[]' ]
}

@test "scripts of the other tests below test/ are not platform scripts" {
    run select_for test/opcua-chain/run.sh test/debezium-snapshot-memory/test.sh
    [ "${output}" = '[]' ]
}

@test "shards are merged across paths and listed once, in a fixed order" {
    run select_for semantic-model/shacl2flink/create_rdf_table.py NgsildAgent/x.js FlinkSqlGateway/y NgsildAgent/z.js
    [ "${output}" = '["device","flink","flink-deploy"]' ]
}

@test "--all selects every shard regardless of the paths" {
    run bash -c "printf 'README.md\n' | bash '${SCRIPT}' select --all"
    [ "${output}" = '["device","broker","outage","flink","flink-deploy","flink-ladder","flink-throughput"]' ]
}

@test "no changed paths select nothing" {
    run bash -c "printf '' | bash '${SCRIPT}' select"
    [ "${output}" = '[]' ]
}

@test "an unknown shard is an error" {
    run bash "${SCRIPT}" suites nope
    [ "${status}" -ne 0 ]
}

@test "the texts of the Docker Hub pages select nothing, the images' own files every shard" {
    run bash -c "printf 'images/hub/template.md\nimages/hub/images.json\n' | bash '${SCRIPT}' select"
    [ "${output}" = '[]' ]
    run bash -c "printf 'images/Dockerfile\n' | bash '${SCRIPT}' select"
    [ "${output}" != '[]' ]
}
