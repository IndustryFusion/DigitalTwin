{{/*
Copyright (C) 2026 Intel Corporation
SPDX-License-Identifier: Apache-2.0
*/}}
{{/*
Expand the name of the chart.
*/}}
{{- define "rag-tool.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "rag-tool.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "rag-tool.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/name: {{ include "rag-tool.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "rag-tool.selectorLabels" -}}
app.kubernetes.io/name: {{ include "rag-tool.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Container image reference: repository + tag, the tag defaulting to the chart
version of the published images. Usage: include "rag-tool.image" (dict "image" .Values.mcp.image "root" .)
*/}}
{{- define "rag-tool.image" -}}
{{- printf "%s:%s" .image.repository (.image.tag | default (printf "v%s" .root.Chart.AppVersion) | toString) }}
{{- end }}

{{/*
A user or password for a database address: percent-encoded, a space as %20.
*/}}
{{- define "rag-tool.dsnEscape" -}}
{{- . | urlquery | replace "+" "%20" }}
{{- end }}

{{/*
Name of the Secret holding the shared API_KEY.
*/}}
{{- define "rag-tool.authSecretName" -}}
{{- .Values.auth.existingSecret | default (printf "%s-auth" (include "rag-tool.fullname" .)) }}
{{- end }}
