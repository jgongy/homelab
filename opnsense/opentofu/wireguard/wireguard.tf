locals {
  # Map of road-warrior peer name to tunnel host offset (10.0.30.<id>/32 and fd0d:5283:9200:3000::<id>/128).
  # Each entry expects <name>_public_key and <name>_psk in OpenBao at infra/opnsense/wireguard.
  wireguard_peers = {
    macbook = 2
  }

  # Map of kube-oci worker key to tunnel host offset (fd0d:5283:9200:3001::<id>/128).
  # Each entry expects kube_oci_worker_<key>_public_key, _psk, and _endpoint in infra/opnsense/wireguard.
  kube_oci_workers = {
    "00" = 10
    "01" = 11
  }
}

resource "opnsense_wireguard_settings" "settings" {
  enabled = true
}

resource "opnsense_wireguard_client" "peers" {
  for_each = local.wireguard_peers

  enabled        = true
  name           = each.key
  public_key     = data.vault_kv_secret_v2.opnsense_wireguard.data["${each.key}_public_key"]
  psk            = data.vault_kv_secret_v2.opnsense_wireguard.data["${each.key}_psk"]
  tunnel_address = ["10.0.30.${each.value}/32", "fd0d:5283:9200:3000::${each.value}/128"]
}

resource "opnsense_wireguard_server" "road_warrior" {
  enabled = true
  name    = "road-warrior"
  port    = 51820
  # Use 1280 (RFC 8200 IPv6 minimum, matching Tailscale) to prevent PMTUD
  # blackholes on reduced-MTU cellular and 464XLAT uplinks (1340B IPv4 / 1360B IPv6 outer).
  mtu            = 1280
  tunnel_address = ["10.0.30.1/24", "fd0d:5283:9200:3000::1/64"]
  dns            = ["fd0d:5283:9200:53::53", "10.16.0.53"]
  public_key     = data.vault_kv_secret_v2.opnsense_wireguard.data["server_public_key"]
  private_key    = data.vault_kv_secret_v2.opnsense_wireguard.data["server_private_key"]
  peers          = [for peer in opnsense_wireguard_client.peers : peer.id]

  depends_on = [opnsense_wireguard_settings.settings]
}

resource "opnsense_wireguard_client" "kube_oci_workers" {
  for_each = local.kube_oci_workers

  enabled        = true
  name           = "kube-oci-worker-${each.key}"
  public_key     = data.vault_kv_secret_v2.opnsense_wireguard.data["kube_oci_worker_${each.key}_public_key"]
  psk            = data.vault_kv_secret_v2.opnsense_wireguard.data["kube_oci_worker_${each.key}_psk"]
  tunnel_address = ["fd0d:5283:9200:3001::${each.value}/128"]
  server_address = data.vault_kv_secret_v2.opnsense_wireguard.data["kube_oci_worker_${each.key}_endpoint"]
  server_port    = 51821
  keep_alive     = 25
}

resource "opnsense_wireguard_server" "kube_oci_admin" {
  enabled        = true
  name           = "kube-oci-admin"
  port           = 51821
  mtu            = 1280
  tunnel_address = ["fd0d:5283:9200:3001::1/64"]
  public_key     = data.vault_kv_secret_v2.opnsense_wireguard.data["kube_oci_server_public_key"]
  private_key    = data.vault_kv_secret_v2.opnsense_wireguard.data["kube_oci_server_private_key"]
  peers          = [for peer in opnsense_wireguard_client.kube_oci_workers : peer.id]

  depends_on = [opnsense_wireguard_settings.settings]
}
