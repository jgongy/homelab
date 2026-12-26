locals {
  workers = {
    "00" = {
      ocpus          = 3
      memory_in_gbs  = 18
      boot_volume_gb = 50
    }
    "01" = {
      ocpus          = 1
      memory_in_gbs  = 6
      boot_volume_gb = 50
    }
  }
}

resource "oci_core_instance" "workers" {
  for_each = local.workers

  compartment_id      = local.compartment_ocid
  availability_domain = local.availability_domain
  display_name        = "kube-oci-worker-${each.key}"
  shape               = "VM.Standard.A1.Flex"

  shape_config {
    ocpus         = each.value.ocpus
    memory_in_gbs = each.value.memory_in_gbs
  }

  source_details {
    source_type             = "image"
    source_id               = oci_core_image.talos_arm64.id
    boot_volume_size_in_gbs = each.value.boot_volume_gb
  }

  create_vnic_details {
    subnet_id        = oci_core_subnet.workers.id
    display_name     = "kube-oci-worker-${each.key}-vnic"
    hostname_label   = "worker${each.key}"
    assign_public_ip = false
    assign_ipv6ip    = true
    nsg_ids          = [oci_core_network_security_group.workers.id]
  }

  instance_options {
    are_legacy_imds_endpoints_disabled = true
  }

  launch_options {
    firmware                = "UEFI_64"
    boot_volume_type        = "PARAVIRTUALIZED"
    network_type            = "PARAVIRTUALIZED"
    remote_data_volume_type = "PARAVIRTUALIZED"
  }

  metadata = {
    user_data = base64encode(local.talos_worker_configs[each.key])
  }

  depends_on = [
    oci_core_shape_management.talos_arm64_a1_flex,
    oci_core_compute_image_capability_schema.talos_arm64,
  ]

  lifecycle {
    # Prevent Ephemeral 1h Tailscale key refreshes, Talos image rebuilds, and out-of-band
    # ephemeral public IPv4 detachment from triggering ForceNew replacement of live workers.
    ignore_changes = [
      create_vnic_details[0].assign_public_ip,
      metadata["user_data"],
      source_details[0].source_id,
    ]
  }
}

resource "oci_core_volume" "worker_00_data" {
  compartment_id      = local.compartment_ocid
  availability_domain = local.availability_domain
  display_name        = "kube-oci-worker-00-data"
  size_in_gbs         = var.worker_00_data_volume_gb
  vpus_per_gb         = 10

  lifecycle {
    prevent_destroy = true
  }
}

resource "oci_core_volume_attachment" "worker_00_data" {
  attachment_type = "paravirtualized"
  instance_id     = oci_core_instance.workers["00"].id
  volume_id       = oci_core_volume.worker_00_data.id
  device          = "/dev/oracleoci/oraclevdb"
}

data "oci_core_vnic_attachments" "workers" {
  for_each = local.workers

  compartment_id = local.compartment_ocid
  instance_id    = oci_core_instance.workers[each.key].id
}

data "oci_core_ipv6s" "workers" {
  for_each = local.workers

  vnic_id = data.oci_core_vnic_attachments.workers[each.key].vnic_attachments[0].vnic_id
}
