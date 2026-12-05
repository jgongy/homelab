FROM docker.io/library/debian:bookworm-slim

ENV container=docker
ENV DEBIAN_FRONTEND=noninteractive

# Install systemd, Python, python3-debian, sudo, and networking tools matching Debian 12 VMs.
RUN apt-get update && apt-get install -y --no-install-recommends \
      apt-utils \
      ca-certificates \
      curl \
      dbus \
      gnupg \
      iproute2 \
      iptables \
      procps \
      python3 \
      python3-debian \
      sudo \
      systemd \
      systemd-sysv \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /lib/systemd/system/multi-user.target.wants/* \
             /etc/systemd/system/*.wants/* \
             /lib/systemd/system/local-fs.target.wants/* \
             /lib/systemd/system/sockets.target.wants/*udev* \
             /lib/systemd/system/sockets.target.wants/*initctl* \
             /lib/systemd/system/sysinit.target.wants/systemd-tmpfiles-setup* \
             /lib/systemd/system/systemd-update-utmp*

# Match production VM admin user with passwordless sudo and SSH key directory.
RUN useradd -m -s /bin/bash admin \
    && echo "admin ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/admin \
    && echo "Defaults:admin !requiretty" >> /etc/sudoers.d/admin \
    && chmod 0440 /etc/sudoers.d/admin \
    && install -d -o admin -g admin -m 0700 /home/admin/.ssh

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
