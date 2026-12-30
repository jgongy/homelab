locals {
  nodes = toset([
    "beelink-eq14-1",
    "hp-envy",
    "hp-prodesk-600-1",
    "hp-prodesk-600-2",
    "hp-prodesk-600-3",
  ])

  prodesk_nodes = toset([
    "hp-prodesk-600-1",
    "hp-prodesk-600-2",
    "hp-prodesk-600-3",
  ])
}
