{{- define "tenant-cluster.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 65532
runAsGroup: 65532
fsGroup: 65532
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "tenant-cluster.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop:
    - ALL
{{- end -}}

{{- define "tenant-cluster.syncPodSpec" -}}
serviceAccountName: talos-bootstrap-sync
restartPolicy: OnFailure
nodeSelector:
  role.homelab/pool: platform
securityContext:
{{ include "tenant-cluster.podSecurityContext" . | indent 2 }}
containers:
  - name: sync
    image: {{ .Values.talos.syncImage }}
    imagePullPolicy: IfNotPresent
    command:
      - python3
      - /opt/scripts/talos-bootstrap-sync.py
    env:
      - name: CLUSTER_NAME
        value: {{ .Values.clusterName | quote }}
      - name: NAMESPACE
        value: {{ .Release.Namespace | quote }}
      - name: MGMT_API_BASE
        value: "https://kubernetes.default.svc"
      - name: SA_TOKEN_PATH
        value: "/var/run/secrets/kubernetes.io/serviceaccount/token"
      - name: SA_CA_PATH
        value: "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
      - name: CA_SECRET_NAME
        value: "{{ .Values.clusterName }}-ca"
      - name: KUBECONFIG_SECRET_NAME
        value: "{{ .Values.clusterName }}-admin-kubeconfig"
      - name: KUBECONFIG_KEY
        value: "admin.svc"
      - name: TALOS_CA_SECRET_NAME
        value: "{{ .Values.clusterName }}-talos-ca"
      - name: TALOS_SECRETS_NAME
        value: "{{ .Values.clusterName }}-talos-secrets"
      - name: TALOS_BUNDLE_SECRET_NAME
        value: "{{ .Values.clusterName }}-talos"
      - name: BOOTSTRAP_NAMESPACE
        value: "kube-system"
      - name: BOOTSTRAP_AUTH_GROUP
        value: "system:bootstrappers:kubeadm:default-node-token"
      - name: BOOTSTRAP_TOKEN_TTL_HOURS
        value: "24"
      - name: TMPDIR
        value: "/tmp"
      - name: READY_ATTEMPTS
        value: "100"
      - name: READY_INTERVAL_SECONDS
        value: "5"
    securityContext:
{{ include "tenant-cluster.containerSecurityContext" . | indent 6 }}
    resources:
      requests:
        cpu: 10m
        memory: 32Mi
      limits:
        memory: 128Mi
    volumeMounts:
      - name: script
        mountPath: /opt/scripts
        readOnly: true
      - name: tmp
        mountPath: /tmp
volumes:
  - name: script
    configMap:
      name: {{ .Values.clusterName }}-talos-bootstrap-sync
      defaultMode: 0555
  - name: tmp
    emptyDir: {}
{{- end -}}

{{- define "tenant-cluster.openbaoAuthSyncPodSpec" -}}
serviceAccountName: openbao-tenant-auth-sync
restartPolicy: OnFailure
nodeSelector:
  role.homelab/pool: platform
securityContext:
{{ include "tenant-cluster.podSecurityContext" . | indent 2 }}
containers:
  - name: sync
    image: {{ .Values.talos.syncImage }}
    imagePullPolicy: IfNotPresent
    command:
      - python3
      - -B
      - /opt/scripts/openbao-auth-sync.py
    env:
      - name: OPENBAO_ADDR
        value: "https://openbao.openbao-tenants.svc.cluster.local:8200"
      - name: OPENBAO_NAMESPACE
        value: {{ .Values.clusterName | quote }}
      - name: OPENBAO_ROLE
        value: "openbao-tenant-auth-sync-{{ .Values.clusterName }}"
      - name: AUTH_MOUNT
        value: "kubernetes"
      - name: BOUND_ISSUER
        value: "https://kubernetes.default.svc.cluster.local"
      - name: SA_PUB_PATH
        value: "/tenant-sa/sa.pub"
      - name: OPENBAO_CA_PATH
        value: "/openbao/tls/ca.crt"
      - name: KUBE_SA_TOKEN_PATH
        value: "/var/run/secrets/kubernetes.io/serviceaccount/token"
      - name: READY_ATTEMPTS
        value: "60"
      - name: READY_INTERVAL_SECONDS
        value: "5"
    securityContext:
{{ include "tenant-cluster.containerSecurityContext" . | indent 6 }}
    resources:
      requests:
        cpu: 10m
        memory: 32Mi
      limits:
        memory: 128Mi
    volumeMounts:
      - name: script
        mountPath: /opt/scripts
        readOnly: true
      - name: tenant-sa-pub
        mountPath: /tenant-sa
        readOnly: true
      - name: openbao-ca
        mountPath: /openbao/tls
        readOnly: true
volumes:
  - name: script
    configMap:
      name: {{ .Values.clusterName }}-openbao-auth-sync
      defaultMode: 0555
  - name: tenant-sa-pub
    secret:
      secretName: {{ .Values.clusterName }}-sa-certificate
      items:
        - key: sa.pub
          path: sa.pub
  - name: openbao-ca
    secret:
      secretName: openbao-tls-ca
      items:
        - key: ca.crt
          path: ca.crt
{{- end -}}

{{- define "tenant-cluster.proxmoxEgressRules" -}}
- toEndpoints:
    - matchLabels:
        kamaji.clastix.io/component: deployment
  toPorts:
    - ports:
        - port: "6443"
          protocol: TCP
- toCIDR:
    - {{ .Values.proxmox.haproxyV6 }}
  toPorts:
    - ports:
        - port: "443"
          protocol: TCP
{{- end -}}

{{- define "tenant-cluster.talosConfigTemplateSpec" -}}
{{- $baseUrl := .Values.harbor.baseUrl -}}
template:
  spec:
    generateType: worker
    talosVersion: {{ .Values.talos.version }}
    strategicPatches:
      - |
        # TODO: Re-enable workloadIsolation once upstream Tetragon supports nested PID namespaces.
        apiVersion: v1alpha1
        kind: SecurityProfileConfig
        workloadIsolation: false
      - |
        apiVersion: v1alpha1
        kind: DiscoveryServiceConfig
        name: default
        $patch: delete
      - |
        apiVersion: v1alpha1
        kind: TimeSyncConfig
        ntp:
          servers:
{{- toYaml .Values.network.ntpServers | nindent 12 }}
      - |
        apiVersion: v1alpha1
        kind: KubeletConfig
        image: {{ .Values.talos.kubeletImage }}
        extraArgs:
          cloud-provider: external
          rotate-server-certificates: "true"
      - |
        apiVersion: v1alpha1
        kind: KubeNodeConfig
        nodeIP:
          validSubnets:
{{- toYaml .Values.network.nodeValidSubnets | nindent 12 }}
      - |
        apiVersion: v1alpha1
        kind: KubeNetworkConfig
        podSubnets:
{{- toYaml .Values.network.podCidrs | nindent 10 }}
        serviceSubnets:
{{- toYaml .Values.network.serviceCidrs | nindent 10 }}
      - |
        apiVersion: v1alpha1
        kind: ResolverConfig
        nameservers:
{{- range .Values.network.dnsServers }}
          - address: {{ . }}
{{- end }}
        hostDNS:
          enabled: true
          forwardKubeDNSToHost: true
{{- range .Values.harbor.mirrors }}
      - |
        apiVersion: v1alpha1
        kind: RegistryMirrorConfig
        name: {{ .host }}
        endpoints:
          - url: {{ $baseUrl }}/v2/{{ .proxyProject }}
            overridePath: true
{{- end }}
{{- if .Values.harbor.staticHostIpv6 }}
{{- $harborHost := $baseUrl | trimPrefix "https://" | trimPrefix "http://" }}
      - |
        apiVersion: v1alpha1
        kind: StaticHostConfig
        name: {{ .Values.harbor.staticHostIpv6 | quote }}
        hostnames:
          - {{ $harborHost }}
{{- end }}
{{- if and .Values.harbor.auth .Values.harbor.auth.username .Values.harbor.auth.password }}
{{- $harborHost := $baseUrl | trimPrefix "https://" | trimPrefix "http://" }}
      - |
        apiVersion: v1alpha1
        kind: RegistryAuthConfig
        name: {{ $harborHost }}
        username: {{ .Values.harbor.auth.username | quote }}
        password: {{ .Values.harbor.auth.password | quote }}
{{- end }}
      - |
        machine:
          sysctls:
            net.ipv6.conf.all.accept_ra: "2"
            net.ipv6.conf.default.accept_ra: "2"
            net.ipv6.conf.all.forwarding: "1"
            net.ipv6.conf.default.forwarding: "1"
{{- range $k, $v := .Values.workers.extraSysctls }}
            {{ $k }}: {{ $v | quote }}
{{- end }}
{{- if .Values.workers.extraKernelModules }}
          kernel:
            modules:
{{- range .Values.workers.extraKernelModules }}
{{- if kindIs "string" . }}
              - name: {{ . | quote }}
{{- else }}
              - name: {{ .name | quote }}
{{- if .parameters }}
                parameters:
{{- range .parameters }}
                  - {{ . | quote }}
{{- end }}
{{- end }}
{{- end }}
{{- end }}
{{- end }}
{{- if .Values.workers.extraUdevRules }}
          udev:
            rules:
{{- range .Values.workers.extraUdevRules }}
              - {{ . | quote }}
{{- end }}
{{- end }}
{{- end -}}

{{- define "tenant-cluster.proxmoxMachineTemplateSpec" -}}
{{- $root := .root -}}
{{- $zone := .zone -}}
template:
  spec:
    allowedNodes:
      - {{ $zone }}
    templateSelector:
      matchTags:
{{- range $root.Values.templateTagsBase }}
        - {{ . | quote }}
{{- end }}
{{- range $root.Values.workers.extraTemplateTags }}
        - {{ . | quote }}
{{- end }}
        - {{ $zone | quote }}
    pool: {{ $root.Values.proxmoxPool }}
    storage: {{ $root.Values.storage }}
    full: true
{{- with $root.Values.workers.vmIDRange }}
    vmIDRange:
      start: {{ .start }}
      end: {{ .end }}
{{- end }}
    numSockets: {{ $root.Values.workers.numSockets }}
    numCores: {{ $root.Values.workers.numCores }}
    memoryMiB: {{ $root.Values.workers.memoryMiB }}
    disks:
      bootVolume:
        disk: scsi0
        sizeGb: {{ $root.Values.workers.bootDiskSizeGb }}
    metadataSettings:
      providerIDInjection: true
    checks:
      skipCloudInitStatus: true
      skipQemuGuestAgent: false
    network:
      networkDevices:
        - name: net0
          bridge: {{ $root.Values.network.bridge }}
          vlan: {{ $root.Values.network.vlan }}
          model: virtio
          mtu: {{ $root.Values.network.mtu }}
          defaultIPv4: false
          defaultIPv6: true
{{- end -}}

{{- define "tenant-cluster.talosCsrSignerContainer" -}}
- name: talos-csr-signer
  image: {{ .Values.talos.csrSignerImage }}
  imagePullPolicy: IfNotPresent
  ports:
    - name: grpc
      containerPort: 50001
      protocol: TCP
  env:
    - name: TALOS_TOKEN
      valueFrom:
        secretKeyRef:
          name: {{ .Values.clusterName }}-talos-secrets
          key: token
  securityContext:
{{ include "tenant-cluster.containerSecurityContext" . | indent 4 }}
  resources:
    requests:
      cpu: 10m
      memory: 32Mi
    limits:
      memory: 128Mi
  volumeMounts:
    - name: talos-ca
      mountPath: /etc/talos-ca
      readOnly: true
    - name: talos-server-crt
      mountPath: /etc/talos-server-crt
      readOnly: true
{{- end -}}

{{- define "tenant-cluster.talosCsrSignerVolumes" -}}
- name: talos-ca
  secret:
    secretName: {{ .Values.clusterName }}-talos-ca
- name: talos-server-crt
  secret:
    secretName: {{ .Values.clusterName }}-talos-csr-signer-tls
{{- end -}}

{{- define "tenant-cluster.deploymentSpread" -}}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: topology.kubernetes.io/zone
    whenUnsatisfiable: DoNotSchedule
    matchLabelKeys:
      - pod-template-hash
    labelSelector:
      matchLabels:
        kamaji.clastix.io/name: {{ .Values.clusterName }}
# Prefer spreading tenant control planes across HCP nodes across namespaces.
affinity:
  podAntiAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        podAffinityTerm:
          topologyKey: kubernetes.io/hostname
          namespaceSelector: {}
          labelSelector:
            matchLabels:
              kamaji.clastix.io/component: deployment
{{- end -}}
