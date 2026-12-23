# Intel HD Graphics 630 iGPU PCI resource mapping across HP ProDesk 600 hosts.
# VFIO PCI passthrough grants exclusive 1:1 device ownership to a single running VM per host
# (Kaby Lake lacks SR-IOV and Linux 6.x removed GVT-g).
resource "proxmox_hardware_mapping_pci" "igpu_hd630" {
  name    = "igpu-hd630"
  comment = "Intel HD Graphics 630 iGPU passthrough across HP ProDesk 600 nodes."

  map = [
    {
      node         = "hp-prodesk-600-1"
      path         = "0000:00:02.0"
      id           = "8086:5912"
      iommu_group  = 0
      subsystem_id = "103c:829a"
      comment      = "HP ProDesk 600 #1 Intel HD Graphics 630"
    },
    {
      node         = "hp-prodesk-600-2"
      path         = "0000:00:02.0"
      id           = "8086:5912"
      iommu_group  = 0
      subsystem_id = "103c:829e"
      comment      = "HP ProDesk 600 #2 Intel HD Graphics 630"
    },
    {
      node         = "hp-prodesk-600-3"
      path         = "0000:00:02.0"
      id           = "8086:5912"
      iommu_group  = 0
      subsystem_id = "103c:829e"
      comment      = "HP ProDesk 600 #3 Intel HD Graphics 630"
    },
  ]
}
