{{/*
Expand the name of the chart.
*/}}
{{- define "service-npc.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" | lower }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "service-npc.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" | lower }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" | lower }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" | lower }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "service-npc.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" | lower }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "service-npc.labels" -}}
helm.sh/chart: {{ include "service-npc.chart" . }}
{{ include "service-npc.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "service-npc.selectorLabels" -}}
app.kubernetes.io/name: {{ include "service-npc.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "service-npc.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "service-npc.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
Secret holding the certificate of the gateway's WebTransport listener.
*/}}
{{- define "service-npc.gatewaySecret" -}}
{{- default (printf "%s-gateway-tls" (include "service-npc.fullname" .)) .Values.gateway.webTransport.tlsSecretName }}
{{- end }}

{{/*
Secret holding the cluster client's token key (clusterClient).
*/}}
{{- define "service-npc.clusterKeySecret" -}}
{{- default (printf "%s-cluster-key" (include "service-npc.fullname" .)) .Values.clusterClient.existingSecret }}
{{- end }}

{{/*
Secret holding the token of the cluster client's API (key `token`): the admin
panel's BFF reads it too (chart dyingstar-admin, same namespace).
*/}}
{{- define "service-npc.clusterApiSecret" -}}
{{- default (printf "%s-cluster-client-api" (include "service-npc.fullname" .)) .Values.clusterClient.api.existingSecret }}
{{- end }}

{{/*
Non-empty when the cluster client reaches the gateway over WebTransport: the
certificate must name the gateway's Service.
*/}}
{{- define "service-npc.clusterClientWebTransport" -}}
{{- if and .Values.gateway.webTransport.enabled .Values.gateway.webTransport.certificate.serviceNames }}true{{ end }}
{{- end }}
