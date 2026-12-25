#!/bin/bash
# Copyright (c) 2024 Intel Corporation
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

set -e

. env.sh

# install_operators.sh [keycloak|flink|velero]: every operator, for a new platform, or one part
# alone, for an upgrade (README.md, Upgrading the Platform): Keycloak's operator, the Flink operator,
# whose image also holds Core Services (#1533), or Velero's chart and CRDs, which helmfile.yaml takes
# from the checkout (#1438)
ONLY=${1:-}
if [ -n "$ONLY" ] && [ "$ONLY" != "keycloak" ] && [ "$ONLY" != "flink" ] && [ "$ONLY" != "velero" ]; then
  echo "Usage: $0 [keycloak|flink|velero]" >&2
  exit 2
fi

# Velero's chart, at VELERO_HELM_VERSION, where helm/charts/velero takes it from
# (airgap-deployment/helm-charts), and its CRDs
velero_chart() {
  ( cd ${OFFLINE_DIR} && rm -rf helm-charts && git clone https://github.com/vmware-tanzu/helm-charts.git && cd helm-charts && git checkout ${VELERO_HELM_VERSION} && kubectl -n velero apply -f ./charts/velero/crds/ )
}

# The Flink operator, with Core Services in its image (FlinkOperatorWithCoreServices), at DOCKER_TAG
flink_operator() {
  printf "\n"
  printf "\033[1mInstalling Flink Operator\n"
  printf -- "------------------------\033[0m\n"

  FLINK_OPERATOR_IMAGE_REGISTRY=${COMMON_MAIN_REGISTRY}/${MAIN_REPO}
  # The operator's configuration, e.g. how long it waits for a job submission
  FLINK_OPERATOR_VALUES="$(pwd)/flink-operator-values.yaml"
  if [ "$LOCAL" = "true" ]; then
    FLINK_OPERATOR_IMAGE_REGISTRY=${LOCAL_REGISTRY}/${MAIN_REPO}
    echo selected local image for flink operator: ${FLINK_OPERATOR_IMAGE_REGISTRY}
  fi
  if [ "$OFFLINE" = "true" ]; then
    ( cd ${OFFLINE_DIR}/flink-kubernetes-operator && helm -n ${NAMESPACE} upgrade --install flink-kubernetes-operator flink-kubernetes-operator-1.14.0-helm.tgz \
        -f "${FLINK_OPERATOR_VALUES}" \
        --set image.repository="${FLINK_OPERATOR_IMAGE_REGISTRY}/flink-operator" --set image.tag="${DOCKER_TAG}" )
  else
    helm repo add flink-kubernetes-operator https://downloads.apache.org/flink/flink-kubernetes-operator-1.14.0
    helm repo update
    # upgrade --install: install_operators.sh flink brings an existing operator to DOCKER_TAG
    helm -n ${NAMESPACE} upgrade --install flink-kubernetes-operator flink-kubernetes-operator/flink-kubernetes-operator -f "${FLINK_OPERATOR_VALUES}" --set image.repository="${FLINK_OPERATOR_IMAGE_REGISTRY}/flink-operator" --set image.tag="${DOCKER_TAG}"

  fi

  # The platform's flink release goes through the operator's mutating and
  # validating webhooks (#1413). A webhook that doesn't answer yet failed the
  # nightly's installation ("failed calling webhook ... context deadline
  # exceeded"), so the operator counts as installed only when its webhook
  # answers: a server-side dry-run of a FlinkDeployment is admitted, or denied
  # by the webhook itself. When it never answers, the operator's pods, logs and
  # events are printed, so the failure shows its cause.
  FLINK_WEBHOOK_ATTEMPTS=${FLINK_WEBHOOK_ATTEMPTS:-60}
  flink_webhook_probe() {
    kubectl -n "${NAMESPACE}" apply --dry-run=server -o name -f - <<'PROBE'
apiVersion: flink.apache.org/v1beta1
kind: FlinkDeployment
metadata:
  name: webhook-probe
spec:
  image: flink:1.20
  flinkVersion: v1_20
  serviceAccount: flink
  jobManager:
    resource:
      memory: 1024m
      cpu: 0.5
  taskManager:
    resource:
      memory: 1024m
      cpu: 0.5
PROBE
  }
  flink_operator_diagnostics() {
    selector=app.kubernetes.io/name=flink-kubernetes-operator
    kubectl -n "${NAMESPACE}" get pods -l "${selector}" -o wide || true
    kubectl -n "${NAMESPACE}" describe pods -l "${selector}" || true
    kubectl -n "${NAMESPACE}" logs -l "${selector}" --all-containers --tail=200 || true
    kubectl -n "${NAMESPACE}" get events --sort-by=.lastTimestamp || true
  }
  printf "\033[1mWaiting for the Flink operator and its webhook\033[0m\n"
  kubectl -n "${NAMESPACE}" rollout status deployment/flink-kubernetes-operator --timeout=300s || true
  attempt=1
  until answer=$(flink_webhook_probe 2>&1) || ! printf '%s' "$answer" | grep -q -E 'failed calling webhook|connection refused|no endpoints available'; do
    if [ "$attempt" -ge "$FLINK_WEBHOOK_ATTEMPTS" ]; then
      printf "\033[1mThe Flink operator's webhook did not answer in %s attempts:\033[0m\n%s\n" "$FLINK_WEBHOOK_ATTEMPTS" "$answer" >&2
      flink_operator_diagnostics >&2
      exit 1
    fi
    attempt=$((attempt+1))
    sleep 5
  done
}

# Core Services runs the jar of the operator's image (file:///app/CoreServices.jar), and a running
# job keeps the jar it was submitted with: a new restart nonce cancels it and submits it again from
# the new image, stateless, as shacl_resync.sh does (#1533). Nothing to do before the platform runs it.
restart_core_services() {
  local nonce old
  if ! old=$(kubectl -n "${NAMESPACE}" get flinksessionjob core-services-job -o jsonpath='{.status.jobStatus.jobId}' 2>/dev/null); then
    echo "Core Services is not deployed yet: nothing to restart"
    return 0
  fi
  nonce=$(kubectl -n "${NAMESPACE}" get flinksessionjob core-services-job -o jsonpath='{.spec.restartNonce}')
  kubectl -n "${NAMESPACE}" patch flinksessionjob core-services-job --type merge \
    -p "{\"spec\":{\"restartNonce\":$(( ${nonce:-0} + 1 ))}}" >/dev/null
  echo "Core Services (job ${old:-none}) restarts from the jar of the new operator image"
}

printf "\n"
printf "\033[1mCreate Namspaces ${NAMESPACE}, ${EMQX_OPERATOR_NAMESPACE}\n"
printf -- "------------------------\033[0m\n"
kubectl create namespace ${NAMESPACE} --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace ${EMQX_OPERATOR_NAMESPACE} --dry-run=client -o yaml | kubectl apply -f -

# On an upgrade of the platform: the chart helmfile.yaml needs from the checkout of the new version
if [ "$ONLY" = "velero" ]; then
  velero_chart
  exit 0
fi

# On an upgrade of the platform only this operator changes
if [ "$ONLY" = "flink" ]; then
  flink_operator
  restart_core_services
  printf -- "\033[1mThe Flink operator runs %s.\033[0m\n" "${DOCKER_TAG}"
  exit 0
fi

printf "\n"
printf "\033[1mInstalling Keycloak Operator\n"
printf -- "------------------------\033[0m\n"
if [ "$OFFLINE" = "true" ]; then
  for crd in ${KEYCLOAK_CRDS}; do
    kubectl -n ${NAMESPACE} apply -f ${OFFLINE_DIR}/${crd}.k8s.keycloak.org-v1.yml
  done
else
  for crd in ${KEYCLOAK_CRDS}; do
    kubectl -n ${NAMESPACE} apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/${KEYCLOAK_VERSION}/kubernetes/${crd}.k8s.keycloak.org-v1.yml
  done
fi
# An existing platform: the operator of Keycloak 26 creates the Secret keycloak-initial-admin
# itself, unless the Keycloak resource names another one. The platform's chart owns that
# Secret, and the operator would stop there and take Keycloak down until the chart is
# upgraded. So the resource names a copy of it before the operator changes; the chart
# adopts the copy (its annotations) and sets the same.
if kubectl -n ${NAMESPACE} get keycloak keycloak > /dev/null 2>&1; then
  if ! kubectl -n ${NAMESPACE} get secret keycloak-bootstrap-admin > /dev/null 2>&1; then
    kubectl -n ${NAMESPACE} get secret keycloak-initial-admin -o yaml \
      | yq '.metadata = {"name": "keycloak-bootstrap-admin", "labels": {"app.kubernetes.io/managed-by": "Helm"},
          "annotations": {"meta.helm.sh/release-name": "keycloak", "meta.helm.sh/release-namespace": "'${NAMESPACE}'"}}' \
      | kubectl -n ${NAMESPACE} create -f -
  fi
  kubectl -n ${NAMESPACE} patch keycloak keycloak --type merge \
    -p '{"spec":{"bootstrapAdmin":{"user":{"secret":"keycloak-bootstrap-admin"}}}}'
