{{- define "vpc-gateway.daemons" -}}
bgpd=yes
ospfd=no
ospf6d=no
ripd=no
ripngd=no
isisd=no
pimd=no
pim6d=no
ldpd=no
nhrpd=no
eigrpd=no
babeld=no
sharpd=no
pbrd=no
bfdd=yes
fabricd=no
vrrpd=no
pathd=no
vtysh_enable=yes
zebra_options="  -A 127.0.0.1 -s 90000000"
mgmtd_options="  -A 127.0.0.1"
bgpd_options="   -A 127.0.0.1"
bfdd_options="   -A 127.0.0.1"
staticd_options="-A 127.0.0.1"
{{- end -}}

{{- define "vpc-gateway.vtyshConf" -}}
service integrated-vtysh-config
{{- end -}}

{{- define "vpc-gateway.dnsV4" -}}
{{- $vpcDns := .Values.vpc.dns | default dict -}}
{{- default .Values.dns.ipv4 $vpcDns.ipv4 -}}
{{- end -}}

{{- define "vpc-gateway.dnsV6" -}}
{{- $vpcDns := .Values.vpc.dns | default dict -}}
{{- default .Values.dns.ipv6 $vpcDns.ipv6 -}}
{{- end -}}

{{- define "vpc-gateway.hcpV4" -}}
{{- $vpcHcp := .Values.vpc.hcpApi | default dict -}}
{{- default .Values.hcpPool.ipv4 $vpcHcp.ipv4 -}}
{{- end -}}

{{- define "vpc-gateway.hcpV6" -}}
{{- $vpcHcp := .Values.vpc.hcpApi | default dict -}}
{{- default .Values.hcpPool.ipv6 $vpcHcp.ipv6 -}}
{{- end -}}

{{- define "vpc-gateway.frrConf" -}}
{{- $root := .root -}}
{{- $idx := int .index -}}
{{- $vpc := $root.Values.vpc -}}
{{- $instanceName := printf "%s-%d" $vpc.name $idx -}}
{{- $transitOctet := add (int $vpc.transitBaseOctet) $idx -}}
{{- $transitV4 := printf "%s.%d" $root.Values.transit.ipv4SubnetPrefix $transitOctet -}}
{{- $transitV6 := printf "%s::%d" $root.Values.transit.ipv6Prefix $transitOctet -}}
{{- $vpcV6Prefix := printf "%s::/64" $vpc.ipv6Base -}}
{{- $ipv6VipPrefix := $vpc.ipv6VipPrefix | default (printf "%s:ca00::/112" $vpc.ipv6Base) -}}
{{- $lanV4Prefix := int ($vpc.lanIpv4Prefix | default 16) -}}
{{- $workerAsn := $vpc.workerAsn | default 65201 -}}
{{- $dnsV6 := include "vpc-gateway.dnsV6" $root -}}
frr defaults traditional
hostname {{ $instanceName }}
log stdout notifications
!
interface net2
 no ipv6 nd suppress-ra
 ipv6 nd ra-interval 10
 ipv6 nd ra-lifetime 30
 ipv6 nd mtu {{ $root.Values.trunk.mtu }}
 ipv6 nd prefix {{ $vpcV6Prefix }} 300 60
 ipv6 nd rdnss {{ $dnsV6 }} 300
 ipv6 nd router-preference medium
!
ip prefix-list PL_IN_V4 seq 10 permit {{ $vpc.ipv4VipPrefix }} le 32
ip prefix-list PL_OUT_V4 seq 10 permit {{ $vpc.ipv4VipPrefix }} le 32
ipv6 prefix-list PL_IN_V6 seq 10 permit {{ $ipv6VipPrefix }} le 128
ipv6 prefix-list PL_OUT_V6 seq 10 permit {{ $vpcV6Prefix }} le 128
route-map RM_DENY_ALL deny 10
route-map RM_IN_V4 permit 10
 match ip address prefix-list PL_IN_V4
