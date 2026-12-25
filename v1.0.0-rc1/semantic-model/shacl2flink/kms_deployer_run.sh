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
# Runs the KMS deployer Job (openspec gh-1328-kms-deployer), the one deploy
# path: `make flink-deploy` and `make flink-undeploy` call it, as a GUI starts
# the same Job. It packs what it deploys, creates the Job from the template the
# kms-deployer chart keeps in the ConfigMap kms-deployer-job, copies the archive
# into the waiting pod, follows the log and exits with the Job's exit code
# (contracts/kms-deployer: 0 succeeded, 1 failed, 2 invalid, 3 rejected,
# 4 busy, 5 precondition).
#
# Usage: kms_deployer_run.sh validation <deploy|undeploy> [package dir]
#        kms_deployer_run.sh model import <package dir>
#        kms_deployer_run.sh package build-key   (records the image's build key)
#
# Environment:
#   NAMESPACE                  iff
#   SHACL_FILE KNOWLEDGE_FILE MODEL_FILE   loose files instead of a package
#                              (the e2e targets), packed as `adhoc 0.0.0`
#   DRY_RUN                    true: the Job only says what it would do
#   REQUESTED_BY               who asks (default make@<host>), logged by the Job
#   the build settings of make flink-deploy (PASSED below) and every
#   VALIDATION_* and RESYNC_* variable are handed on
#   KMS_PACK                   the packer (python3 -m kms_deployer.pack)
#   KMS_DEPLOYER_POD_TIMEOUT   600  the pod running (an image pull included)
#   KMS_DEPLOYER_POLL          2
#   KMS_DEPLOYER_END_MARGIN    120  seconds past the Job's activeDeadlineSeconds
#                              that make waits for it to end

set -euo pipefail

TARGET=${1:-}
ACTION=${2:-}
PACKAGE=${3:-}
NAMESPACE=${NAMESPACE:-iff}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
KMS_PACK=${KMS_PACK:-env PYTHONPATH=${HERE}/../kms-deployer${PYTHONPATH:+:${PYTHONPATH}} python3 -m kms_deployer.pack}
POD_TIMEOUT=${KMS_DEPLOYER_POD_TIMEOUT:-600}
POLL=${KMS_DEPLOYER_POLL:-2}
CONTAINER=kms-deployer
PASSED="SPARQL_ENGINE SHARED_JOINS AGGREGATE_HORIZON AGGREGATE_VERSIONS NOROCKSDB CHECKPOINT HELMFILE_ENVIRONMENT"

case "$TARGET" in
    validation) case "$ACTION" in deploy|undeploy) ;; *) echo "the action of the validation must be deploy or undeploy, not '${ACTION}'" >&2; exit 2 ;; esac ;;
    model) [ "$ACTION" = import ] || { echo "the action of the model must be import, not '${ACTION}'" >&2; exit 2; } ;;
    package)
        # Only the build key: after an image update without the chart, no hook
        # Job recorded the new image's key (helm/charts/kms-deployer/README.md).
        [ "$ACTION" = build-key ] || { echo "the action of the package here must be build-key, not '${ACTION}'" >&2; exit 2; }
        [ -z "$PACKAGE" ] || { echo "build-key takes no package" >&2; exit 2; }
        [ "${DRY_RUN:-false}" = false ] || { echo "build-key has no dry run" >&2; exit 2; } ;;
    *) echo "the target must be validation, model or package, not '${TARGET}'" >&2; exit 2 ;;
esac
WITH_PACKAGE=false
case "$ACTION" in deploy|import) WITH_PACKAGE=true ;; esac

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

kube() {
    kubectl -n "$NAMESPACE" "$@"
}

template=$(kube get configmap kms-deployer-job -o jsonpath='{.data.job\.json}' 2>/dev/null) || template=""
if [ -z "$template" ]; then
    echo "the KMS deployer's Job template (ConfigMap kms-deployer-job) is not in the namespace ${NAMESPACE}: install the kms-deployer chart (helm/charts/kms-deployer). Nothing has been changed." >&2
    exit 2
fi

if [ "$WITH_PACKAGE" = true ]; then
    archive="${WORK}/package.kms.zip"
    if [ -n "${SHACL_FILE:-}" ]; then
        # shellcheck disable=SC2086  # KMS_PACK is a command with arguments
        $KMS_PACK --shacl "$SHACL_FILE" --knowledge "${KNOWLEDGE_FILE:?}" --model "${MODEL_FILE:?}" "$archive" \
            || { echo "the files can't be packed; nothing has been changed" >&2; exit 3; }
    else
        [ -n "$PACKAGE" ] || { echo "${ACTION} needs a package directory" >&2; exit 2; }
        # shellcheck disable=SC2086
        $KMS_PACK "$PACKAGE" "$archive" \
            || { echo "${PACKAGE} can't be packed; nothing has been changed" >&2; exit 3; }
    fi
