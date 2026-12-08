resource "tailscale_acl" "this" {
  acl = file("${path.module}/acl.hujson")
}