route-map RM_IN_V6 permit 10
 match ipv6 address prefix-list PL_IN_V6
route-map RM_OUT_V4 permit 10
 match ip address prefix-list PL_OUT_V4
route-map RM_OUT_V6 permit 10
 match ipv6 address prefix-list PL_OUT_V6
!
bfd
 peer {{ $root.Values.transit.ipv4Gateway }} local-address {{ $transitV4 }} interface net1
  detect-multiplier 3
  receive-interval 300
  transmit-interval 300
  no shutdown
 peer {{ $root.Values.transit.ipv6Gateway }} local-address {{ $transitV6 }} interface net1
  detect-multiplier 3
  receive-interval 300
  transmit-interval 300
  no shutdown
!
router bgp {{ $vpc.asn }}
 bgp router-id {{ $transitV4 }}
 bgp log-neighbor-changes
 neighbor {{ $root.Values.transit.ipv4Gateway }} remote-as {{ $root.Values.transit.upstreamAsn }}
 neighbor {{ $root.Values.transit.ipv4Gateway }} timers 10 30
 neighbor {{ $root.Values.transit.ipv4Gateway }} bfd
 neighbor {{ $root.Values.transit.ipv6Gateway }} remote-as {{ $root.Values.transit.upstreamAsn }}
 neighbor {{ $root.Values.transit.ipv6Gateway }} timers 10 30
 neighbor {{ $root.Values.transit.ipv6Gateway }} bfd
 neighbor WORKERS_V4 peer-group
 neighbor WORKERS_V4 remote-as {{ $workerAsn }}
 neighbor WORKERS_V4 timers 10 30
 neighbor WORKERS_V6 peer-group
 neighbor WORKERS_V6 remote-as {{ $workerAsn }}
 neighbor WORKERS_V6 timers 10 30
 bgp listen range 10.100.0.0/{{ $lanV4Prefix }} peer-group WORKERS_V4
 bgp listen range {{ $vpcV6Prefix }} peer-group WORKERS_V6
 address-family ipv4 unicast
  neighbor {{ $root.Values.transit.ipv4Gateway }} activate
  neighbor {{ $root.Values.transit.ipv4Gateway }} route-map RM_DENY_ALL in
  neighbor {{ $root.Values.transit.ipv4Gateway }} route-map RM_OUT_V4 out
  no neighbor {{ $root.Values.transit.ipv6Gateway }} activate
  neighbor WORKERS_V4 activate
  neighbor WORKERS_V4 route-map RM_IN_V4 in
  neighbor WORKERS_V4 route-map RM_DENY_ALL out
  neighbor WORKERS_V4 maximum-prefix 256
 exit-address-family
 address-family ipv6 unicast
  network {{ $vpcV6Prefix }}
  neighbor {{ $root.Values.transit.ipv6Gateway }} activate
  neighbor {{ $root.Values.transit.ipv6Gateway }} route-map RM_DENY_ALL in
  neighbor {{ $root.Values.transit.ipv6Gateway }} route-map RM_OUT_V6 out
  no neighbor {{ $root.Values.transit.ipv4Gateway }} activate
  neighbor WORKERS_V6 activate
  neighbor WORKERS_V6 route-map RM_IN_V6 in
  neighbor WORKERS_V6 route-map RM_DENY_ALL out
  neighbor WORKERS_V6 maximum-prefix 256
 exit-address-family
{{- end -}}