fi
if [ "$OFFLINE" = "true" ]; then
  kubectl -n ${NAMESPACE} apply -f ${OFFLINE_DIR}/kubernetes.yml
else
  kubectl -n ${NAMESPACE} apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/${KEYCLOAK_VERSION}/kubernetes/kubernetes.yml
fi

# On an upgrade only this operator changes, and not every step below can run twice
if [ "$ONLY" = "keycloak" ]; then
  exit 0
fi

printf "\n"
printf "\033[1mInstalling Strimzi Operator\n"
printf -- "------------------------\033[0m\n"
if [ "$OFFLINE" = "true" ]; then
  kubectl -n ${NAMESPACE}  apply -f ${OFFLINE_DIR}/strimzi-cluster-operator-${STRIMZI_VERSION}.yaml
else
wget -O- https://github.com/strimzi/strimzi-kafka-operator/releases/download/${STRIMZI_VERSION}/strimzi-cluster-operator-${STRIMZI_VERSION}.yaml 2>/dev/null \
  | sed "s/namespace: myproject/namespace: ${NAMESPACE}/g" \
  | kubectl -n ${NAMESPACE}  apply -f -
fi

printf "\n"
printf "\033[1mInstalling Cert-Manager CRD\n"
printf -- "------------------------\033[0m\n"
if [ "$OFFLINE" = "true" ]; then
  kubectl apply -f ${OFFLINE_DIR}/cert-manager.yaml
