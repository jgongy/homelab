{{- define "app.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else if .Values.nameOverride -}}
{{- .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "app.selectorLabels" -}}
{{- $sel := .Values.selectorLabels | default dict -}}
{{- if gt (len $sel) 0 -}}
{{- range $i, $k := keys $sel | sortAlpha -}}
{{- if gt $i 0 }}{{ "\n" }}{{ end -}}
{{ $k }}: {{ index $sel $k | quote }}
{{- end -}}
{{- else -}}
app.kubernetes.io/name: {{ include "app.fullname" . }}
{{- end -}}
{{- end -}}

{{- define "app.labels" -}}
{{- $sel := .Values.selectorLabels | default dict -}}
{{- include "app.selectorLabels" . }}
{{- range $k := keys (.Values.commonLabels | default dict) | sortAlpha }}
{{- if not (or (hasKey $sel $k) (and (eq (len $sel) 0) (eq $k "app.kubernetes.io/name"))) }}
{{ $k }}: {{ index $.Values.commonLabels $k | quote }}
{{- end }}
{{- end -}}
{{- end -}}

{{- define "app.imageRef" -}}
{{- if and .tag .digest -}}
{{- printf "%s:%s@%s" .repository .tag .digest -}}
{{- else if .digest -}}
{{- printf "%s@%s" .repository .digest -}}
{{- else -}}
{{- printf "%s:%s" .repository .tag -}}
{{- end -}}
{{- end -}}

{{- define "app.persistenceEnabled" -}}
{{- if or (not (hasKey . "enabled")) (index . "enabled") -}}true{{- end -}}
{{- end -}}

{{- define "app.persistenceRetain" -}}
{{- if or (not (hasKey . "retain")) (index . "retain") -}}true{{- end -}}
{{- end -}}

{{- define "app.hasRWOPersistence" -}}
{{- $found := false -}}
{{- range $name, $p := (.Values.persistence | default dict) -}}
{{- if include "app.persistenceEnabled" $p -}}
{{- $modes := default (list "ReadWriteOnce") $p.accessModes -}}
{{- if has "ReadWriteOnce" $modes -}}
{{- $found = true -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if $found -}}true{{- end -}}
{{- end -}}

{{- define "app.rightsizingProfile" -}}
{{- $p := .Values.rightsizing.profile | default dict -}}
{{- $parts := list -}}
{{- if hasKey $p "window" -}}
{{- $parts = append $parts (printf "window=%v" (index $p "window")) -}}
{{- end -}}
{{- if hasKey $p "metric" -}}
{{- $parts = append $parts (printf "metric=%v" (index $p "metric")) -}}
{{- end -}}
{{- if hasKey $p "stat" -}}
{{- $parts = append $parts (printf "stat=%v" (index $p "stat")) -}}
{{- end -}}
{{- if hasKey $p "quantile" -}}
{{- $parts = append $parts (printf "quantile=%v" (index $p "quantile")) -}}
{{- end -}}
{{- if hasKey $p "useVpa" -}}
{{- $parts = append $parts (printf "use_vpa=%v" (index $p "useVpa")) -}}
{{- end -}}
{{- if hasKey $p "minDownsizeDays" -}}
{{- $parts = append $parts (printf "min_downsize_days=%v" (index $p "minDownsizeDays")) -}}
{{- end -}}
{{- if hasKey $p "driftThreshold" -}}
{{- $parts = append $parts (printf "drift_threshold=%v" (index $p "driftThreshold")) -}}
{{- end -}}
{{- if hasKey $p "headroom" -}}
{{- $parts = append $parts (printf "headroom=%v" (index $p "headroom")) -}}
{{- end -}}
{{- join "," $parts -}}
{{- end -}}

{{- define "app.reloaderAnnotations" -}}
{{- $secrets := .Values.reloader.secrets | default list -}}
{{- if gt (len $secrets) 0 -}}
secret.reloader.stakater.com/reload: {{ join "," $secrets | quote }}
{{- end -}}
{{- $cms := list -}}
{{- range (.Values.reloader.configMaps | default list) -}}
{{- $cms = append $cms . -}}
{{- end -}}
{{- if and .Values.homelabCA.enabled .Values.homelabCA.reload -}}
{{- if not (has .Values.homelabCA.configMapName $cms) -}}
{{- $cms = append $cms .Values.homelabCA.configMapName -}}
{{- end -}}
{{- end -}}
{{- if gt (len $cms) 0 -}}
{{ if gt (len $secrets) 0 }}{{ "\n" }}{{ end -}}
configmap.reloader.stakater.com/reload: {{ join "," $cms | quote }}
{{- end -}}
{{- end -}}

{{- define "app.containerSecurityContext" -}}
{{- $defaults := dict "allowPrivilegeEscalation" false "readOnlyRootFilesystem" true "capabilities" (dict "drop" (list "ALL")) -}}
{{- $merged := mustMergeOverwrite (deepCopy $defaults) (deepCopy (. | default dict)) -}}
{{- toYaml $merged -}}
{{- end -}}

{{- define "app.renderEnv" -}}
{{- $rawEnv := .env -}}
{{- $homelabCA := .homelabCA -}}
{{- $skipCA := .skipDefaultMounts | default false -}}
{{- $hasEnvVar := false -}}
{{- if kindIs "slice" $rawEnv -}}
{{- range $item := $rawEnv -}}
{{- if eq (index $item "name") $homelabCA.envVar -}}
{{- $hasEnvVar = true -}}
{{- end }}
- {{ toYaml $item | indent 2 | trimPrefix "  " }}
{{- end -}}
{{- else if kindIs "map" $rawEnv -}}
{{- range $k := keys $rawEnv | sortAlpha -}}
{{- if eq $k $homelabCA.envVar -}}
{{- $hasEnvVar = true -}}
{{- end -}}
{{- $v := index $rawEnv $k -}}
{{- if kindIs "map" $v }}
- name: {{ $k }}
{{- if hasKey $v "valueFrom" }}
  valueFrom:
{{ toYaml $v.valueFrom | indent 4 }}
{{- else if or (hasKey $v "secretKeyRef") (hasKey $v "configMapKeyRef") (hasKey $v "fieldRef") (hasKey $v "resourceFieldRef") }}
  valueFrom:
{{ toYaml $v | indent 4 }}
{{- else if hasKey $v "value" }}
  value: {{ $v.value | quote }}
{{- end }}
{{- else }}
- name: {{ $k }}
  value: {{ $v | quote }}
{{- end }}
{{- end -}}
{{- end -}}
{{- if and $homelabCA.enabled (not $skipCA) (not $hasEnvVar) }}
- name: {{ $homelabCA.envVar }}
  value: {{ $homelabCA.mountPath | quote }}
{{- end -}}
{{- end -}}

{{- define "app.containerFields" -}}
{{- $c := .container -}}
image: {{ include "app.imageRef" $c.image | quote }}
imagePullPolicy: {{ $c.image.pullPolicy | default "IfNotPresent" }}
{{- with $c.restartPolicy }}
restartPolicy: {{ . }}
{{- end }}
{{- with $c.command }}
command:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.args }}
args:
{{ toYaml . | indent 2 }}
{{- end }}
{{- $env := include "app.renderEnv" (dict "env" ($c.env | default dict) "homelabCA" .homelabCA "skipDefaultMounts" .skipDefaultMounts) | trim }}
{{- if ne $env "" }}
env:
{{ $env | indent 2 }}
{{- end }}
{{- with $c.envFrom }}
envFrom:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.ports }}
ports:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.startupProbe }}
startupProbe:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.livenessProbe }}
livenessProbe:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.readinessProbe }}
readinessProbe:
{{ toYaml . | indent 2 }}
{{- end }}
{{- with $c.lifecycle }}
lifecycle:
{{ toYaml . | indent 2 }}
{{- end }}
securityContext:
{{ include "app.containerSecurityContext" $c.securityContext | indent 2 }}
{{- with $c.resources }}
resources:
{{ toYaml . | indent 2 }}
{{- end }}
{{- end -}}
