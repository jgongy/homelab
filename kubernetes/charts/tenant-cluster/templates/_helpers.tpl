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
