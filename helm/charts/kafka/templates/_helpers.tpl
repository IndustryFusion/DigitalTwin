{{/* vim: set filetype=mustache: */}}
{{/*
Expand the name of the chart.
*/}}
{{- define "strimzi.name" -}}
{{- default "strimzi" .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "strimzi.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "strimzi.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
The peers of a Kafka listener (#1651): every pod of the platform's namespace,
and each kafka.networkPolicy.clients entry (a namespace and a pod selector).
Nothing while kafka.networkPolicy.enabled is false.
*/}}
{{- define "kafka.listenerPeers" }}
{{- if .Values.kafka.networkPolicy.enabled }}
        networkPolicyPeers:
          - namespaceSelector:
              matchLabels:
                kubernetes.io/metadata.name: {{ .Release.Namespace | quote }}
{{- range .Values.kafka.networkPolicy.clients }}
          - namespaceSelector:
              matchLabels:
                kubernetes.io/metadata.name: {{ .namespace | quote }}
            podSelector:
              {{- toYaml .podSelector | nindent 14 }}
{{- end }}
{{- end }}
{{- end }}