else
  kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v${CERT_MANAGER_VERSION}/cert-manager.yaml
fi




printf "\n"
printf "\033[1mInstalling Flink SQL Operator CRD\n"
printf -- "------------------------\033[0m\n"
kubectl -n ${NAMESPACE} apply -f ../FlinkSqlServicesOperator/kubernetes/crd.yml

printf "\n"
printf "\033[1mInstalling Postgres-operator ${POSTGRES_OPERATOR_VERSION}\n"
printf -- "------------------------\033[0m\n"
if [ "$OFFLINE" = "true" ]; then
  ( cd ${OFFLINE_DIR}/postgres-operator && helm -n iff upgrade --install postgres-operator ./charts/postgres-operator --set image.registry=${EXT_REGISTRY3} --set configGeneral.docker_image=${EXT_REGISTRY4}/zalando/spilo-15:3.2-p1)
else
  rm -rf postgres-operator
  git clone https://github.com/zalando/postgres-operator.git
  ( cd postgres-operator && git fetch && git checkout ${POSTGRES_OPERATOR_VERSION} && helm -n iff upgrade --install postgres-operator ./charts/postgres-operator )
fi


printf "\n"
printf "\033[1mInstalling EMQX Operator\n"
printf -- "------------------------\033[0m\n"
printf "\033[1mWait up to 5 minutes for cert-manager to settle\n"
kubectl -n cert-manager wait --timeout=300s --for=condition=ready pod -l app=cert-manager
kubectl -n cert-manager wait --timeout=300s --for=condition=ready pod -l app=cainjector
kubectl -n cert-manager wait --timeout=300s --for=condition=ready pod -l app=webhook
# One attempt. Every step is chained with &&: the function runs as the
# condition of the retry loop, where set -e does not stop at a failed step.
install_emqx_operator() {
  if [ "$OFFLINE" = "true" ]; then
    ( cd ${OFFLINE_DIR}/emqx-operator && helm -n ${EMQX_OPERATOR_NAMESPACE} upgrade --install --atomic emqx-operator ./deploy/charts/emqx-operator \
      --set image.repository=${REGISTRY}/emqx/emqx-operator-controller )
  else
    helm repo add emqx https://repos.emqx.io/charts &&
    helm repo update &&
    helm upgrade --install emqx-operator emqx/emqx-operator --namespace ${EMQX_OPERATOR_NAMESPACE} --create-namespace --version ${EMQX_OPERATOR_VERSION}
  fi
}
EMQX_OPERATOR_ATTEMPTS=10
attempt=1
printf "\033[1mNow installing\n"
until install_emqx_operator; do
  if [ $attempt -ge $EMQX_OPERATOR_ATTEMPTS ]; then
    printf "\033[1mInstalling the EMQX operator failed in all %s attempts\033[0m\n" "$EMQX_OPERATOR_ATTEMPTS" >&2
    exit 1
  fi
  printf "\033[1mInstalling the EMQX operator failed (attempt %s of %s), trying again in 10 s\n" "$attempt" "$EMQX_OPERATOR_ATTEMPTS"
  attempt=$((attempt+1))
  sleep 10
done


printf "\n"
printf "\033[1mInstalling Reloader Operator\n"
printf -- "------------------------\033[0m\n"
if [ "$OFFLINE" = "true" ]; then
  ( cd ${OFFLINE_DIR}/Reloader && helm upgrade --install --atomic reloader ./deployments/kubernetes/chart/reloader \
      --set reloader.image.name=${REGISTRY}/stakater/reloader --set reloader.reloadOnCreate=true)
else
  helm repo add stakater https://stakater.github.io/stakater-charts
  helm repo update
  helm upgrade --install reloader stakater/reloader --version ${RELOADER_HELM_VERSION} --set reloader.reloadOnCreate=true
fi

printf "\n"
printf "\033[1mPrepare Velero Helm Chart Repo\n"
printf -- "------------------------\033[0m\n"

velero_chart


flink_operator

printf -- "\033[1mOperators installed successfully.\033[0m\n"
