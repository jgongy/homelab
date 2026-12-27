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
                    "allowGatewayIngress": True,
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
        by_kind(docs, "HTTPRoute")
        by_kind(docs, "VMServiceScrape")
        pdb = by_kind(docs, "PodDisruptionBudget")
        self.assertEqual(pdb["spec"]["maxUnavailable"], 1)
        np = by_kind(docs, "CiliumNetworkPolicy")
        self.assertEqual(np["spec"]["ingress"][0]["fromEntities"], ["ingress"])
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
        ]
        for label, bad_values in invalid_cases:
            with self.subTest(label=label):
                with self.assertRaises(RuntimeError):
                    render_chart(bad_values)


if __name__ == "__main__":
    unittest.main()
