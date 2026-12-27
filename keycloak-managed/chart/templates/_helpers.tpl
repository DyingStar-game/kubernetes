{{/*
Noms publics construits à partir de `envSuffix` (convention du dépôt, voir
CLAUDE.md) : la preprod ajoute `-preprod` au premier label, la racine devient
`preprod.dyingstar-game.com`. Rien à lister par environnement.
*/}}

{{/* auth.dyingstar-game.com / auth-preprod.dyingstar-game.com : issuer et URL publique. */}}
{{- define "keycloak-managed.authHost" -}}
auth{{ .Values.envSuffix }}.dyingstar-game.com
{{- end -}}

{{/* admin.dyingstar-game.space / admin-preprod.dyingstar-game.space : panneau d'admin. */}}
{{- define "keycloak-managed.adminHost" -}}
admin{{ .Values.envSuffix }}.dyingstar-game.space
{{- end -}}

{{/* npc-studio.dyingstar-game.space / npc-studio-preprod.dyingstar-game.space : studio PNJ. */}}
{{- define "keycloak-managed.npcStudioHost" -}}
npc-studio{{ .Values.envSuffix }}.dyingstar-game.space
{{- end -}}

{{/* dyingstar-game.com / preprod.dyingstar-game.com : site et launcher (rootUrl). */}}
{{- define "keycloak-managed.rootHost" -}}
{{- with .Values.envSuffix }}{{ trimPrefix "-" . }}.{{ end -}}
dyingstar-game.com
{{- end -}}

{{/* Image custom de Keycloak (CR et jobs de bootstrap) : un seul tag pour les trois. */}}
{{- define "keycloak-managed.image" -}}
{{ .Values.image.repository }}:{{ required "image.tag est obligatoire" .Values.image.tag }}
{{- end -}}
