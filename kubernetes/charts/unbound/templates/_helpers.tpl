{{- define "unbound.fullname" -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "unbound.labels" -}}
app.kubernetes.io/name: {{ include "unbound.fullname" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end -}}

{{- define "unbound.selectorLabels" -}}
app.kubernetes.io/name: {{ include "unbound.fullname" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "unbound.probeExec" -}}
exec:
  command:
    - /usr/bin/drill-hc
    - -Q
    - -p
    - {{ .Values.port | quote }}
    - "@::1"
    - {{ .Values.healthDomain | quote }}
    - AAAA
{{- end -}}

{{- define "unbound.serviceSpec" -}}
ipFamilyPolicy: {{ .Values.service.ipFamilyPolicy }}
ipFamilies:
  - IPv6
selector:
{{ include "unbound.selectorLabels" . | indent 2 }}
ports:
  - name: dns-udp
    port: {{ .Values.service.port }}
    targetPort: dns-udp
    protocol: UDP
  - name: dns-tcp
    port: {{ .Values.service.port }}
    targetPort: dns-tcp
{{- end -}}

{{- define "unbound.egressDnsPorts" -}}
toPorts:
  - ports:
      - port: "53"
        protocol: UDP
      - port: "53"
        protocol: TCP
{{- if .Values.egress.allowDoT }}
      - port: "853"
        protocol: TCP
{{- end }}
{{- end -}}

{{- define "unbound.conf" -}}
server:
    interface: ::0
    port: {{ .Values.port }}
    do-ip4: no
    do-ip6: yes
    do-udp: yes
    do-tcp: yes
    prefer-ip6: yes

    do-daemonize: no
    username: ""
    chroot: ""
    logfile: ""
    pidfile: ""
    verbosity: 1
{{- if .Values.dns64.enabled }}
    module-config: "dns64 validator iterator"
    dns64-prefix: {{ .Values.dns64.prefix }}
{{- end }}

    root-hints: "/var/unbound/root.hints"
    trust-anchor-file: "/var/unbound/root.key"
    tls-cert-bundle: "/etc/ssl/certs/ca-certificates.crt"

    num-threads: {{ .Values.cache.numThreads }}
    msg-cache-size: {{ .Values.cache.msgSize }}
    rrset-cache-size: {{ .Values.cache.rrsetSize }}
    so-sndbuf: 0
    edns-buffer-size: 1232

    hide-identity: yes
    hide-version: yes
    harden-glue: yes
    harden-dnssec-stripped: yes
    harden-referral-path: yes
    harden-algo-downgrade: yes
    use-caps-for-id: no
    qname-minimisation: yes
    aggressive-nsec: yes
    rrset-roundrobin: yes
    minimal-responses: yes
    prefetch: yes
    prefetch-key: yes

    local-zone: "{{ .Values.healthDomain }}." static
    local-data: "{{ .Values.healthDomain }}. IN AAAA ::1"

{{- range .Values.accessControl }}
    access-control: {{ . }}
{{- end }}
{{- range .Values.privateAddresses }}
    private-address: {{ . }}
{{- end }}
{{- range .Values.privateDomains }}
    private-domain: "{{ . }}"
{{- end }}
{{- range .Values.domainInsecure }}
    domain-insecure: "{{ . }}"
{{- end }}

remote-control:
    control-enable: no

{{- range .Values.forwardZones }}
forward-zone:
    name: "{{ .name }}"
{{- if .forwardTlsUpstream }}
    forward-tls-upstream: yes
{{- end }}
{{- range .forwardAddrs }}
    forward-addr: {{ . }}
{{- end }}
{{- end }}
{{- end -}}
