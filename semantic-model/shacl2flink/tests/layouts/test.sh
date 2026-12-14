#!/bin/bash
#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# shacl2flink builds every package from the SDK's assembled form, whatever
# layout contracts/kms-package lets it use (openspec gh-1328-kms-deployer):
# the Makefile knows one layout, the SDK's, and no package rule of its own.
# Needs the SemForge SDK (make setup). Run from semantic-model/shacl2flink.

set -euo pipefail
SEMFORGE=${SEMFORGE:-semforge}
work=$(mktemp -d)
built=()   # the assembled forms this test made; their merges sit beside them
cleanup() {
    rm -rf "$work"
    for dir in ${built[@]+"${built[@]}"}; do
        rm -rf "$dir" "merged-kms/merged-$(basename "$dir")"
    done
}
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
files() { make -s kms-files KMS="$1" SEMFORGE="$SEMFORGE"; }
assembled() {  # the assembled form of a package, as the build reads it
    local dir
    dir=$(dirname "$(files "$1" | sed -n 's/^MODEL=//p')")
    built+=("$dir")
    echo "$dir"
}
ids() { jq -r '.[].id' "$1" | sort; }

copy() {  # copy <target>: kms/example without its local state
    cp -r ../kms/example "$1"
    rm -rf "$1/.semforge" "$1/.kms"
}

# 1. The root layout: one file per role, the shapes and knowledge byte for byte.
copy "$work/root"
out=$(files "$work/root")
model=$(sed -n 's/^MODEL=//p' <<< "$out")
shacl=$(sed -n 's/^SHACL=//p' <<< "$out")
[[ "$model" == */merged-kms/assembled-root-*/model-instance.jsonld ]] || fail "root: MODEL=$model"
root_dir=$(assembled "$work/root")
cmp -s "$shacl" "$work/root/shacl.ttl" || fail "root: SHACL=$shacl is not the package's shacl.ttl"
[ "$(ids "$model")" = "$(ids "$work/root/model-instance.jsonld")" ] || fail "root: other entities"

# 2. The model grouped under model/, with the examples: the layout of the
#    package that failed the deployer's build ("No rule to make target").
copy "$work/grouped"
mkdir "$work/grouped/model"
mv "$work/grouped/model-instance.jsonld" "$work/grouped/examples" "$work/grouped/model/"
model=$(files "$work/grouped" | sed -n 's/^MODEL=//p')
grouped_dir=$(assembled "$work/grouped")
[ "$(ids "$model")" = "$(ids "$work/grouped/model/model-instance.jsonld")" ] || fail "grouped: other entities"
make build KMS="$work/grouped" SEMFORGE="$SEMFORGE" > "$work/build.log" 2>&1 \
    || { tail -20 "$work/build.log"; fail "grouped: make build"; }

# 3. A package that does not verify: the SDK says why, before any rule runs.
copy "$work/nomodel"
rm "$work/nomodel/model-instance.jsonld"
if make build KMS="$work/nomodel" SEMFORGE="$SEMFORGE" > "$work/nomodel.log" 2>&1; then
    fail "nomodel: make build succeeded"
fi
grep -q 'model-instance' "$work/nomodel.log" || { cat "$work/nomodel.log"; fail "nomodel: the role is not named"; }
if grep -q 'No rule to make target' "$work/nomodel.log"; then
    fail "nomodel: make's own error instead of the SDK's"
fi

# 4. A goal that reads no package needs no SDK (make setup installs it).
make -s clean SEMFORGE=false || fail "make clean needs the SDK"
# Nor do the goals the Job runs without a package, or that act on what is
# deployed: they never call the SDK (their recipes run no nested make, so
# `make -n` only evaluates the Makefile).
printf '#!/bin/bash\ntouch "%s/sdk-called"\nexit 1\n' "$work" > "$work/semforge-marker"
chmod +x "$work/semforge-marker"
copy "$work/unread"   # never assembled, so no cache answers for the SDK
for goal in flink-undeploy shacl-resync kms-deployer-build-key; do
    make -n "$goal" KMS="$work/unread" SEMFORGE="$work/semforge-marker" > /dev/null 2>&1 || true
    [ ! -e "$work/sdk-called" ] || fail "make $goal assembles a package it does not read"
done

# 5. The deployer's real chain: KMS in the environment, as the Job sets it,
#    `make validation-deploy` (clean, a nested `make helm`, deploy_validation.sh)
#    as a dry run of the grouped package, while no validation is deployed.
#    The cluster and helmfile are stubs that know nothing deployed.
mkdir -p "$work/stub/bin" "$work/stub/helm"
cat > "$work/stub/bin/kubectl" <<'EOF'
#!/bin/bash
echo "kubectl $*" >> "${STUB_CALLS}"
case "$*" in
    *" get configmap "*|*" get beamsqlstatementset "*" --ignore-not-found -o name") ;;
    *) echo "unexpected: kubectl $*" >&2; exit 1 ;;
