resource "porkbun_dns_record" "mail_auth_smtp2go_return" {
  domain    = var.public_domain
  subdomain = "em1409236.mail.auth"
  type      = "CNAME"
  content   = "return.smtp2go.net"
  ttl       = 14400
  notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO return-path / SPF on mail.auth.jackie.gg."
}

resource "porkbun_dns_record" "mail_auth_smtp2go_dkim" {
  domain    = var.public_domain
  subdomain = "s1409236._domainkey.mail.auth"
  type      = "CNAME"
  content   = "dkim.smtp2go.net"
  ttl       = 14400
  notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO DKIM signing on mail.auth.jackie.gg."
}

resource "porkbun_dns_record" "mail_auth_smtp2go_link" {
  domain    = var.public_domain
  subdomain = "link.mail.auth"
  type      = "CNAME"
  content   = "track.smtp2go.net"
  ttl       = 14400
  notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO tracking CNAME on mail.auth.jackie.gg."
}

resource "porkbun_dns_record" "mail_auth_dmarc" {
  domain    = var.public_domain
  subdomain = "_dmarc.mail.auth"
  type      = "TXT"
  content   = "v=DMARC1; p=quarantine;"
  ttl       = 14400
  notes     = "Managed by OpenTofu (porkbun/opentofu) for DMARC policy on mail.auth.jackie.gg."
}
