#!/bin/bash
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Deploys the built validation (`make flink-deploy`, after `make helm`), fresh
# or over a running one (#1165, specification shacl2flink/validation-deployment).
#
# The fingerprint of what would be deployed -- the shacl release as helmfile
# renders it, with the deploy's values, and the three .postgres files -- is
# compared with the one kept in the ConfigMap shacl-validation-fingerprint,
# together with the job it was written for:
#
#   unchanged   the same fingerprint, kept for the job that runs with all its
#               tasks: no table is written and the job is kept. The chart is
#               applied (no diff), the Fuseki graphs deployed, and Kafka
#               Connect restarted once the job reads (restart_connect.sh).
#   replace     anything else: the fingerprint is deleted, and the resync
#               replaces the validation by the new package (REPLACE=package,
#               whose install is `make deploy-install-tables`, the tables,
#               written while Core Services restarts, then
#               `make deploy-install-chart`, `helmfile sync`). Then the Fuseki graphs, then the fingerprint
#               with the new job.
#
# The fingerprint is not an annotation of the statementset: the operator
# takes every change of it as an update and resubmits the job.
#
# Environment:
#   NAMESPACE                    iff
#   FINGERPRINT_CONFIGMAP        shacl-validation-fingerprint
#   OUTPUTDIR                    output (the build's output)
#   HELM_TOP                     ../../helm (where helmfile and helmfile-shacl.yaml are)
#   HELMFILE                     ./helmfile, relative to HELM_TOP
#   MAKE                         make
#   VALIDATION_CONNECT_TIMEOUT   30   a port-forward answering
#   VALIDATION_POLL              5
#   VALIDATION_KUBECTL_TIMEOUT   120  one kubectl call
#   KNOWN_ONLY                   false; true (with DRY_RUN=true): the dry-run
#                                cache. Answers `unchanged` without a build when
#                                the deployed package (KMS_DEPLOYER_PACKAGE_DIGEST)
#                                was built from the same inputs
#                                (KMS_DEPLOYER_BUILD_KEY) and its job runs with
#                                all its tasks; else exits 3, "not known".
#   FINGERPRINT_ONLY             false; true: prints the fingerprint of the
#                                build and exits, without the cluster (the
#                                prepared build records it: a GUI tells
#                                unchanged from replace without a Job)

set -euo pipefail
umask 077

# shellcheck disable=SC2034  # read in validation_job.sh
NAMESPACE=${NAMESPACE:-iff}
STATEMENTSET=${STATEMENTSET:-shacl-validation}
FINGERPRINT_CONFIGMAP=${FINGERPRINT_CONFIGMAP:-shacl-validation-fingerprint}
OUTPUTDIR=${OUTPUTDIR:-output}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HELM_TOP=${HELM_TOP:-${HERE}/../../helm}
HELMFILE=${HELMFILE:-./helmfile}
MAKE=${MAKE:-make}
# shellcheck disable=SC2034
CONNECT_TIMEOUT=${VALIDATION_CONNECT_TIMEOUT:-30}
# shellcheck disable=SC2034
POLL=${VALIDATION_POLL:-5}
# shellcheck disable=SC2034
KUBECTL_TIMEOUT=${VALIDATION_KUBECTL_TIMEOUT:-120}
POSTGRES_FILES="rdf.postgres ngsild.postgres shacl-constraints.postgres"
# Set by the KMS deployer (openspec gh-1328-kms-deployer): the package, kept
# beside the fingerprint; a dry run that only says what it would do; where its
# decision goes.
PACKAGE_NAME=${KMS_DEPLOYER_PACKAGE_NAME:-}
PACKAGE_VERSION=${KMS_DEPLOYER_PACKAGE_VERSION:-}
PACKAGE_DIGEST=${KMS_DEPLOYER_PACKAGE_DIGEST:-}
DRY_RUN=${DRY_RUN:-false}
RESULT_FILE=${KMS_DEPLOYER_VALIDATION_RESULT:-}
# What the build depended on besides the package, kept beside the fingerprint
# for the dry-run cache (gh-1328-kms-deployer).
BUILD_KEY=${KMS_DEPLOYER_BUILD_KEY:-}
KNOWN_ONLY=${KNOWN_ONLY:-false}
FINGERPRINT_ONLY=${FINGERPRINT_ONLY:-false}