esac
EOF
cat > "$work/stub/helm/helmfile" <<'EOF'
#!/bin/bash
echo "helmfile $*" >> "${STUB_CALLS}"
case "$*" in *" template") echo "rendered" ;; *) exit 1 ;; esac
EOF
chmod +x "$work/stub/bin/kubectl" "$work/stub/helm/helmfile"
: > "$work/calls"
# Not assembled yet, so the chain shows how often it assembles.
rm -rf "$grouped_dir"
if ! env PATH="$work/stub/bin:$PATH" STUB_CALLS="$work/calls" HELM_TOP="$work/stub/helm" \
        KMS="$work/grouped" SEMFORGE="$SEMFORGE" DRY_RUN=true NAMESPACE=iff \
        KMS_DEPLOYER_VALIDATION_RESULT="$work/result.json" \
        make validation-deploy HELM_DIR="$work/chart" > "$work/chain.log" 2>&1; then
    tail -20 "$work/chain.log"; fail "chain: make validation-deploy as a dry run"
fi
[ "$(jq -r .decision "$work/result.json")" = replace ] || fail "chain: decision $(cat "$work/result.json")"
grep -q 'dry run: replace' "$work/chain.log" || fail "chain: no dry-run decision"
if grep -v -e ' get configmap ' -e ' get beamsqlstatementset ' "$work/calls" | grep -q kubectl; then
    fail "chain: a dry run wrote to the cluster: $(cat "$work/calls")"
fi
# Once: `clean` keeps the assembled form, so the nested `make helm` reuses it.
n=$(grep -c '^assembled ' "$work/chain.log")
[ "$n" -eq 1 ] || fail "chain: assembled $n times"

# 6. `clean` keeps the assembled form and its stamp: an unchanged package is
#    not assembled again; a changed, an added and a deleted file are.
assembles() {  # the times the SDK assembled the package for one make
    make -s kms-files KMS="$1" SEMFORGE="$SEMFORGE" 2>&1 >/dev/null | grep -c '^assembled ' || true
}
make -s clean
ls "$root_dir/.assembled" > /dev/null || fail "clean: the stamp is gone"
[ "$(assembles "$work/root")" -eq 0 ] || fail "clean: an unchanged package was assembled again"
echo "more" >> "$work/root/README.md"
[ "$(assembles "$work/root")" -eq 1 ] || fail "a changed file was not assembled again"
echo "notes" > "$work/root/NOTES.md"
[ "$(assembles "$work/root")" -eq 1 ] || fail "an added file was not assembled again"
rm "$work/root/NOTES.md"
[ "$(assembles "$work/root")" -eq 1 ] || fail "a deleted file was not assembled again"
[ "$(assembles "$work/root")" -eq 0 ] || fail "assembled again without a change"

# 7. A prepared build (design 15): validation-prepare puts what a deploy reads
#    into one directory; a deploy from it (PREPARED in the environment, as the
#    deployer passes it, and no KMS) assembles and builds nothing and decides
#    on the same fingerprint as the deploy that built.
fp_built=$(jq -r .fingerprint "$work/result.json")
if ! env PATH="$work/stub/bin:$PATH" STUB_CALLS="$work/calls" HELM_TOP="$work/stub/helm" \
        make validation-prepare KMS="$work/grouped" SEMFORGE="$SEMFORGE" \
        PREPARED_OUT="$work/prepared" HELM_DIR="$work/chart-prepare" > "$work/prepare.log" 2>&1; then
    tail -20 "$work/prepare.log"; fail "prepare: make validation-prepare"
fi
# the fingerprint a deploy of it compares with the kept one: a GUI tells
# unchanged from replace without a Job
[ "$(cat "$work/prepared/fingerprint")" = "$fp_built" ] || fail "prepare: the fingerprint $(cat "$work/prepared/fingerprint") is not the deploy's $fp_built"
for f in output/rdf.postgres output/ngsild.postgres output/shacl-constraints.postgres \
        chart/Chart.yaml merged/shacl.ttl merged/knowledge.ttl; do
    [ -s "$work/prepared/$f" ] || fail "prepare: $f is missing"
done
[ -z "$(find "$work/prepared" -name '*.sqlite' -o -name '*.db')" ] || fail "prepare: the SQLite files are packed"
rm -rf output
: > "$work/calls"
if ! env PATH="$work/stub/bin:$PATH" STUB_CALLS="$work/calls" HELM_TOP="$work/stub/helm" \
        PREPARED="$work/prepared" SEMFORGE="$SEMFORGE" DRY_RUN=true NAMESPACE=iff \
        KMS_DEPLOYER_VALIDATION_RESULT="$work/result-prepared.json" \
        make validation-deploy HELM_DIR="$work/chart-deploy" > "$work/prepared.log" 2>&1; then
    tail -20 "$work/prepared.log"; fail "prepared: make validation-deploy"
fi
! grep -q -e '^assembled ' -e '^Build tables' "$work/prepared.log" || fail "prepared: assembled or built again"
[ "$(jq -r .fingerprint "$work/result-prepared.json")" = "$fp_built" ] || fail "prepared: another fingerprint"
cmp -s "$work/prepared/chart/Chart.yaml" "$work/chart-deploy/Chart.yaml" || fail "prepared: the chart is not the prepared one"

