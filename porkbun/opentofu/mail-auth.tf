locals {
  mail_auth_records = {
    smtp2go_return = {
      subdomain = "em1409236.mail.auth"
      type      = "CNAME"
      content   = "return.smtp2go.net"
      notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO return-path / SPF on mail.auth.jackie.gg."
    }
    smtp2go_dkim = {
      subdomain = "s1409236._domainkey.mail.auth"
      type      = "CNAME"
      content   = "dkim.smtp2go.net"
      notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO DKIM signing on mail.auth.jackie.gg."
    }
    smtp2go_link = {
      subdomain = "link.mail.auth"
      type      = "CNAME"
      content   = "track.smtp2go.net"
      notes     = "Managed by OpenTofu (porkbun/opentofu) for SMTP2GO tracking CNAME on mail.auth.jackie.gg."
    }
    dmarc = {
      subdomain = "_dmarc.mail.auth"
      type      = "TXT"
      content   = "v=DMARC1; p=quarantine;"
      notes     = "Managed by OpenTofu (porkbun/opentofu) for DMARC policy on mail.auth.jackie.gg."
    }
  }
}

resource "porkbun_dns_record" "mail_auth" {
  for_each = local.mail_auth_records

  domain    = var.public_domain
  subdomain = each.value.subdomain
  type      = each.value.type
  content   = each.value.content
  ttl       = 14400
  notes     = each.value.notes
}