fi

name="kms-deployer-${TARGET}-${ACTION}-$(date +%Y%m%d%H%M%S)-$$"
env_json=$(jq -n --arg t "$TARGET" --arg a "$ACTION" --arg dry "${DRY_RUN:-false}" \
    --arg who "${REQUESTED_BY:-make@$(hostname)}" \
    '[{name: "TARGET", value: $t}, {name: "ACTION", value: $a}, {name: "DRY_RUN", value: $dry},
      {name: "REQUESTED_BY", value: $who}]')
[ "$WITH_PACKAGE" != true ] || env_json=$(jq '. + [{name: "PACKAGE_SOURCE", value: "copy"}]' <<<"$env_json")
# The deploy's and the resync's timeouts and switches (VALIDATION_*, RESYNC_*),
# as make flink-deploy honoured them before it ran the Job; the Job passes the
# same prefixes on. Kafka's address stays the Job's own.
for var in $PASSED $(compgen -e | grep -E '^(VALIDATION|RESYNC)_' || true); do
    if [ -n "${!var:-}" ]; then
        env_json=$(jq --arg n "$var" --arg v "${!var}" '. + [{name: $n, value: $v}]' <<<"$env_json")
    fi
done
# A setting of the caller replaces the template's default of the same name.
jq --arg name "$name" --argjson env "$env_json" '
    .metadata.name = $name
    | .spec.template.spec.containers[0].env =
        ([(.spec.template.spec.containers[0].env // [])[] | select(.name as $n | $env | map(.name) | index($n) | not)] + $env)' \
    <<<"$template" | kube create -f - >/dev/null
echo "the Job ${name} deploys: target ${TARGET}, action ${ACTION}${DRY_RUN:+, dry run ${DRY_RUN}}"

pod="" phase=""
deadline=$(( $(date +%s) + POD_TIMEOUT ))
while true; do
    read -r pod phase <<<"$(kube get pods -l "job-name=${name}" -o jsonpath='{.items[0].metadata.name} {.items[0].status.phase}' 2>/dev/null || true)"
    case "$phase" in Running|Succeeded|Failed) break ;; esac
    if [ "$(date +%s)" -ge "$deadline" ]; then
        echo "the pod of the Job ${name} did not run within ${POD_TIMEOUT}s; see kubectl -n ${NAMESPACE} describe job ${name}" >&2
        exit 1
    fi
    sleep "$POLL"
done

if [ "$WITH_PACKAGE" = true ] && [ "$phase" = Running ]; then
    # A Job that ends before (busy, invalid) has said why in its log and exit
    # code, which follow; kubectl's error would hide them.
    if ! { kube exec "$pod" -c "$CONTAINER" -- mkdir -p /package/incoming \
        && kube cp "$archive" "${NAMESPACE}/${pod}:/package/incoming/package.kms.zip" -c "$CONTAINER" \
        && kube exec "$pod" -c "$CONTAINER" -- touch /package/incoming/.complete; }; then
        # (the marker last: the Job takes the archive only once it is complete)
        echo "the Job ended before the package was copied in; its log and exit code follow"
    fi
fi

# The log stream can end while the Job still runs (a rotated container log, a
# dropped connection): follow it again from where it ended, until the
# container has ended or the Job's own deadline has passed.
job_deadline=$(jq -r '.spec.activeDeadlineSeconds // 7200' <<<"$template")
deadline=$(( $(date +%s) + job_deadline + ${KMS_DEPLOYER_END_MARGIN:-120} ))
since="" code=""
while true; do
    if [ -z "$since" ]; then
        kube logs -f "$pod" -c "$CONTAINER" || true
    else
        kube logs -f "$pod" -c "$CONTAINER" --since-time="$since" || true
    fi
    since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    code=$(kube get pod "$pod" -o jsonpath='{.status.containerStatuses[0].state.terminated.exitCode}' 2>/dev/null || true)
    [ -z "$code" ] || break
    [ "$(date +%s)" -lt "$deadline" ] || { echo "the Job ${name} did not end" >&2; exit 1; }
    sleep "$POLL"
done
exit "$code"