WORK=$(mktemp -d)
# shellcheck disable=SC1091
. "${HERE}/validation_job.sh"
trap cleanup_work EXIT

fail() {
    echo "deploy failed: $*" >&2
    exit 1
}

# fingerprint: the SHA-256 of the rendered release and the tables, in a
# fixed order
fingerprint() {
    local f
    (cd "$HELM_TOP" && "$HELMFILE" -f helmfile-shacl.yaml template) > "${WORK}/render" 2> "${WORK}/render.err" \
        || fail "the shacl release can't be rendered: $(tail -3 "${WORK}/render.err" | tr '\n' ' ')"
    for f in $POSTGRES_FILES; do
        [ -f "${OUTPUTDIR}/${f}" ] || fail "${OUTPUTDIR}/${f} is missing: run make helm first"
        { echo "== ${f}"; cat "${OUTPUTDIR}/${f}"; } >> "${WORK}/render"
    done
    sha256sum "${WORK}/render" | cut -d' ' -f1
}

# keep_fingerprint <job>: the fingerprint for that job, with the package it
# came from (gh-1328: what is deployed can be read without a Job)
keep_fingerprint() {
    local literals=(--from-literal=fingerprint="$NEW" --from-literal=job="$1")
    [ -z "$PACKAGE_NAME" ] || literals+=(--from-literal=package.name="$PACKAGE_NAME")
    [ -z "$PACKAGE_VERSION" ] || literals+=(--from-literal=package.version="$PACKAGE_VERSION")
    [ -z "$PACKAGE_DIGEST" ] || literals+=(--from-literal=package.digest="$PACKAGE_DIGEST")
    [ -z "$BUILD_KEY" ] || literals+=(--from-literal=build="$BUILD_KEY")
    kube create configmap "$FINGERPRINT_CONFIGMAP" "${literals[@]}" \
        --dry-run=client -o yaml | kube apply -f - >/dev/null \
        || fail "the fingerprint can't be written to the ConfigMap ${FINGERPRINT_CONFIGMAP}"
}

# report <decision> <job> [cached]: for the KMS deployer's result; cached:
# answered by the dry-run cache, without a build
report() {
    [ -n "$RESULT_FILE" ] || return 0
    jq -n --arg d "$1" --arg j "$2" --arg f "$NEW" --argjson c "${3:-false}" \
        '{decision: $d, job: $j, fingerprint: $f, cached: $c}' > "$RESULT_FILE"
}

# The fingerprint alone: what a deploy of this build compares with the kept one.
if [ "$FINGERPRINT_ONLY" = true ]; then
    fingerprint
    exit 0
fi

# The dry-run cache: nothing is rendered, built or changed.
if [ "$KNOWN_ONLY" = true ]; then
    [ "$DRY_RUN" = true ] || { echo "KNOWN_ONLY=true is for a dry run only" >&2; exit 2; }
    not_known() {
        echo "not known: $*"
        exit 3
    }
    { [ -n "$PACKAGE_DIGEST" ] && [ -n "$BUILD_KEY" ]; } || not_known "no package digest or build key"
    kept=$(kube get configmap "$FINGERPRINT_CONFIGMAP" --ignore-not-found -o json) \
        || not_known "the ConfigMap ${FINGERPRINT_CONFIGMAP} can't be read"
    [ -n "$kept" ] || not_known "no validation is recorded as deployed"
    [ "$(jq -r '.data["package.digest"] // empty' <<<"$kept")" = "$PACKAGE_DIGEST" ] \
        || not_known "the package differs from the deployed one"
    [ "$(jq -r '.data.build // empty' <<<"$kept")" = "$BUILD_KEY" ] \
        || not_known "built from other inputs than the deployed package"
    KEPT_JOB=$(jq -r '.data.job // empty' <<<"$kept")
    NEW=$(jq -r '.data.fingerprint // empty' <<<"$kept")
    why=$(validation_running "") || not_known "$why"
    running=$(cat "${WORK}/ss_job")
    { [ -n "$KEPT_JOB" ] && [ "$KEPT_JOB" = "$running" ]; } \
        || not_known "the fingerprint was kept for the job ${KEPT_JOB:-none}, ${running} runs"
    echo "dry run: unchanged, from the cache: the deployed package, built from the same inputs; the job ${running} would keep running; nothing is built or changed"
    report unchanged "$running" true
    exit 0
