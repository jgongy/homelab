resource "opnsense_firewall_filter" "network_routing_to_gateway_bgp" {
  enabled     = true
  sequence    = 850
  description = "Network Routing Nodes to Gateway (BGP)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.interface_ips.haproxy
      port = "179"
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_gateway_bfd" {
  enabled     = true
  sequence    = 851
  description = "Network Routing Nodes to Gateway (BFD)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.interface_ips.haproxy
      port = "3784"
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_gateway_ntp" {
  enabled     = true
  sequence    = 852
  description = "Network Routing Nodes to Gateway (NTP)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.interface_ips.haproxy
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_gateway_icmp" {
  enabled     = true
  sequence    = 853
  description = "Network Routing Nodes to Gateway (ICMPv4)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net = var.interface_ips.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_gateway_icmp6" {
  enabled     = true
  sequence    = 854
  description = "Network Routing Nodes to Gateway (ICMPv6)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net = var.interface_ips.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_openbao" {
  enabled     = true
  sequence    = 860
  description = "HAProxy Network to OpenBao Cluster (HTTPS API)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.openbao
      port = "8200"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_openbao_mtls" {
  enabled     = true
  sequence    = 861
  description = "HAProxy Network to OpenBao Cluster (mTLS)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.openbao
      port = "8202"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_openbao_operator" {
  enabled     = true
  sequence    = 862
  description = "HAProxy Network to OpenBao Operator (HTTPS API)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.openbao_operator
      port = "8200"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_omni_api" {
  enabled     = true
  sequence    = 863
  description = "HAProxy Network to Omni (HTTPS API/UI)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.omni
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_omni_kube_proxy" {
  enabled     = true
  sequence    = 864
  description = "HAProxy Network to Omni (Kubernetes Proxy)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.omni
      port = "8100"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_proxmox" {
  enabled     = true
  sequence    = 865
  description = "HAProxy Network to Proxmox Cluster."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.proxmox
      port = "8006"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_technitium" {
  enabled     = true
  sequence    = 866
  description = "HAProxy Network to Technitium DNS HTTPS UI."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.technitium
      port = "53443"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_certmate" {
  enabled     = true
  sequence    = 867
  description = "HAProxy Network to CertMate HTTPS."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net  = var.aliases.certmate
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_internet_ipv4" {
  enabled     = true
  sequence    = 880
  description = "Network Routing (HAProxy and Jool NAT64) to Internet (IPv4 TCP/UDP)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_internet_icmp" {
  enabled     = true
  sequence    = 880
  description = "Network Routing (HAProxy and Jool NAT64) to Internet (ICMPv4)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_internet_ipv6" {
  enabled     = true
  sequence    = 881
  description = "Network Routing (HAProxy and Jool NAT64) to Internet (IPv6 TCP/UDP)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "network_routing_to_internet_icmp6" {
  enabled     = true
  sequence    = 881
  description = "Network Routing (HAProxy and Jool NAT64) to Internet (ICMPv6)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
