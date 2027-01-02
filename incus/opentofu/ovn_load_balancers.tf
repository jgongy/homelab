locals {
  openbao_lb_backends = {
    "openbao-00" = "fd0d:5283:9200:a100::10"
    "openbao-01" = "fd0d:5283:9200:a100::11"
    "openbao-02" = "fd0d:5283:9200:a100::12"
  }

  openbao_lbs = {
    tls = {
      listen_address = "fd0d:5283:9200:80::10"
      target_port    = "8200"
      description    = "OpenBao cluster TLS API load balancer VIP."
    }
    mtls = {
      listen_address = "fd0d:5283:9200:80::11"
      target_port    = "8202"
      description    = "OpenBao cluster mTLS API load balancer VIP."
    }
  }
}

moved {
  from = incus_network_lb.openbao_tls
  to   = incus_network_lb.openbao["tls"]
}

moved {
  from = incus_network_lb.openbao_mtls
  to   = incus_network_lb.openbao["mtls"]
}

resource "incus_network_lb" "openbao" {
  for_each = local.openbao_lbs

  remote         = "compute"
  network        = incus_network.infrastructure["compute"].name
  listen_address = each.value.listen_address
  description    = each.value.description

  dynamic "backend" {
    for_each = local.openbao_lb_backends

    content {
      name           = backend.key
      target_address = backend.value
      target_port    = each.value.target_port
    }
  }

  port {
    listen_port    = "443"
    protocol       = "tcp"
    target_backend = keys(local.openbao_lb_backends)
  }
}