fi

NEW=$(fingerprint)
# who reads the deploy's output (make flink-deploy, the KMS deployer's Job log) sees which shapes run on classic
sparql_fallback
kept=$(kube get configmap "$FINGERPRINT_CONFIGMAP" --ignore-not-found -o json) \
    || fail "the ConfigMap ${FINGERPRINT_CONFIGMAP} can't be read"
[ -n "$kept" ] || kept='{}'
KEPT=$(jq -r '.data.fingerprint // empty' <<<"$kept")
KEPT_JOB=$(jq -r '.data.job // empty' <<<"$kept")

running=""
if [ -n "$(kube get beamsqlstatementset "$STATEMENTSET" --ignore-not-found -o name)" ] \
        && validation_running "" > "${WORK}/running"; then
    running=$(cat "${WORK}/ss_job")
fi

echo "fingerprint of the validation to deploy: ${NEW}"
echo "kept: ${KEPT:-none}${KEPT_JOB:+ for the job ${KEPT_JOB}}; running: ${running:-no job with all its tasks}"

if [ -n "$KEPT" ] && [ "$KEPT" = "$NEW" ] && [ -n "$running" ] && [ "$KEPT_JOB" = "$running" ]; then
    if [ "$DRY_RUN" = true ]; then
        echo "dry run: unchanged, the job ${running} would keep running; nothing is changed"
        report unchanged "$running"
        exit 0
    fi
    echo "unchanged: the job ${running} keeps running, no table is written"
    (cd "$HELM_TOP" && "$HELMFILE" -f helmfile-shacl.yaml apply) || fail "the shacl release can't be applied"
    "$MAKE" fuseki-deploy-kms || fail "the Fuseki graphs can't be deployed"
    "$MAKE" restart-connect || fail "Kafka Connect not restarted"
    # the same validation, perhaps under another package name or version
    keep_fingerprint "$running"
    report unchanged "$running"
    exit 0
fi

if [ -z "$KEPT" ]; then
    echo "replace: no fingerprint is kept"
elif [ "$KEPT" != "$NEW" ]; then
    echo "replace: the validation to deploy differs from the deployed one"
elif [ -z "$running" ]; then
    echo "replace: no validation job runs with all its tasks"
else
    echo "replace: the kept fingerprint belongs to the job ${KEPT_JOB}, not to the running ${running}"
fi
if [ "$DRY_RUN" = true ]; then
    echo "dry run: replace, the validation would be replaced through the resync; nothing is changed"
    report replace "$running"
    exit 0
fi
# None is left that a failed or interrupted replacement could be taken for.
kube delete configmap "$FINGERPRINT_CONFIGMAP" --ignore-not-found >/dev/null \
    || fail "the ConfigMap ${FINGERPRINT_CONFIGMAP} can't be deleted"
NAMESPACE=$NAMESPACE REPLACE=package RESYNC_INSTALL_TABLES="${MAKE} deploy-install-tables" RESYNC_INSTALL="${MAKE} deploy-install-chart" "${HERE}/shacl_resync.sh" \
    || fail "the resync with the new package failed; after removing its cause, run make flink-deploy again"
"$MAKE" fuseki-deploy-kms || fail "the Fuseki graphs can't be deployed"
job=$(kube get beamsqlstatementset "$STATEMENTSET" -o jsonpath='{.status.job_id}') \
    || fail "the statementset ${STATEMENTSET} can't be read"
[ -n "$job" ] || fail "the statementset ${STATEMENTSET} reports no job"
keep_fingerprint "$job"
report replace "$job"
echo "the validation is replaced: the job ${job} runs the new package; its fingerprint is kept"
