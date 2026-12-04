locals {
  nodes = {
    "beelink-eq14-1" = {
      lan_port    = "enp1s0"
      lan_comment = "LAN Bridge, Right Port"
      mgmt_cidr   = "10.0.1.201/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::201/64"
    }
    "beelink-eq14-2" = {
      lan_port    = "enp1s0"
      lan_comment = "LAN Bridge, Right Port"
      mgmt_cidr   = "10.0.1.202/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::202/64"
    }
    "hp-envy" = {
      lan_port    = "enxa0cec8b8cdd4"
      lan_comment = null
      mgmt_cidr   = "10.0.1.206/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::206/64"
    }
    "hp-prodesk-600-1" = {
      lan_port    = "eno1"
      lan_comment = null
      mgmt_cidr   = "10.0.1.203/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::203/64"
    }
    "hp-prodesk-600-2" = {
      lan_port    = "eno1"
      lan_comment = null
      mgmt_cidr   = "10.0.1.204/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::204/64"
    }
    "hp-prodesk-600-3" = {
      lan_port    = "eno1"
      lan_comment = null
      mgmt_cidr   = "10.0.1.205/23"
      mgmt_cidr6  = "fd0d:5283:9200:1000::205/64"
    }
  }

  wan_nodes = {
    "beelink-eq14-1" = {
      wan_port    = "enp2s0"
      wan_comment = "WAN Bridge, Left Port"
    }
    "beelink-eq14-2" = {
      wan_port    = "enp2s0"
      wan_comment = "WAN Bridge, Left Port"
    }
  }
}
