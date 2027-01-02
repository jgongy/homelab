#!/usr/bin/env python3
"""Unit and JSON Schema tests for kubernetes/charts/app."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

CHART_DIR = Path(__file__).resolve().parents[1] / "charts" / "app"


def render_chart(values: dict, release: str = "demo", namespace: str = "apps") -> list[dict]:
    """Render kubernetes/charts/app via helm template with a temporary values file."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as tf:
        yaml.safe_dump(values, tf, sort_keys=False)
        val_path = Path(tf.name)
    try:
        proc = subprocess.run(
            ["helm", "template", release, str(CHART_DIR), "--namespace", namespace, "-f", str(val_path)],
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
        return [doc for doc in yaml.safe_load_all(proc.stdout) if isinstance(doc, dict)]
    finally:
        val_path.unlink(missing_ok=True)


def by_kind(docs: list[dict], kind: str) -> dict:
    """Return the first rendered manifest matching kind."""
    for doc in docs:
        if doc.get("kind") == kind:
            return doc
    raise AssertionError(f"Expected manifest kind {kind}, found {[d.get('kind') for d in docs]}")


class AppChartTests(unittest.TestCase):
    def test_helm_lint_default_chart(self) -> None:
        proc = subprocess.run(["helm", "lint", str(CHART_DIR)], text=True, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)

    def test_minimal_deployment_defaults(self) -> None:
        docs = render_chart(
            {
                "containers": {
                    "web": {
                        "image": {"repository": "ghcr.io/example/web", "tag": "v1.2.3"},
                        "ports": [{"name": "http", "containerPort": 8080}],
                        "resources": {"requests": {"cpu": "10m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}},
                    }
                },
                "service": {"ports": {"http": {"port": 8080, "targetPort": "http"}}},
            }
        )
        dep = by_kind(docs, "Deployment")
        self.assertEqual(dep["spec"]["strategy"], {"type": "RollingUpdate"})
        pod_spec = dep["spec"]["template"]["spec"]
        self.assertFalse(pod_spec["automountServiceAccountToken"])
        self.assertEqual(
            pod_spec["securityContext"],
            {
                "runAsNonRoot": True,
                "runAsUser": 65532,
                "runAsGroup": 65532,
                "fsGroup": 65532,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
        )
        c = pod_spec["containers"][0]
        self.assertEqual(c["image"], "ghcr.io/example/web:v1.2.3")
        self.assertEqual(
            c["securityContext"],
            {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}},
        )
        self.assertIn({"name": "tmp", "mountPath": "/tmp"}, c["volumeMounts"])
        self.assertIn({"name": "tmp", "emptyDir": {}}, pod_spec["volumes"])

        svc = by_kind(docs, "Service")
        self.assertEqual(svc["spec"]["ipFamilyPolicy"], "SingleStack")
        self.assertEqual(svc["spec"]["ipFamilies"], ["IPv6"])

    def test_stateful_rwo_homelab_ca_reloader_and_profile(self) -> None:
        docs = render_chart(
            {
                "reloader": {"secrets": ["app-secret"]},
                "homelabCA": {"enabled": True},
                "rightsizing": {
                    "enabled": True,
                    "profile": {
                        "window": "30d",
                        "metric": "rss",
                        "stat": "max",
                        "useVpa": False,
                        "minDownsizeDays": 21,
                    },
                },
                "persistence": {
                    "data": {
                        "size": "5Gi",
                        "storageClassName": "proxmox-zfs",
                        "mountPath": "/var/lib/app",
                    }
                },
                "containers": {
                    "app": {
                        "image": {
                            "repository": "harbor.platform.kube.internal.jackie.gg/artifacts/app",
                            "digest": "sha256:" + ("a" * 64),
                        },
                        "env": {
                            "PLAIN": "ok",
                            "SECRET": {"secretKeyRef": {"name": "app-secret", "key": "token"}},
                        },
                        "resources": {"requests": {"memory": "96Mi"}, "limits": {"memory": "256Mi"}},
                    }
                },
            }
        )
        dep = by_kind(docs, "Deployment")
        self.assertEqual(dep["spec"]["strategy"], {"type": "Recreate"})
        anns = dep["metadata"]["annotations"]
        self.assertEqual(anns["secret.reloader.stakater.com/reload"], "app-secret")
        self.assertEqual(anns["configmap.reloader.stakater.com/reload"], "homelab-root-ca")
        self.assertEqual(
            anns["rightsizing.homelab/profile"],
            "window=30d,metric=rss,stat=max,use_vpa=false,min_downsize_days=21",
        )
        c = dep["spec"]["template"]["spec"]["containers"][0]
        self.assertIn({"name": "SSL_CERT_DIR", "value": "/etc/ssl/homelab-ca"}, c["env"])
        self.assertIn({"name": "data", "mountPath": "/var/lib/app"}, c["volumeMounts"])
        self.assertIn({"name": "homelab-ca", "mountPath": "/etc/ssl/homelab-ca", "readOnly": True}, c["volumeMounts"])

        pvc = by_kind(docs, "PersistentVolumeClaim")
        self.assertEqual(pvc["metadata"]["name"], "demo-data")
        self.assertEqual(pvc["metadata"]["annotations"]["helm.sh/resource-policy"], "keep")
        self.assertEqual(pvc["metadata"]["annotations"]["argocd.argoproj.io/sync-options"], "Prune=false")

    def test_statefulset_dualstack_servicescrape_httproute_and_l7dns(self) -> None:
        docs = render_chart(
            {
                "kind": "StatefulSet",
                "replicas": 2,
                "serviceAccount": {"create": True},
                "initContainers": [
                    {
                        "name": "init-cfg",
                        "image": {"repository": "docker.io/library/busybox", "tag": "1.37"},
                        "command": ["/bin/sh", "-c", "true"],
                        "env": [{"name": "CFG", "value": "1"}],
                    }
                ],
                "containers": {
                    "server": {
                        "image": {"repository": "ghcr.io/example/server", "tag": "v2.0.0"},
                        "resources": {"requests": {"cpu": "20m", "memory": "128Mi"}},
                    }
                },
                "persistence": {
                    "data": {
                        "size": "10Gi",
                        "storageClassName": "proxmox-zfs",
                        "mountPath": "/data",
                    }
                },
                "service": {
                    "ipFamilyPolicy": "PreferDualStack",
                    "ipFamilies": ["IPv6", "IPv4"],
                    "ports": {
                        "grpc": {"port": 9002, "targetPort": "grpc", "appProtocol": "kubernetes.io/h2c"},
                        "http": {"port": 8080, "targetPort": "http"},
                        "metrics": {"port": 9090, "targetPort": "metrics"},
                    },
                },
                "httpRoute": {
                    "enabled": True,
                    "hostnames": ["demo.example.gg"],
                    "servicePort": 8080,
                },
                "serviceScrape": {"enabled": True, "port": "metrics", "path": "/metrics"},
                "podDisruptionBudget": {"enabled": True, "maxUnavailable": 1},
                "networkPolicy": {
                    "enabled": True,
                    "l7Dns": True,
                    "allowHostIngress": True,
                },
            }
        )
        by_kind(docs, "ServiceAccount")
        sts = by_kind(docs, "StatefulSet")
        self.assertEqual(sts["spec"]["serviceName"], "demo")
        self.assertEqual(len(sts["spec"]["volumeClaimTemplates"]), 1)
        self.assertEqual(sts["spec"]["template"]["metadata"]["labels"]["network.homelab/l7-dns"], "true")
        self.assertTrue(sts["spec"]["template"]["spec"]["topologySpreadConstraints"])
        self.assertNotIn("matchLabelKeys", sts["spec"]["template"]["spec"]["topologySpreadConstraints"][0])

        svc = by_kind(docs, "Service")
        self.assertEqual(svc["spec"]["ipFamilyPolicy"], "PreferDualStack")
        ports_by_name = {p["name"]: p for p in svc["spec"]["ports"]}
        self.assertEqual(ports_by_name["grpc"]["appProtocol"], "kubernetes.io/h2c")
        self.assertNotIn("appProtocol", ports_by_name["http"])
        by_kind(docs, "HTTPRoute")
        by_kind(docs, "VMServiceScrape")
        pdb = by_kind(docs, "PodDisruptionBudget")
        self.assertEqual(pdb["spec"]["maxUnavailable"], 1)
        np = by_kind(docs, "CiliumNetworkPolicy")
        self.assertEqual(np["spec"]["ingress"][0]["fromEntities"], ["host"])
        self.assertEqual(np["spec"]["egress"][0]["toPorts"][0]["rules"]["dns"], [{"matchPattern": "*"}])

    def test_rightsizing_disabled_sets_ignore_annotation(self) -> None:
        docs = render_chart(
            {
                "rightsizing": {"enabled": False},
                "containers": {
                    "worker": {
                        "image": {"repository": "ghcr.io/example/worker", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "32Mi"}},
                    }
                },
            }
        )
        dep = by_kind(docs, "Deployment")
        self.assertEqual(dep["metadata"]["annotations"]["rightsizing.homelab/ignore"], "true")

    def test_negative_schema_validation_rules(self) -> None:
        invalid_cases = [
            (
                "cpu limit forbidden on container",
                {
                    "containers": {
                        "app": {
                            "image": {"repository": "ghcr.io/example/app", "tag": "v1.0.0"},
                            "resources": {
                                "requests": {"cpu": "10m", "memory": "64Mi"},
                                "limits": {"cpu": "100m", "memory": "128Mi"},
                            },
                        }
                    }
                },
            ),
            (
                "latest image tag forbidden",
                {
                    "containers": {
                        "app": {
                            "image": {"repository": "ghcr.io/example/app", "tag": "latest"},
                            "resources": {"requests": {"memory": "64Mi"}},
                        }
                    }
                },
            ),
            (
                "missing container memory request",
                {
                    "containers": {
                        "app": {
                            "image": {"repository": "ghcr.io/example/app", "tag": "v1.0.0"},
                            "resources": {"requests": {"cpu": "10m"}},
                        }
                    }
                },
            ),
            (
                "sidecar initContainer requires memory request",
                {
                    "initContainers": [
                        {
                            "name": "sidecar",
                            "image": {"repository": "ghcr.io/example/sidecar", "tag": "v1.0.0"},
                            "restartPolicy": "Always",
                        }
                    ],
                    "containers": {
                        "app": {
                            "image": {"repository": "ghcr.io/example/app", "tag": "v1.0.0"},
                            "resources": {"requests": {"memory": "64Mi"}},
                        }
                    },
                },
            ),
            (
                "removed allowGatewayIngress field rejected",
                {
                    "containers": {
                        "app": {
                            "image": {"repository": "ghcr.io/example/app", "tag": "v1.0.0"},
                            "resources": {"requests": {"memory": "64Mi"}},
                        }
                    },
                    "networkPolicy": {"enabled": True, "allowGatewayIngress": True},
                },
            ),
        ]
        for label, bad_values in invalid_cases:
            with self.subTest(label=label):
                with self.assertRaises(RuntimeError):
                    render_chart(bad_values)

    def test_pod_networking_sidecar_probes_extra_services_and_standalone_pvc(self) -> None:
        docs = render_chart(
            {
                "kind": "StatefulSet",
                "terminationGracePeriodSeconds": 120,
                "dnsPolicy": "None",
                "dnsConfig": {"nameservers": ["10.128.0.1"], "options": [{"name": "ndots", "value": "1"}]},
                "hostAliases": [{"ip": "fd00:10:160::27", "hostnames": ["authentik.auth.jackie.gg"]}],
                "topologySpread": {
                    "enabled": True,
                    "labelSelector": {"app.kubernetes.io/part-of": "media"},
                },
                "podSecurityContext": {
                    "runAsNonRoot": None,
                    "runAsUser": None,
                    "runAsGroup": None,
                    "fsGroup": 1000,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "initContainers": [
                    {
                        "name": "gluetun",
                        "image": {"repository": "docker.io/qmcgaw/gluetun", "tag": "v3.41.3"},
                        "restartPolicy": "Always",
                        "startupProbe": {"httpGet": {"path": "/", "port": 9999}},
                        "readinessProbe": {"httpGet": {"path": "/", "port": 9999}},
                        "livenessProbe": {"tcpSocket": {"port": 9999}},
                        "securityContext": {
                            "readOnlyRootFilesystem": False,
                            "capabilities": {"drop": ["ALL"], "add": ["NET_ADMIN"]},
                        },
                        "resources": {"requests": {"cpu": "20m", "memory": "64Mi"}, "limits": {"memory": "384Mi"}},
                    }
                ],
                "containers": {
                    "app": {
                        "image": {
                            "repository": "ghcr.io/germondai/trawl",
                            "tag": "2.0.1",
                            "digest": "sha256:" + ("b" * 64),
                        },
                        "resources": {
                            "requests": {"cpu": "100m", "memory": "384Mi"},
                            "limits": {"memory": "2Gi", "gpu.intel.com/i915": "1"},
                        },
                    }
                },
                "persistence": {
                    "data": {
                        "standalone": True,
                        "size": "20Gi",
                        "storageClassName": "oci-data",
                        "mountPath": "/data",
                    }
                },
                "service": {
                    "ipFamilyPolicy": "PreferDualStack",
                    "ipFamilies": None,
                    "clusterIP": "fd00:10:160::99",
                    "ports": {"metrics": {"port": 9090, "targetPort": "metrics"}},
                },
                "extraServices": {
                    "palworld-games": {
                        "type": "NodePort",
                        "externalTrafficPolicy": "Local",
                        "ipFamilyPolicy": "SingleStack",
                        "ipFamilies": ["IPv4"],
                        "labels": {"app.kubernetes.io/component": "games"},
                        "ports": {
                            "game": {"port": 8211, "targetPort": "game", "nodePort": 30211, "protocol": "UDP"}
                        },
                    }
                },
            },
            release="palworld",
            namespace="palworld",
        )
        sts = by_kind(docs, "StatefulSet")
        self.assertNotIn("volumeClaimTemplates", sts["spec"])
        pod_spec = sts["spec"]["template"]["spec"]
        self.assertEqual(pod_spec["terminationGracePeriodSeconds"], 120)
        self.assertEqual(pod_spec["dnsPolicy"], "None")
        self.assertEqual(pod_spec["dnsConfig"]["nameservers"], ["10.128.0.1"])
        self.assertEqual(pod_spec["hostAliases"][0]["ip"], "fd00:10:160::27")
        self.assertEqual(pod_spec["securityContext"], {"fsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}})
        self.assertEqual(
            pod_spec["topologySpreadConstraints"][0]["labelSelector"]["matchLabels"],
            {"app.kubernetes.io/part-of": "media"},
        )
        self.assertNotIn("matchLabelKeys", pod_spec["topologySpreadConstraints"][0])
        self.assertEqual(
            pod_spec["initContainers"][0]["securityContext"],
            {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": False, "capabilities": {"drop": ["ALL"], "add": ["NET_ADMIN"]}},
        )
        self.assertIn("startupProbe", pod_spec["initContainers"][0])
        self.assertEqual(
            pod_spec["containers"][0]["image"],
            f"ghcr.io/germondai/trawl:2.0.1@sha256:{'b' * 64}",
        )
        self.assertEqual(pod_spec["containers"][0]["resources"]["limits"]["gpu.intel.com/i915"], "1")
        self.assertIn({"name": "data", "persistentVolumeClaim": {"claimName": "palworld-data"}}, pod_spec["volumes"])

        pvc = by_kind(docs, "PersistentVolumeClaim")
        self.assertEqual(pvc["metadata"]["name"], "palworld-data")
        self.assertEqual(pvc["metadata"]["annotations"]["argocd.argoproj.io/sync-options"], "Prune=false")

        svcs = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Service"}
        self.assertEqual(set(svcs), {"palworld", "palworld-games"})
        self.assertNotIn("ipFamilies", svcs["palworld"]["spec"])
        self.assertEqual(svcs["palworld"]["spec"]["clusterIP"], "fd00:10:160::99")
        self.assertEqual(svcs["palworld-games"]["spec"]["type"], "NodePort")
        self.assertEqual(svcs["palworld-games"]["spec"]["externalTrafficPolicy"], "Local")
        self.assertEqual(svcs["palworld-games"]["spec"]["ports"][0]["nodePort"], 30211)
        self.assertEqual(svcs["palworld-games"]["metadata"]["labels"]["app.kubernetes.io/component"], "games")

    def test_statefulset_existing_claim_attaches_volume(self) -> None:
        docs = render_chart(
            {
                "kind": "StatefulSet",
                "containers": {
                    "db": {
                        "image": {"repository": "ghcr.io/example/db", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                },
                "persistence": {
                    "data": {"existingClaim": "preexisting-data", "mountPath": "/data"},
                },
            }
        )
        sts = by_kind(docs, "StatefulSet")
        self.assertNotIn("volumeClaimTemplates", sts["spec"])
        self.assertIn({"name": "data", "persistentVolumeClaim": {"claimName": "preexisting-data"}}, sts["spec"]["template"]["spec"]["volumes"])
        self.assertFalse([d for d in docs if d.get("kind") == "PersistentVolumeClaim"])

    def test_envoy_gateway_network_policy_selectors_and_ports(self) -> None:
        docs_default = render_chart(
            {
                "containers": {
                    "web": {
                        "image": {"repository": "ghcr.io/example/web", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                },
                "service": {"ports": {"http": {"port": 8080, "targetPort": 8080}}},
                "networkPolicy": {
                    "enabled": True,
                    "allowHostIngress": True,
                    "envoyGateway": {"enabled": True},
                },
            }
        )
        np_default = by_kind(docs_default, "CiliumNetworkPolicy")
        self.assertEqual(
            np_default["spec"]["ingress"],
            [
                {
                    "fromEntities": ["host"],
                    "toPorts": [{"ports": [{"port": "8080", "protocol": "TCP"}]}],
                },
                {
                    "fromEndpoints": [
                        {
                            "matchLabels": {
                                "k8s:io.kubernetes.pod.namespace": "envoy-gateway-system",
                                "gateway.envoyproxy.io/owning-gateway-namespace": "gateway-system",
                                "gateway.envoyproxy.io/owning-gateway-name": "internal",
                            }
                        }
                    ],
                    "toPorts": [{"ports": [{"port": "8080", "protocol": "TCP"}]}],
                },
            ],
        )

        docs_custom = render_chart(
            {
                "containers": {
                    "api": {
                        "image": {"repository": "ghcr.io/example/api", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                },
                "service": {
                    "ports": {
                        "api": {"port": 24817, "targetPort": 24817},
                        "content": {"port": 24816, "targetPort": 24816},
                    }
                },
                "networkPolicy": {
                    "enabled": True,
                    "envoyGateway": {
                        "enabled": True,
                        "gatewayName": "tenant-internal-api",
                        "gatewayNamespace": "custom-gw",
                    },
                    "ingressPorts": [{"port": "24816", "protocol": "TCP"}],
                },
            }
        )
        np_custom = by_kind(docs_custom, "CiliumNetworkPolicy")
        self.assertEqual(
            np_custom["spec"]["ingress"],
            [
                {
                    "fromEndpoints": [
                        {
                            "matchLabels": {
                                "k8s:io.kubernetes.pod.namespace": "envoy-gateway-system",
                                "gateway.envoyproxy.io/owning-gateway-namespace": "custom-gw",
                                "gateway.envoyproxy.io/owning-gateway-name": "tenant-internal-api",
                            }
                        }
                    ],
                    "toPorts": [{"ports": [{"port": "24816", "protocol": "TCP"}]}],
                }
            ],
        )

    def test_custom_selector_labels_propagate_and_deduplicate_common_labels(self) -> None:
        docs_default = render_chart(
            {
                "containers": {
                    "app": {
                        "image": {"repository": "ghcr.io/example/app", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                }
            },
            release="default-app",
        )
        dep_default = by_kind(docs_default, "Deployment")
        self.assertEqual(dep_default["spec"]["selector"]["matchLabels"], {"app.kubernetes.io/name": "default-app"})

        docs = render_chart(
            {
                "selectorLabels": {
                    "app.kubernetes.io/name": "authentik",
                    "app.kubernetes.io/component": "server",
                },
                "commonLabels": {
                    "app.kubernetes.io/name": "ignored-override",
                    "app.kubernetes.io/part-of": "authentik",
                },
                "containers": {
                    "server": {
                        "image": {"repository": "ghcr.io/goauthentik/server", "tag": "2026.11.1"},
                        "ports": [{"name": "http", "containerPort": 9000, "protocol": "TCP"}],
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                },
                "service": {"ports": {"http": {"port": 9000, "targetPort": "http", "protocol": "TCP"}}},
                "httpRoute": {
                    "enabled": True,
                    "hostnames": ["authentik.internal.example"],
                    "servicePort": 9000,
                },
                "networkPolicy": {"enabled": True, "envoyGateway": {"enabled": True}},
            },
            release="authentik-server",
        )

        expected_selector = {
            "app.kubernetes.io/component": "server",
            "app.kubernetes.io/name": "authentik",
        }
        expected_labels = {
            "app.kubernetes.io/component": "server",
            "app.kubernetes.io/name": "authentik",
            "app.kubernetes.io/part-of": "authentik",
        }

        dep = by_kind(docs, "Deployment")
        svc = by_kind(docs, "Service")
        cnp = by_kind(docs, "CiliumNetworkPolicy")
        route = by_kind(docs, "HTTPRoute")

        self.assertEqual(dep["metadata"]["name"], "authentik-server")
        self.assertEqual(svc["metadata"]["name"], "authentik-server")
        self.assertEqual(cnp["metadata"]["name"], "authentik-server")
        self.assertEqual(route["metadata"]["name"], "authentik-server")

        self.assertEqual(dep["metadata"]["labels"], expected_labels)
        self.assertEqual(dep["spec"]["selector"]["matchLabels"], expected_selector)
        self.assertEqual(dep["spec"]["template"]["metadata"]["labels"], expected_labels)
        self.assertEqual(svc["metadata"]["labels"], expected_labels)
        self.assertEqual(svc["spec"]["selector"], expected_selector)
        self.assertEqual(cnp["metadata"]["labels"], expected_labels)
        self.assertEqual(cnp["spec"]["endpointSelector"]["matchLabels"], expected_selector)
        self.assertEqual(route["metadata"]["labels"], expected_labels)

    def test_istio_authorization_policy_gateways_principals_and_rules(self) -> None:
        docs = render_chart(
            {
                "containers": {
                    "web": {
                        "image": {"repository": "ghcr.io/example/web", "tag": "v1.0.0"},
                        "resources": {"requests": {"memory": "64Mi"}},
                    }
                },
                "service": {
                    "ports": {
                        "http": {"port": 8080, "targetPort": 8080},
                        "metrics": {"port": 9090, "targetPort": 9090},
                    }
                },
                "authorizationPolicy": {
                    "enabled": True,
                    "allowGateways": ["envoy-internal"],
                    "principals": ["homelab.local/ns/monitoring/sa/gatus"],
                    "ports": ["8080"],
                    "rules": [
                        {
                            "from": [{"source": {"principals": ["homelab.local/ns/monitoring/sa/vmagent"]}}],
                            "to": [{"operation": {"ports": ["9090"]}}],
                        }
                    ],
                },
            }
        )
        ap = by_kind(docs, "AuthorizationPolicy")
        self.assertEqual(ap["apiVersion"], "security.istio.io/v1")
        self.assertEqual(ap["spec"]["action"], "ALLOW")
        self.assertEqual(ap["spec"]["selector"]["matchLabels"], {"app.kubernetes.io/name": "demo"})
        self.assertEqual(
            ap["spec"]["rules"],
            [
                {
                    "from": [
                        {
                            "source": {
                                "principals": [
                                    "homelab.local/ns/envoy-gateway-system/sa/envoy-internal",
                                    "homelab.local/ns/monitoring/sa/gatus",
                                ]
                            }
                        }
                    ],
                    "to": [{"operation": {"ports": ["8080"]}}],
                },
                {
                    "from": [{"source": {"principals": ["homelab.local/ns/monitoring/sa/vmagent"]}}],
                    "to": [{"operation": {"ports": ["9090"]}}],
                },
            ],
        )


if __name__ == "__main__":
    unittest.main()
