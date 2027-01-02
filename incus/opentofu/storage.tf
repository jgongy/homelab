# Clustered secondary ZFS storage pool backed by the IncusOS TPM2-encrypted
# `media/incus` dataset on each compute member's secondary 1 TB SATA SSD.
resource "incus_storage_pool" "media_node" {
  for_each = toset(local.ovn_clusters["compute"].members)

  remote = "compute"
  target = each.key
  name   = "media"
  driver = "zfs"

  config = {
    "source" = "media/incus"
  }
}

resource "incus_storage_pool" "media" {
  depends_on = [incus_storage_pool.media_node]

  remote      = "compute"
  name        = "media"
  driver      = "zfs"
  description = "Secondary TPM2-encrypted ZFS media storage pool across compute members."
}