# 8. One assembled form and one merge per package path (#947): /a/b_c and
#    /a_b/c are two packages, a path with a space is one, and a knowledge
#    file removed from a package is gone from its merge.
mkdir -p "$work/p/q_r" "$work/p_q" "$work/with space"
copy "$work/p/q_r/pkg"
copy "$work/p_q/r_pkg"
one=$(assembled "$work/p/q_r/pkg")
other=$(assembled "$work/p_q/r_pkg")
[ "$one" != "$other" ] || fail "paths: two packages share $one"
copy "$work/with space/pkg"
spaced=$(assembled "$work/with space/pkg")
[[ "$spaced" == */merged-kms/assembled-pkg-* && "$spaced" != *" "* ]] || fail "space: $spaced"

copy "$work/split"
rm "$work/split/knowledge.ttl"
mkdir "$work/split/knowledge"
cp ../kms/example/knowledge.ttl "$work/split/knowledge/a.ttl"
for part in b c; do
    printf '<urn:layouts:%s> <urn:layouts:part> "%s" .\n' "$part" "$part" > "$work/split/knowledge/$part.ttl"
done
merged=$(files "$work/split" | sed -n 's/^KNOWLEDGE=//p')
assembled "$work/split" > /dev/null
[[ "$merged" == merged-kms/merged-assembled-split-*/knowledge.ttl ]] || fail "split: KNOWLEDGE=$merged"
make -s "$merged" KMS="$work/split" SEMFORGE="$SEMFORGE" > /dev/null || fail "split: the merge"
grep -q 'urn:layouts:c' "$merged" || fail "split: c is not merged"
rm "$work/split/knowledge/c.ttl"
make -s "$merged" KMS="$work/split" SEMFORGE="$SEMFORGE" > /dev/null || fail "split: the merge without c"
! grep -q 'urn:layouts:c' "$merged" || fail "split: the removed c is still merged"
grep -q 'urn:layouts:b' "$merged" || fail "split: b is gone"
before=$(stat -c %Y.%y "$merged")
sleep 1
make -s "$merged" KMS="$work/split" SEMFORGE="$SEMFORGE" > /dev/null || fail "split: the merge, unchanged"
[ "$(stat -c %Y.%y "$merged")" = "$before" ] || fail "split: merged again without a change"

# 9. The other targets that take KMS, with a package path with a space
#    (#1355). flink-deploy runs the KMS deployer against a stub kubectl that
#    gives a template and refuses the Job, and a packer that records what it
#    was given: the package arrives as one argument. Nothing reaches a cluster.
mkdir -p "$work/bin" "$work/spaced deploy"
copy "$work/spaced deploy/pkg"
cat > "$work/bin/kubectl" <<'STUB'
#!/bin/bash
case " $* " in *" get configmap kms-deployer-job "*) echo '{}' ;; *) exit 1 ;; esac
STUB
cat > "$work/bin/pack" <<STUB
#!/bin/bash
printf '%s\n' "\$1" > "$work/packed"; touch "\$2"
STUB
chmod +x "$work/bin/kubectl" "$work/bin/pack"
PATH="$work/bin:$PATH" KMS_PACK="$work/bin/pack" \
    make flink-deploy KMS="$work/spaced deploy/pkg" SEMFORGE="$SEMFORGE" > "$work/deploy.log" 2>&1 || true
[ "$(cat "$work/packed" 2>/dev/null)" = "$work/spaced deploy/pkg" ] \
    || { tail -20 "$work/deploy.log"; fail "space: flink-deploy packed '$(cat "$work/packed" 2>/dev/null)'"; }
# prepare-kms copies a package's files into KMS
mkdir -p "$work/values" "$work/spaced deploy/target"
echo 'values' > "$work/values/kms.values"
make -s prepare-kms KMS="$work/spaced deploy/target" KMS_DIR="$work/values" > "$work/prepare-kms.log" 2>&1 \
    || { tail -20 "$work/prepare-kms.log"; fail "space: make prepare-kms"; }
[ -f "$work/spaced deploy/target/kms.values" ] || fail "space: prepare-kms copied nothing"
# ontology2kms writes the merged ontology into KMS, here from a local one
mkdir -p "$work/ontology" "$work/spaced deploy/onto"
printf '<urn:layouts:o> <urn:layouts:p> "o" .\n' > "$work/ontology/base_entities.ttl"
printf '<urn:layouts:s> <urn:layouts:p> "s" .\n' > "$work/ontology/base_shacl.ttl"
make -s ontology2kms KMS="$work/spaced deploy/onto" ONTDIR="$work/ontology" ONTDEBUG=1 > "$work/ontology.log" 2>&1 \
    || { tail -20 "$work/ontology.log"; fail "space: make ontology2kms"; }
grep -q '"o"' "$work/spaced deploy/onto/knowledge.ttl" || fail "space: ontology2kms knowledge.ttl"
grep -q '"s"' "$work/spaced deploy/onto/shacl.ttl" || fail "space: ontology2kms shacl.ttl"

echo "layouts: ok"