{{- define "vpc-gateway.keepalivedConf" -}}
{{- $root := .root -}}
{{- $idx := int .index -}}
{{- $vpc := $root.Values.vpc -}}
{{- $instanceName := printf "%s-%d" $vpc.name $idx -}}
{{- $lanOctet := add 11 $idx -}}
{{- $peerLanOctet := sub 12 $idx -}}
{{- $lanV4 := printf "10.100.0.%d" $lanOctet -}}
{{- $lanV4Prefix := int ($vpc.lanIpv4Prefix | default 16) -}}
{{- $peerLanV4 := printf "10.100.0.%d" $peerLanOctet -}}
{{- $lanV6 := printf "%s::%d" $vpc.ipv6Base $lanOctet -}}
{{- $peerLanV6 := printf "%s::%d" $vpc.ipv6Base $peerLanOctet -}}
{{- $vrid1 := int $vpc.vrrpVridBase -}}
{{- $vrid2 := add $vrid1 1 -}}
{{- $vrid1V6 := add $vrid1 100 -}}
{{- $vrid2V6 := add $vrid2 100 -}}
{{- $vi1State := ternary "MASTER" "BACKUP" (eq $idx 0) -}}
{{- $vi1Prio := ternary "150" "100" (eq $idx 0) -}}
{{- $vi2State := ternary "BACKUP" "MASTER" (eq $idx 0) -}}
{{- $vi2Prio := ternary "100" "150" (eq $idx 0) -}}
global_defs {
    router_id {{ $instanceName }}
    enable_script_security
    vrrp_garp_master_delay 1
    vrrp_garp_master_repeat 3
}

vrrp_instance VI_1 {
    state {{ $vi1State }}
    interface net2
    virtual_router_id {{ $vrid1 }}
    priority {{ $vi1Prio }}
    advert_int 1
    unicast_src_ip {{ $lanV4 }}
    unicast_peer {
        {{ $peerLanV4 }}
    }
    virtual_ipaddress {
        10.100.0.1/{{ $lanV4Prefix }} dev net2
    }
}

vrrp_instance VI_2 {
    state {{ $vi2State }}
    interface net2
    virtual_router_id {{ $vrid2 }}
    priority {{ $vi2Prio }}
    advert_int 1
    unicast_src_ip {{ $lanV4 }}
    unicast_peer {
        {{ $peerLanV4 }}
    }
    virtual_ipaddress {
        10.100.0.2/{{ $lanV4Prefix }} dev net2
    }
}

vrrp_instance VI_1_V6 {
    version 3
    state {{ $vi1State }}
    interface net2
    virtual_router_id {{ $vrid1V6 }}
    priority {{ $vi1Prio }}
    advert_int 1
    unicast_src_ip {{ $lanV6 }}
    unicast_peer {
        {{ $peerLanV6 }}
    }
    virtual_ipaddress {
        {{ $vpc.ipv6Base }}::1/64 dev net2
    }
}

vrrp_instance VI_2_V6 {
    version 3
    state {{ $vi2State }}
    interface net2
    virtual_router_id {{ $vrid2V6 }}
    priority {{ $vi2Prio }}
    advert_int 1
    unicast_src_ip {{ $lanV6 }}
    unicast_peer {
        {{ $peerLanV6 }}
    }
    virtual_ipaddress {
        {{ $vpc.ipv6Base }}::2/64 dev net2
    }
}
{{- end -}}

{{- define "vpc-gateway.keaDhcp4Conf" -}}
{{- $root := .root -}}
{{- $idx := int .index -}}
{{- $dnsV4 := include "vpc-gateway.dnsV4" $root -}}
{{- $lanOctet := add 11 $idx -}}
{{- $lanV4 := printf "10.100.0.%d" $lanOctet -}}
{{- $lanV4Prefix := int ($root.Values.vpc.lanIpv4Prefix | default 16) -}}
{{- $keaPool := ternary "10.100.0.100 - 10.100.0.149" "10.100.0.150 - 10.100.0.199" (eq $idx 0) -}}
{{- $keaRouter := ternary "10.100.0.1" "10.100.0.2" (eq $idx 0) -}}
{
  "Dhcp4": {
    "interfaces-config": {
      "interfaces": [{{ printf "net2/%s" $lanV4 | quote }}],
      "dhcp-socket-type": "raw",
      "service-sockets-max-retries": 5,
      "service-sockets-require-all": true
    },
    "lease-database": {
      "type": "memfile",
      "persist": true,
      "name": "/var/lib/kea/kea-leases4.csv"
    },
    "renew-timer": 900,
    "rebind-timer": 1800,
    "valid-lifetime": 3600,
    "authoritative": false,
    "subnet4": [
      {
        "id": 1,
        "subnet": {{ printf "10.100.0.0/%d" $lanV4Prefix | quote }},
        "pools": [
          {
            "pool": {{ $keaPool | quote }}
          }
        ],
        "option-data": [
          {
            "name": "routers",
            "data": {{ $keaRouter | quote }}
          },
          {
            "name": "domain-name-servers",
            "data": {{ $dnsV4 | quote }}
          },
          {
            "name": "interface-mtu",
            "data": {{ printf "%d" (int $root.Values.trunk.mtu) | quote }}
          }
        ]
      }
    ],
    "loggers": [
      {
        "name": "kea-dhcp4",
        "output_options": [
          {
            "output": "stdout"
          }
        ],
        "severity": "INFO"
      }
    ]
  }
}
{{- end -}}

