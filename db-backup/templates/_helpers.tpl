{{/*
Expand the name of the chart.
*/}}
{{- define "db-backup.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" | lower }}
{{- end }}

{{/*
Create a default fully qualified app name.
If release name contains chart name it will be used as a full name.
*/}}
{{- define "db-backup.fullname" -}}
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
{{- define "db-backup.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" | lower }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "db-backup.labels" -}}
helm.sh/chart: {{ include "db-backup.chart" . }}
{{ include "db-backup.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "db-backup.selectorLabels" -}}
app.kubernetes.io/name: {{ include "db-backup.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Name of the PV/PVC backed by the TrueNAS NFS export.
PersistentVolumes are cluster-scoped, so the namespace is part of the PV name.
*/}}
{{- define "db-backup.pvName" -}}
{{- printf "%s-%s" .Release.Namespace (include "db-backup.fullname" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "db-backup.pvcName" -}}
{{- include "db-backup.fullname" . }}
{{- end }}

{{/*
Pod-level scheduling + the NFS volume, shared by every backup CronJob.
*/}}
{{- define "db-backup.podCommon" -}}
{{- with .Values.nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
volumes:
  {{- if eq .Values.destination "sftp" }}
  # Scratch space for the dumps; the `ship` container pushes them to TrueNAS.
  - name: backup
    emptyDir: {}
  - name: sftp
    secret:
      secretName: {{ .Values.sftp.secretName }}
      defaultMode: 0400
  {{- else }}
  - name: backup
    persistentVolumeClaim:
      claimName: {{ include "db-backup.pvcName" . }}
  {{- end }}
{{- end }}

{{/*
Fails the render on an unknown destination, or on a feature the sftp mode
does not support.
*/}}
{{- define "db-backup.checkDestination" -}}
{{- if not (has .Values.destination (list "nfs" "sftp")) }}
{{- fail (printf "destination must be nfs or sftp, got %q" .Values.destination) }}
{{- end }}
{{- if and (eq .Values.destination "sftp") .Values.scylla.enabled }}
{{- fail "destination sftp supports PostgreSQL only: set scylla.enabled=false" }}
{{- end }}
{{- if and (eq .Values.destination "sftp") (not .Values.sftp.path) }}
{{- fail "sftp.path is required with destination sftp" }}
{{- end }}
{{- end }}

{{/*
CronJob spec fields shared by every backup CronJob.
*/}}
{{- define "db-backup.cronCommon" -}}
schedule: {{ .Values.schedule | quote }}
{{- with .Values.timeZone }}
# Without this a CronJob runs on the controller-manager's clock (UTC), while
# the TrueNAS snapshot task runs on the NAS's local clock — the dump would
# silently land after the snapshot it is supposed to precede.
timeZone: {{ . | quote }}
{{- end }}
concurrencyPolicy: Forbid
successfulJobsHistoryLimit: 3
failedJobsHistoryLimit: 3
{{- end }}
