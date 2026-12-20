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
# issuer <header>...: the issuer Keycloak names in its discovery document, asked
# from inside the cluster past the ingress, which sets these headers itself.
#
# Each probe is a pod of its own (kubectl run --rm -i), whose output can be lost
# or mixed with kubectl's messages about the pod. A probe whose answer holds no
# issuer at all is made again, up to ISSUER_ATTEMPTS times. An answer with an
# issuer, whatever host it names, is printed at once: the caller compares it,
# so a forged host is never retried away.

ISSUER_ATTEMPTS=${ISSUER_ATTEMPTS:-5}
ISSUER_PAUSE=${ISSUER_PAUSE:-2}

issuer() {
    local args=() h out found attempt
    for h in "$@"; do args+=(-H "${h}"); done
    for attempt in $(seq "${ISSUER_ATTEMPTS}"); do
        out=$(kubectl -n "${NAMESPACE}" run "issuer-${RANDOM}" --rm -i --restart=Never --quiet \
            --image=curlimages/curl:8.11.1 -- -s "${args[@]}" \
            "http://keycloak-service:8080/auth/realms/${REALM}/.well-known/openid-configuration" 2>&1) || true
        found=$(grep -oE '"issuer" *: *"[^"]*"' <<<"${out}" | head -n 1 | sed -E 's/^"issuer" *: *"//; s/"$//')
        if [[ "${found}" =~ ^https?:// ]]; then
            echo "${found}"
            return 0
        fi
        echo "issuer: no issuer in the answer of probe ${attempt}: $(tr '\n' ' ' <<<"${out}" | cut -c1-300)" >&2
        sleep "${ISSUER_PAUSE}"
    done
    return 1
}

# expect_issuer <expected> <header>...: the issuer is the expected one; on a
# mismatch the issuer Keycloak named is printed, so the log tells a forged host
# from a lost answer
expect_issuer() {
    local expected=$1 got
    shift
    got=$(issuer "$@") || got="(no answer)"
    if [ "${got}" != "${expected}" ]; then
        echo "issuer for $*: ${got}, expected ${expected}" >&2
        return 1
    fi
}
