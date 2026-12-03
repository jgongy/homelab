# System health, status, and UI metadata.
path "sys/health" { capabilities = ["read"] }
path "sys/seal-status" { capabilities = ["read"] }
path "sys/leader" { capabilities = ["read"] }
path "sys/ha-status" { capabilities = ["read"] }
path "sys/host-info" { capabilities = ["read"] }
path "sys/metrics" { capabilities = ["read"] }
path "sys/internal/ui/mounts*" { capabilities = ["read"] }
path "sys/capabilities*" { capabilities = ["create", "update"] }
path "sys/step-down" { capabilities = ["update", "sudo"] }

# Policies, auth methods, mounts, audit, leases, quotas, and Raft.
path "sys/policies/acl" { capabilities = ["list"] }
path "sys/policies/acl/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "sys/auth" { capabilities = ["read"] }
path "sys/auth/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/mounts" { capabilities = ["read"] }
path "sys/mounts/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/audit" { capabilities = ["read", "sudo"] }
path "sys/audit/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/audit-hash/*" { capabilities = ["create", "update"] }
path "sys/leases/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/quotas/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/storage/raft/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }

# Auth backends, tokens, and Identity/MFA.
path "auth/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "identity/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }

# Secrets engines.
path "pki-tls/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "pki-mtls/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "pki-kube/*" { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "certmate/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "kube-dmz/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "kube-internal/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "kube-platform/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "infra/*" { capabilities = ["create", "read", "update", "delete", "list"] }
path "transit/*" { capabilities = ["create", "read", "update", "delete", "list"] }

# Explicitly deny raw barrier access and root/rekey endpoints.
path "sys/raw/*" { capabilities = ["deny"] }
path "sys/generate-root/*" { capabilities = ["deny"] }
path "sys/rekey*" { capabilities = ["deny"] }
