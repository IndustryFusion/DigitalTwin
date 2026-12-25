{{- /*
Copyright (c) 2026 IndustryFusion Foundation

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
*/ -}}
{{- define "kms-deployer.image" -}}
{{ .Values.mainRegistry }}/{{ .Values.mainRepo }}/kms-deployer:{{ .Values.mainVersion }}
{{- end -}}

{{- define "kms-deployer.command" -}}
["python3", "-m", "kms_deployer.main"]
{{- end -}}

{{/* The Job make and a GUI start: they set the name and the parameters
     (TARGET, ACTION, DRY_RUN, PACKAGE_SOURCE, ...) and nothing else. */}}
{{- define "kms-deployer.job" -}}
apiVersion: batch/v1
kind: Job
metadata:
  name: TEMPLATE
  namespace: {{ .Release.Namespace }}
  labels:
    app: kms-deployer
spec:
  backoffLimit: 0
  activeDeadlineSeconds: {{ .Values.kmsDeployer.activeDeadlineSeconds }}
  ttlSecondsAfterFinished: {{ .Values.kmsDeployer.ttlSecondsAfterFinished }}
  template:
    metadata:
      labels:
        app: kms-deployer
        # Writes the KMS graphs: Fuseki's NetworkPolicy lets it in on the full port (#1370).
        fuseki-access: write
        # Reads and stops jobs: Flink's NetworkPolicy lets it in at the REST service (#1607).
        flink-access: rest
    spec:
      serviceAccountName: kms-deployer
      restartPolicy: Never
      imagePullSecrets:
        - name: {{ .Values.pullSecretCredentials }}
      securityContext:
        runAsNonRoot: true
        runAsUser: 1000
        runAsGroup: 1000
        fsGroup: 1000
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: kms-deployer
          image: {{ include "kms-deployer.image" . }}
          imagePullPolicy: Always
          command: {{ include "kms-deployer.command" . }}
          securityContext:
            allowPrivilegeEscalation: false
            capabilities:
              drop: ["ALL"]
          resources: {{- toYaml .Values.kmsDeployer.resources | nindent 12 }}
          env:
            - name: HELMFILE_ENVIRONMENT
              value: {{ .Values.kmsDeployer.helmfileEnvironment | quote }}
            - name: NAMESPACE
              valueFrom: {fieldRef: {fieldPath: metadata.namespace}}
            - name: POD_NAME
              valueFrom: {fieldRef: {fieldPath: metadata.name}}
            - name: JOB_NAME
              valueFrom: {fieldRef: {fieldPath: "metadata.labels['job-name']"}}
            - name: KAFKA_BOOTSTRAP
              value: {{ .Values.kmsDeployer.kafkaBootstrap | quote }}
            - name: KAFKA_HEAP_OPTS
              value: {{ .Values.kmsDeployer.kafkaHeapOpts | quote }}
            - name: NGSILD_URL
              value: {{ .Values.kmsDeployer.ngsildUrl | quote }}
            - name: KEYCLOAK_TOKEN_URL
              value: {{ .Values.kmsDeployer.keycloakTokenUrl | quote }}
            - name: KEYCLOAK_CLIENT_ID
              valueFrom: {secretKeyRef: {name: keycloak-client-secret-kms-deployer, key: CLIENT_ID, optional: true}}
            - name: KEYCLOAK_CLIENT_SECRET
              valueFrom: {secretKeyRef: {name: keycloak-client-secret-kms-deployer, key: CLIENT_SECRET, optional: true}}
            - name: PACKAGE_TOKEN_FILE
              value: /var/run/secrets/kms-deployer/token
          volumeMounts:
            - name: package
              mountPath: /package
            - name: work
              mountPath: /work
            - name: package-token
              mountPath: /var/run/secrets/kms-deployer
              readOnly: true
      volumes:
        - name: package
          emptyDir:
            sizeLimit: {{ .Values.kmsDeployer.packageSizeLimit }}
        - name: work
          emptyDir: {}
        # the token a package server checks with a TokenReview (url source)
        - name: package-token
          projected:
            sources:
              - serviceAccountToken:
                  audience: kms-deployer-package
                  expirationSeconds: 600
                  path: token
{{- end -}}


{{/* The Job the post-install and post-upgrade hook starts to record the build
     key (build-key-hook.yaml); policy-wait.yaml dry-runs the same Job. */}}
{{- define "kms-deployer.build-key-job" -}}
{{- $job := include "kms-deployer.job" . | fromYaml }}
{{- $_ := set $job.metadata "name" "kms-deployer-build-key" }}
{{- $container := index $job.spec.template.spec.containers 0 }}
{{- $_ := set $container "env" (concat $container.env (list
      (dict "name" "TARGET" "value" "package")
      (dict "name" "ACTION" "value" "build-key")
      (dict "name" "REQUESTED_BY" "value" "helm"))) }}
{{- toYaml $job }}
{{- end -}}
