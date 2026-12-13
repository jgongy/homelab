data "oci_objectstorage_namespace" "this" {
  compartment_id = local.tenancy_ocid
}

resource "oci_objectstorage_bucket" "talos_images" {
  compartment_id = local.compartment_ocid
  namespace      = data.oci_objectstorage_namespace.this.namespace
  name           = "homelab-talos-images"
  access_type    = "NoPublicAccess"
  storage_tier   = "Standard"
  versioning     = "Disabled"
}

resource "oci_objectstorage_object" "talos_arm64_vmdk" {
  namespace    = data.oci_objectstorage_namespace.this.namespace
  bucket       = oci_objectstorage_bucket.talos_images.name
  object       = "talos-${var.talos_version}-${substr(var.talos_schematic_id, 0, 8)}-oracle-arm64.vmdk"
  source       = pathexpand(var.talos_vmdk_path)
  content_type = "application/octet-stream"
}

# Talos v1.14 oracle-arm64 QCOW2 drops to UEFI shell / blank console on OCI (siderolabs/talos#12557).
# Converting to streamOptimized VMDK and importing with VMDK + PARAVIRTUALIZED boots reliably on ARM64
# once Compute.Firmware is explicitly restricted to UEFI_64 via oci_core_compute_image_capability_schema
# (OCI defaults imported VMDKs to BIOS, which fails silently on VM.Standard.A1.Flex aarch64).
resource "oci_core_image" "talos_arm64" {
  compartment_id = local.compartment_ocid
  display_name   = "talos-${var.talos_version}-${substr(var.talos_schematic_id, 0, 8)}-arm64"
  launch_mode    = "PARAVIRTUALIZED"

  image_source_details {
    source_type       = "objectStorageTuple"
    namespace_name    = data.oci_objectstorage_namespace.this.namespace
    bucket_name       = oci_objectstorage_bucket.talos_images.name
    object_name       = oci_objectstorage_object.talos_arm64_vmdk.object
    source_image_type = "VMDK"
  }

  timeouts {
    create = "30m"
  }
}

data "oci_core_compute_global_image_capability_schemas" "this" {}

resource "oci_core_compute_image_capability_schema" "talos_arm64" {
  compartment_id                                      = local.compartment_ocid
  compute_global_image_capability_schema_version_name = data.oci_core_compute_global_image_capability_schemas.this.compute_global_image_capability_schemas[0].current_version_name
  image_id                                            = oci_core_image.talos_arm64.id
  display_name                                        = "talos-${var.talos_version}-${substr(var.talos_schematic_id, 0, 8)}-arm64-caps"

  schema_data = {
    "Compute.Firmware" = jsonencode({
      descriptorType = "enumstring"
      source         = "IMAGE"
      defaultValue   = "UEFI_64"
      values         = ["UEFI_64"]
    })
    "Compute.LaunchMode" = jsonencode({
      descriptorType = "enumstring"
      source         = "IMAGE"
      defaultValue   = "PARAVIRTUALIZED"
      values         = ["PARAVIRTUALIZED"]
    })
    "Storage.BootVolumeType" = jsonencode({
      descriptorType = "enumstring"
      source         = "IMAGE"
      defaultValue   = "PARAVIRTUALIZED"
      values         = ["PARAVIRTUALIZED"]
    })
    "Storage.RemoteDataVolumeType" = jsonencode({
      descriptorType = "enumstring"
      source         = "IMAGE"
      defaultValue   = "PARAVIRTUALIZED"
      values         = ["PARAVIRTUALIZED"]
    })
    "Network.AttachmentType" = jsonencode({
      descriptorType = "enumstring"
      source         = "IMAGE"
      defaultValue   = "PARAVIRTUALIZED"
      values         = ["PARAVIRTUALIZED"]
    })
  }
}

resource "oci_core_shape_management" "talos_arm64_a1_flex" {
  compartment_id = local.compartment_ocid
  image_id       = oci_core_image.talos_arm64.id
  shape_name     = "VM.Standard.A1.Flex"
}
