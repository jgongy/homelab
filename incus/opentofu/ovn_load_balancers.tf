locals {
  openbao_lb_backends = {
    "openbao-00" = "fd0d:5283:9200:a100::10"
    "openbao-01" = "fd0d:5283:9200:a100::11"
    "openbao-02" = "fd0d:5283:9200:a100::12"
  }
}

resource "incus_network_lb" "openbao_tls" {
  remote         = "compute"
  network        = incus_network.infrastructure["compute"].name
  listen_address = "fd0d:5283:9200:80::10"
  description    = "OpenBao cluster TLS API load balancer VIP."

  dynamic "backend" {
    for_each = local.openbao_lb_backends

    content {
      name           = backend.key
      target_address = backend.value
      target_port    = "8200"
    }
  }

  port {
    listen_port    = "443"
    protocol       = "tcp"
    target_backend = keys(local.openbao_lb_backends)
  }
}

resource "incus_network_lb" "openbao_mtls" {
  remote         = "compute"
  network        = incus_network.infrastructure["compute"].name
  listen_address = "fd0d:5283:9200:80::11"
  description    = "OpenBao cluster mTLS API load balancer VIP."

  dynamic "backend" {
    for_each = local.openbao_lb_backends

    content {
      name           = backend.key
      target_address = backend.value
      target_port    = "8202"
    }
  }

  port {
    listen_port    = "443"
    protocol       = "tcp"
    target_backend = keys(local.openbao_lb_backends)
  }
}