{{- define "vpc-gateway.iptablesRules" -}}
{{- $root := .root -}}
{{- $idx := int .index -}}
{{- $vpc := $root.Values.vpc -}}
{{- $dnsV4 := include "vpc-gateway.dnsV4" $root -}}
{{- $hcpV4 := include "vpc-gateway.hcpV4" $root -}}
{{- $lanV4Prefix := int ($vpc.lanIpv4Prefix | default 16) -}}
{{- $transitOctet := add (int $vpc.transitBaseOctet) $idx -}}
{{- $transitV4 := printf "%s.%d" $root.Values.transit.ipv4SubnetPrefix $transitOctet -}}
{{- $peerLanOctet := sub 12 $idx -}}
{{- $peerLanV4 := printf "10.100.0.%d" $peerLanOctet -}}
{{- $gatewayVipIngress := $vpc.gatewayVipIngress | default dict -}}
*mangle
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:FORWARD ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
-A FORWARD -p tcp -m tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
COMMIT
*nat
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
-A POSTROUTING -s 10.100.0.0/{{ $lanV4Prefix }} -o net1 -j SNAT --to-source {{ $transitV4 }}
COMMIT
*filter
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -i lo -j ACCEPT
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A INPUT -i net1 -s {{ $root.Values.transit.ipv4Gateway }}/32 -p tcp -m tcp --dport 179 -j ACCEPT
-A INPUT -i net1 -s {{ $root.Values.transit.ipv4Gateway }}/32 -p udp -m udp --dport 3784 -j ACCEPT
-A INPUT -i net1 -s {{ $root.Values.transit.ipv4SubnetPrefix }}.0/24 -p icmp -j ACCEPT
{{- range $cidr := $root.Values.adminIcmpCidrs }}
-A INPUT -i net1 -s {{ $cidr }} -p icmp -j ACCEPT
{{- end }}
-A INPUT -i net2 -s {{ $peerLanV4 }}/32 -p 112 -j ACCEPT
-A INPUT -i net2 -s 10.100.0.0/{{ $lanV4Prefix }} -p icmp -j ACCEPT
-A INPUT -i net2 -s 10.100.0.0/{{ $lanV4Prefix }} -p tcp -m tcp --dport 179 -j ACCEPT
-A INPUT -i net2 -p udp -m udp --dport 67 -j ACCEPT
-A FORWARD -i net1 -o net2 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
{{- if $gatewayVipIngress.ipv4 }}
{{- range $cidr := (default $root.Values.adminIcmpCidrs $root.Values.adminV4Cidrs) }}
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv4 }} -p tcp -m tcp --dport 80 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv4 }} -p tcp -m tcp --dport 443 -j ACCEPT
{{- end }}
{{- range $cidr := $root.Values.adminIcmpCidrs }}
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv4 }} -p icmp -j ACCEPT
{{- end }}
{{- end }}
{{- range $rule := ($vpc.allowedIngressV4 | default list) }}
-A FORWARD -i net1 -o net2 -s {{ $rule.srcCidr }} -d {{ $rule.dstCidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --dport {{ $rule.port }} -j ACCEPT
{{- end }}
-A FORWARD -i net2 -o net1 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
{{- if $gatewayVipIngress.ipv4 }}
{{- range $cidr := (default $root.Values.adminIcmpCidrs $root.Values.adminV4Cidrs) }}
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv4 }} -d {{ $cidr }} -p tcp -m tcp ! --syn --sport 80 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv4 }} -d {{ $cidr }} -p tcp -m tcp ! --syn --sport 443 -j ACCEPT
{{- end }}
{{- range $cidr := $root.Values.adminIcmpCidrs }}
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv4 }} -d {{ $cidr }} -p icmp -m icmp --icmp-type echo-reply -j ACCEPT
{{- end }}
{{- end }}
{{- range $rule := ($vpc.allowedIngressV4 | default list) }}
{{- if eq $rule.protocol "tcp" }}
-A FORWARD -i net2 -o net1 -s {{ $rule.dstCidr }} -d {{ $rule.srcCidr }} -p tcp -m tcp ! --syn --sport {{ $rule.port }} -j ACCEPT
{{- else }}
-A FORWARD -i net2 -o net1 -s {{ $rule.dstCidr }} -d {{ $rule.srcCidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --sport {{ $rule.port }} -j ACCEPT
{{- end }}
{{- end }}
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $dnsV4 }}/32 -p udp -m udp --dport 53 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $dnsV4 }}/32 -p tcp -m tcp --dport 53 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $root.Values.transit.ipv4Gateway }}/32 -p udp -m udp --dport 123 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $hcpV4 }} -p tcp -m tcp --dport 6443 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $hcpV4 }} -p tcp -m tcp --dport 8132 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $hcpV4 }} -p tcp -m tcp --dport 50001 -j ACCEPT
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $root.Values.tenantPlatformApi.ipv4 }}/32 -p tcp -m tcp --dport 443 -j ACCEPT
{{- range $rule := $vpc.allowedEgressV4 }}
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -d {{ $rule.cidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --dport {{ $rule.port }} -j ACCEPT
{{- end }}
-A FORWARD -i net2 -o net1 -d 10.0.0.0/8 -j DROP
-A FORWARD -i net2 -o net1 -d 172.16.0.0/12 -j DROP
-A FORWARD -i net2 -o net1 -d 192.168.0.0/16 -j DROP
-A FORWARD -i net2 -o net1 -d 100.64.0.0/10 -j DROP
-A FORWARD -i net2 -o net1 -d 169.254.0.0/16 -j DROP
-A FORWARD -i net2 -o net1 -d 127.0.0.0/8 -j DROP
-A FORWARD -i net2 -o net1 -d 224.0.0.0/4 -j DROP
{{- if $vpc.enableInternetEgress }}
-A FORWARD -i net2 -o net1 -s 10.100.0.0/{{ $lanV4Prefix }} -j ACCEPT
{{- end }}
COMMIT
{{- end -}}

{{- define "vpc-gateway.ip6tablesRules" -}}
{{- $root := .root -}}
{{- $idx := int .index -}}
{{- $vpc := $root.Values.vpc -}}
{{- $dnsV6 := include "vpc-gateway.dnsV6" $root -}}
{{- $hcpV6 := include "vpc-gateway.hcpV6" $root -}}
{{- $vpcV6Prefix := printf "%s::/64" $vpc.ipv6Base -}}
{{- $ipv6VipPrefix := $vpc.ipv6VipPrefix | default (printf "%s:ca00::/112" $vpc.ipv6Base) -}}
{{- $peerLanOctet := sub 12 $idx -}}
{{- $peerLanV6 := printf "%s::%d" $vpc.ipv6Base $peerLanOctet -}}
{{- $gatewayVipIngress := $vpc.gatewayVipIngress | default dict -}}
*mangle
:PREROUTING ACCEPT [0:0]
:INPUT ACCEPT [0:0]
:FORWARD ACCEPT [0:0]
:OUTPUT ACCEPT [0:0]
:POSTROUTING ACCEPT [0:0]
-A FORWARD -p tcp -m tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
COMMIT
*filter
:INPUT DROP [0:0]
:FORWARD DROP [0:0]
:OUTPUT ACCEPT [0:0]
-A INPUT -i lo -j ACCEPT
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A INPUT -i net1 -p ipv6-icmp -j ACCEPT
-A INPUT -i net2 -p ipv6-icmp -j ACCEPT
-A INPUT -i net1 -s {{ $root.Values.transit.ipv6Gateway }}/128 -p tcp -m tcp --dport 179 -j ACCEPT
-A INPUT -i net1 -s {{ $root.Values.transit.ipv6Gateway }}/128 -p udp -m udp --dport 3784 -j ACCEPT
-A INPUT -i net2 -s {{ $peerLanV6 }}/128 -p 112 -j ACCEPT
-A INPUT -i net2 -s {{ $vpcV6Prefix }} -p tcp -m tcp --dport 179 -j ACCEPT
-A FORWARD -i net2 -o net1 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
{{- if $gatewayVipIngress.ipv6 }}
{{- range $cidr := $root.Values.adminV6Cidrs }}
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv6 }} -d {{ $cidr }} -p tcp -m tcp ! --syn --sport 80 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv6 }} -d {{ $cidr }} -p tcp -m tcp ! --syn --sport 443 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $gatewayVipIngress.ipv6 }} -d {{ $cidr }} -p ipv6-icmp -m icmp6 --icmpv6-type echo-reply -j ACCEPT
{{- end }}
{{- end }}
{{- range $rule := ($vpc.allowedIngressV6 | default list) }}
{{- if eq $rule.protocol "tcp" }}
-A FORWARD -i net2 -o net1 -s {{ $rule.dstCidr }} -d {{ $rule.srcCidr }} -p tcp -m tcp ! --syn --sport {{ $rule.port }} -j ACCEPT
{{- else }}
-A FORWARD -i net2 -o net1 -s {{ $rule.dstCidr }} -d {{ $rule.srcCidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --sport {{ $rule.port }} -j ACCEPT
{{- end }}
{{- end }}
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $dnsV6 }}/128 -p udp -m udp --dport 53 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $dnsV6 }}/128 -p tcp -m tcp --dport 53 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $root.Values.transit.ipv6Gateway }}/128 -p udp -m udp --dport 123 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $hcpV6 }} -p tcp -m tcp --dport 6443 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $hcpV6 }} -p tcp -m tcp --dport 8132 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $hcpV6 }} -p tcp -m tcp --dport 50001 -j ACCEPT
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $root.Values.tenantPlatformApi.ipv6 }}/128 -p tcp -m tcp --dport 443 -j ACCEPT
{{- range $rule := $vpc.allowedEgressV6 }}
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d {{ $rule.cidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --dport {{ $rule.port }} -j ACCEPT
{{- end }}
-A FORWARD -i net2 -o net1 -d fc00::/7 -j DROP
-A FORWARD -i net2 -o net1 -d fe80::/10 -j DROP
-A FORWARD -i net2 -o net1 -d ff00::/8 -j DROP
-A FORWARD -i net2 -o net1 -d ::1/128 -j DROP
{{- if $vpc.enableInternetEgress }}
-A FORWARD -i net2 -o net1 -s {{ $vpcV6Prefix }} -d 2000::/3 -j ACCEPT
{{- end }}
-A FORWARD -i net1 -o net2 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
{{- if $gatewayVipIngress.ipv6 }}
{{- range $cidr := $root.Values.adminV6Cidrs }}
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv6 }} -p tcp -m tcp --dport 80 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv6 }} -p tcp -m tcp --dport 443 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $cidr }} -d {{ $gatewayVipIngress.ipv6 }} -p ipv6-icmp -m icmp6 --icmpv6-type echo-request -j ACCEPT
{{- end }}
{{- end }}
{{- range $rule := ($vpc.allowedIngressV6 | default list) }}
-A FORWARD -i net1 -o net2 -s {{ $rule.srcCidr }} -d {{ $rule.dstCidr }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --dport {{ $rule.port }} -j ACCEPT
{{- end }}
-A FORWARD -i net1 -o net2 -s {{ $dnsV6 }}/128 -d {{ $vpcV6Prefix }} -p udp -m udp --sport 53 --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $dnsV6 }}/128 -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport 53 --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $root.Values.transit.ipv6Gateway }}/128 -d {{ $vpcV6Prefix }} -p udp -m udp --sport 123 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $hcpV6 }} -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport 6443 --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $hcpV6 }} -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport 8132 --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $hcpV6 }} -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport 50001 --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s {{ $root.Values.tenantPlatformApi.ipv6 }}/128 -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport 443 --dport 32768:60999 -j ACCEPT
{{- range $rule := $vpc.allowedEgressV6 }}
{{- if eq $rule.protocol "tcp" }}
-A FORWARD -i net1 -o net2 -s {{ $rule.cidr }} -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --sport {{ $rule.port }}{{ if not ($rule.allowPrivilegedClientPorts | default false) }} --dport 32768:60999{{ end }} -j ACCEPT
{{- else }}
-A FORWARD -i net1 -o net2 -s {{ $rule.cidr }} -d {{ $vpcV6Prefix }} -p {{ $rule.protocol }} -m {{ $rule.protocol }} --sport {{ $rule.port }}{{ if not ($rule.allowPrivilegedClientPorts | default false) }} --dport 32768:60999{{ end }} -j ACCEPT
{{- end }}
{{- end }}
-A FORWARD -i net1 -o net2 -d {{ $vpcV6Prefix }} -p ipv6-icmp -m icmp6 --icmpv6-type packet-too-big -j ACCEPT
-A FORWARD -i net1 -o net2 -d {{ $vpcV6Prefix }} -p ipv6-icmp -m icmp6 --icmpv6-type destination-unreachable -j ACCEPT
-A FORWARD -i net1 -o net2 -d {{ $vpcV6Prefix }} -p ipv6-icmp -m icmp6 --icmpv6-type time-exceeded -j ACCEPT
-A FORWARD -i net1 -o net2 -s fc00::/7 -j DROP
-A FORWARD -i net1 -o net2 -s fe80::/10 -j DROP
-A FORWARD -i net1 -o net2 -s ff00::/8 -j DROP
{{- if $vpc.enableInternetEgress }}
-A FORWARD -i net1 -o net2 -s 2000::/3 -d {{ $vpcV6Prefix }} -p tcp -m tcp ! --syn --dport 32768:60999 -j ACCEPT
-A FORWARD -i net1 -o net2 -s 2000::/3 -d {{ $vpcV6Prefix }} -p udp -m udp --dport 32768:60999 -j ACCEPT
{{- end }}
COMMIT
{{- end -}}

{{- define "vpc-gateway.frrData" -}}
daemons: |
{{ include "vpc-gateway.daemons" . | indent 2 }}
vtysh.conf: |
{{ include "vpc-gateway.vtyshConf" . | indent 2 }}
frr.conf: |
{{ include "vpc-gateway.frrConf" . | indent 2 }}
{{- end -}}

{{- define "vpc-gateway.configData" -}}
keepalived.conf: |
{{ include "vpc-gateway.keepalivedConf" . | indent 2 }}
kea-dhcp4.conf: |
{{ include "vpc-gateway.keaDhcp4Conf" . | indent 2 }}
{{- end -}}

{{- define "vpc-gateway.firewallData" -}}
iptables.rules: |
{{ include "vpc-gateway.iptablesRules" . | indent 2 }}
ip6tables.rules: |
{{ include "vpc-gateway.ip6tablesRules" . | indent 2 }}
{{- end -}}
