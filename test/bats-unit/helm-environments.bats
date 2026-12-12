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
# Every environment file in helm/environment/ renders (#1398): each one is used
# by an environment of helm/helmfile.yaml, the validation's helmfile declares
# the same environments, and every environment renders every release. A value
# that a template now requires shows here on the PR, not at install time. The
# render tests need helmfile 0.149 (RENDER_HELMFILE, helm/helmfile or on the
# PATH), helm and yq.

HELM_DIR="${BATS_TEST_DIRNAME}/../../helm"

helmfile_bin() {
    local candidate
    for candidate in "${RENDER_HELMFILE:-}" "${HELM_DIR}/helmfile" "$(command -v helmfile || true)"; do
        if [ -n "${candidate}" ] && [ -x "${candidate}" ] \
            && "${candidate}" --version 2>/dev/null | grep -q 'version v\?0\.'; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

# Skips the test without helmfile 0.x or helm; called in the test itself, as
# skip ends only the shell it runs in.
require_render() {
    HELMFILE_BIN=$(helmfile_bin) || skip "no helmfile 0.x (set RENDER_HELMFILE)"
    command -v helm >/dev/null || skip "no helm"
}

# environments <helmfile>: its environments section as YAML (the rest is a template)
environments() {
    sed -n '/^environments:/,/^releases:/p' "${HELM_DIR}/$1" | sed '$d'
}

# names <helmfile>: the names of its environments, one per line
names() {
    environments "$1" | yq '.environments | keys | .[]'
}

@test "every file in helm/environment/ is used by an environment of helmfile.yaml" {
    used=$(environments helmfile.yaml | yq '.environments[].values[]' | sort -u)
    unused=""
    for file in "${HELM_DIR}"/environment/*.yaml; do
        grep -qx "environment/$(basename "${file}")" <<<"${used}" || unused="${unused} $(basename "${file}")"
    done
    echo "not used by any environment:${unused}"
    [ -z "${unused}" ]
}

@test "the validation's helmfile declares the platform's environments, with the same values files" {
    [ "$(environments helmfile.yaml | yq -o json '.environments')" = \
      "$(environments helmfile-shacl.yaml | yq -o json '.environments')" ]
}

@test "every environment renders every release of the platform (velero aside: its chart is fetched for an airgap install)" {
    require_render
    failed=""
    while read -r environment; do
        if ! output=$(cd "${HELM_DIR}" && HELMFILE_ENVIRONMENT="${environment}" \
                "${HELMFILE_BIN}" -l 'app!=velero' template 2>&1 >/dev/null); then
            echo "== ${environment}:"
            grep -o -E 'map has no entry for key "[^"]*"|executing "[^"]*" at <[^>]*>|Error: .*' <<<"${output}" | sort -u | head -5
            failed="${failed} ${environment}"
        fi
    done < <(names helmfile.yaml)
    echo "environments that do not render:${failed}"
    [ -z "${failed}" ]
}

@test "every environment renders the values of the validation's releases" {
    require_render
    out="${BATS_TEST_TMPDIR}/values"
    failed=""
    while read -r environment; do
        if ! output=$(cd "${HELM_DIR}" && HELMFILE_ENVIRONMENT="${environment}" "${HELMFILE_BIN}" \
                -f helmfile-shacl.yaml write-values \
                --output-file-template "${out}/${environment}/{{ .Release.Name }}.yaml" 2>&1 >/dev/null); then
            echo "== ${environment}:"
            grep -o -E 'map has no entry for key "[^"]*"|executing "[^"]*" at <[^>]*>|Error: .*' <<<"${output}" | sort -u | head -5
            failed="${failed} ${environment}"
        fi
    done < <(names helmfile-shacl.yaml)
    echo "environments that do not render:${failed}"
    [ -z "${failed}" ]
}
