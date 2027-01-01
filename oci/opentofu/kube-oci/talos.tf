data "vault_kv_secret_v2" "kamaji_oci_tailscale" {
  mount = "infra"
  name  = "kubernetes/kube-platform/kamaji-oci-tailscale"
}

data "vault_kv_secret_v2" "kube_oci_tailscale" {
  mount = "infra"
  name  = "kubernetes/kube-oci/tailscale"
}

data "vault_kv_secret_v2" "kube_oci_wireguard" {
  mount = "infra"
  name  = "kubernetes/kube-oci/wireguard"
}

data "vault_kv_secret_v2" "talos_secrets" {
  mount = "infra"
  name  = "kubernetes/kube-oci/talos-bootstrap/talos-secrets"
}

data "vault_kv_secret_v2" "k8s_ca" {
  mount = "infra"
  name  = "kubernetes/kube-oci/talos-bootstrap/k8s-ca"
}

data "vault_kv_secret_v2" "talos_ca" {
  mount = "infra"
  name  = "kubernetes/kube-oci/talos-bootstrap/talos-ca"
}

data "vault_kv_secret_v2" "zot_pull" {
  mount = "infra"
  name  = "kubernetes/kube-oci/talos-bootstrap/zot-pull"
}

locals {
  worker_bootstrap = {
    "00" = {
      auth_key       = data.vault_kv_secret_v2.kube_oci_tailscale.data["worker_00_auth_key"]
      wg_host_offset = "10"
      wg_private_key = data.vault_kv_secret_v2.kube_oci_wireguard.data["worker_00_private_key"]
      wg_psk         = data.vault_kv_secret_v2.kube_oci_wireguard.data["worker_00_psk"]
      has_data_disk  = true
      node_labels    = { "storage.homelab/oci-data" = "true" }
    }
    "01" = {
      auth_key       = data.vault_kv_secret_v2.kube_oci_tailscale.data["worker_01_auth_key"]
      wg_host_offset = "11"
      wg_private_key = data.vault_kv_secret_v2.kube_oci_wireguard.data["worker_01_private_key"]
      wg_psk         = data.vault_kv_secret_v2.kube_oci_wireguard.data["worker_01_psk"]
      has_data_disk  = false
      node_labels    = {}
    }
  }

  kamaji_api_endpoint    = "https://[${data.vault_kv_secret_v2.kamaji_oci_tailscale.data["tailscale_ipv6"]}]:6443"
  bootstrap_token        = "${data.vault_kv_secret_v2.talos_secrets.data["bootstrap_token_id"]}.${data.vault_kv_secret_v2.talos_secrets.data["bootstrap_token_secret"]}"
  talos_ca_crt_b64       = base64encode("${trimspace(data.vault_kv_secret_v2.talos_ca.data["tls.crt"])}\n")
  k8s_ca_crt_pem         = "${trimspace(data.vault_kv_secret_v2.k8s_ca.data["tls.crt"])}\n"
  zot_registry_host      = "zot.dmz.tenants.platform.kube.internal.jackie.gg"
  oci_zot_tailscale_ipv6 = try(trimspace(data.vault_kv_secret_v2.kamaji_oci_tailscale.data["oci_zot_tailscale_ipv6"]), "")
  homelab_root_ca_pem    = "${trimspace(file("${path.module}/../../../ca-cert/root/ca.crt"))}\n"

  talos_worker_docs = {
    for key, w in local.worker_bootstrap : key => concat(
      [
        {
          version = "v1alpha1"
          debug   = false
          persist = true
          machine = {
            type  = "worker"
            token = data.vault_kv_secret_v2.talos_secrets.data["token"]
            ca = {
              crt = local.talos_ca_crt_b64
              key = ""
            }
            certSANs = ["worker-${key}.kube-oci.talos.internal.jackie.gg"]
            sysctls = {
              "net.ipv6.conf.all.accept_ra"      = "2"
              "net.ipv6.conf.all.forwarding"     = "1"
              "net.ipv6.conf.default.accept_ra"  = "2"
              "net.ipv6.conf.default.forwarding" = "1"
              "user.max_user_namespaces"         = "11255"
            }
            features = {
              diskQuotaSupport = true
            }
          }
          cluster = {
            token = local.bootstrap_token
          }
        },
        {
          apiVersion    = "v1alpha1"
          kind          = "DiscoveryIdentityConfig"
          clusterID     = data.vault_kv_secret_v2.talos_secrets.data["cluster_id"]
          clusterSecret = data.vault_kv_secret_v2.talos_secrets.data["cluster_secret"]
        },
        {
          apiVersion = "v1alpha1"
          kind       = "ResolverConfig"
          hostDNS = {
            enabled              = true
            forwardKubeDNSToHost = true
          }
        },
        {
          apiVersion = "v1alpha1"
          kind       = "VolumeConfig"
          name       = "EPHEMERAL"
          mount = {
            secure = true
          }
        },
        {
          apiVersion = "v1alpha1"
          kind       = "FilesystemTrimConfig"
          interval   = "168h0m0s"
        },
        {
          # TODO: Re-enable workloadIsolation once upstream Tetragon supports nested PID namespaces.
          apiVersion        = "v1alpha1"
          kind              = "SecurityProfileConfig"
          workloadIsolation = false
        },
        {
          apiVersion = "v1alpha1"
          kind       = "HostnameConfig"
          auto       = "off"
          hostname   = "kube-oci-worker-${key}"
        },
        {
          apiVersion  = "v1alpha1"
          kind        = "KubeClusterConfig"
          clusterName = var.cluster_name
          endpoint    = local.kamaji_api_endpoint
        },
        merge(
          {
            apiVersion = "v1alpha1"
            kind       = "KubeNodeConfig"
            nodeIP = {
              # TODO: Secondary IPv4 node subnet gated on enable_dual_stack_ipv4; remove once IPv4 is not needed.
              validSubnets = concat(
                [oci_core_subnet.workers.ipv6cidr_block],
                var.enable_dual_stack_ipv4 ? [oci_core_subnet.workers.cidr_block] : []
              )
            }
          },
          length(w.node_labels) > 0 ? { labels = w.node_labels } : {}
        ),
        {
          apiVersion = "v1alpha1"
          kind       = "KubeletConfig"
          image      = "ghcr.io/siderolabs/kubelet:${var.kubernetes_version}"
          config     = {}
          extraArgs = {
            "rotate-server-certificates" = "true"
          }
          defaultRuntimeSeccompProfileEnabled = true
        },
        {
          apiVersion = "v1alpha1"
          kind       = "KubeNetworkConfig"
          dnsDomain  = "cluster.local"
          # TODO: Secondary IPv4 pod and service CIDRs gated on enable_dual_stack_ipv4; remove once IPv4 is not needed.
          podSubnets     = concat([var.pod_cidr], var.enable_dual_stack_ipv4 ? [var.pod_cidr_v4] : [])
          serviceSubnets = concat([var.service_cidr], var.enable_dual_stack_ipv4 ? [var.service_cidr_v4] : [])
        },
        {
          apiVersion  = "v1alpha1"
          kind        = "KubeAPIServerCAConfig"
          acceptedCAs = [local.k8s_ca_crt_pem]
        },
        {
          apiVersion = "v1alpha1"
          kind       = "KubePrismConfig"
          port       = 7445
        },
        {
          apiVersion = "v1alpha1"
          kind       = "ExtensionServiceConfig"
          name       = "tailscale"
          environment = [
            "TS_AUTHKEY=${w.auth_key}",
            "TS_AUTH_ONCE=true",
            "TS_HOSTNAME=kube-oci-worker-${key}",
            "TS_ACCEPT_DNS=false",
            "TS_EXTRA_ARGS=--advertise-tags=tag:kube-oci --snat-subnet-routes=false",
            "TS_TAILSCALED_EXTRA_ARGS=--port=41641",
          ]
        },
        {
          apiVersion = "v1alpha1"
          kind       = "WireguardConfig"
          name       = "wg-admin"
          mtu        = 1280
          privateKey = w.wg_private_key
          listenPort = 51821
          up         = true
          addresses = [
            {
              address = "fd0d:5283:9200:3001::${w.wg_host_offset}/64"
            },
          ]
          routes = [
            {
              destination = "fd0d:5283:9200:3000::/64"
            },
            {
              destination = "fd0d:5283:9200:1000::250/128"
            },
            {
              destination = "fd0d:5283:9200:1000::251/128"
            },
          ]
          peers = [
            {
              publicKey    = data.vault_kv_secret_v2.kube_oci_wireguard.data["opnsense_public_key"]
              presharedKey = w.wg_psk
              allowedIPs = [
                "fd0d:5283:9200:3001::1/128",
                "fd0d:5283:9200:3000::/64",
                "fd0d:5283:9200:1000::250/128",
                "fd0d:5283:9200:1000::251/128",
              ]
            },
          ]
        },
      ],
      var.enable_dual_stack_ipv4 ? [
        {
          # TODO: Explicit DHCPv4Config on eth0 is required because adding WireguardConfig disables Talos default auto-DHCP; remove once IPv4 is not needed.
          apiVersion  = "v1alpha1"
          kind        = "DHCPv4Config"
          name        = "eth0"
          routeMetric = 1024
        },
      ] : [],
      local.oci_zot_tailscale_ipv6 != "" ? [
        {
          apiVersion = "v1alpha1"
          kind       = "StaticHostConfig"
          name       = local.oci_zot_tailscale_ipv6
          hostnames  = [local.zot_registry_host]
        },
      ] : [],
      [
        {
          apiVersion = "v1alpha1"
          kind       = "RegistryTLSConfig"
          name       = local.zot_registry_host
          ca         = local.homelab_root_ca_pem
        },
        {
          apiVersion = "v1alpha1"
          kind       = "RegistryAuthConfig"
          name       = local.zot_registry_host
          username   = data.vault_kv_secret_v2.zot_pull.data["username"]
          password   = data.vault_kv_secret_v2.zot_pull.data["password"]
        },
      ],
      w.has_data_disk ? [
        {
          apiVersion = "v1alpha1"
          kind       = "UserVolumeConfig"
          name       = "oci-data"
          volumeType = "partition"
          provisioning = {
            diskSelector = {
              match = "!system_disk && disk.size >= 90u * GB"
            }
            minSize = "90GB"
          }
          filesystem = {
            type = "xfs"
          }
        },
      ] : []
    )
  }

  talos_worker_configs = {
    for key, docs in local.talos_worker_docs : key => join("---\n", [for doc in docs : yamlencode(doc)])
  }
}
