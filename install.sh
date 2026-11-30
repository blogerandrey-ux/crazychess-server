#!/usr/bin/env bash
set -Eeuo pipefail
release=v1.0.0
repo=https://github.com/blogerandrey-ux/crazychess-server.git
install_server() {
    if (( EUID != 0 )); then echo 'Запустите установщик с sudo bash.' >&2; return 1; fi
    [[ -d /run/systemd/system ]] || { echo 'Требуется Linux с запущенным systemd.' >&2; return 1; }
    command -v apt-get >/dev/null || { echo 'Поддерживаются Ubuntu и Debian с apt.' >&2; return 1; }
    export DEBIAN_FRONTEND=noninteractive
    local need=0 cmd
    for cmd in python3 openssl git runuser; do command -v "$cmd" >/dev/null || need=1; done
    [[ -s /etc/ssl/certs/ca-certificates.crt ]] || need=1
    if (( need )); then
        apt-get update
        apt-get install -y python3 openssl git ca-certificates util-linux
    fi
    python3 -c 'import sys,sqlite3,ssl; assert sys.version_info >= (3,9)'
    install -d -m 0755 /opt/crazychess/releases
    exec 9>/opt/crazychess/.install.lock
    flock 9
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    local src version target previous host
    src=${CRAZYCHESS_SOURCE_DIR:-}
    if [[ -z "$src" ]]; then
        git clone -q --depth 1 --branch "$release" "$repo" "$tmp/src"
        src="$tmp/src"
    fi
    (cd "$src" && sha256sum rules.py rooms.py server.py crazychess crazychess.service) > "$tmp/checksums"
    version=$(sha256sum "$tmp/checksums" | cut -c1-16)
    target="/opt/crazychess/releases/$version"
    install -d -m 0755 "$target"
    install -m 0644 "$src"/{rooms.py,rules.py,server.py,crazychess.service} "$target/"
    install -m 0755 "$src/crazychess" "$target/crazychess"
    id -u crazychess >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir /var/lib/crazychess --shell /usr/sbin/nologin crazychess
    install -d -m 0750 -o crazychess -g crazychess /var/lib/crazychess
    install -d -m 0750 -o root -g crazychess /etc/crazychess
    if [[ ! -e /etc/crazychess/server.key && ! -e /etc/crazychess/server.crt ]]; then
        openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 3650 -subj '/CN=CrazyChess' \
          -keyout "$tmp/key" -out "$tmp/cert" 2>"$tmp/openssl.log" || { cat "$tmp/openssl.log"; return 1; }
        install -m 0640 -o root -g crazychess "$tmp/key" /etc/crazychess/server.key
        install -m 0644 "$tmp/cert" /etc/crazychess/server.crt
    fi
    runuser -u crazychess -- python3 -c 'import ssl; ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain("/etc/crazychess/server.crt","/etc/crazychess/server.key")'
    if [[ ! -s /etc/crazychess/public-host ]]; then
        host=$(hostname -I | awk '{print $1}')
        printf '%s\n' "${host:-127.0.0.1}" > /etc/crazychess/public-host
    fi
    previous=$(readlink /opt/crazychess/current || true)
    ln -sfnT "$target" /opt/crazychess/current.next
    mv -Tf /opt/crazychess/current.next /opt/crazychess/current
    ln -sfnT /opt/crazychess/current/crazychess /usr/local/bin/crazychess
    install -m 0644 "$target/crazychess.service" /etc/systemd/system/crazychess.service
    systemctl daemon-reload
    systemctl enable crazychess.service
    if [[ "$previous" != "$target" ]] || ! systemctl is-active --quiet crazychess; then
        systemctl restart crazychess
    fi
    local ready=0
    for _ in {1..15}; do
        if python3 -c 'import socket,ssl; c=ssl.create_default_context(cafile="/etc/crazychess/server.crt"); c.check_hostname=False; c.wrap_socket(socket.create_connection(("127.0.0.1",7348),1)).close()' 2>/dev/null; then ready=1; break; fi
        sleep 1
    done
    if (( ! ready )); then
        journalctl -u crazychess -n 15 --no-pager
        if [[ -n "$previous" && "$previous" != "$target" ]]; then
            ln -sfnT "$previous" /opt/crazychess/current
            install -m 0644 "$previous/crazychess.service" /etc/systemd/system/crazychess.service
            systemctl daemon-reload; systemctl restart crazychess
        fi
        return 1
    fi
    echo 'Готово. Меню: sudo crazychess. Входящие подключения: TCP 7348.'
    echo 'Адрес для игры (для VPS за NAT задайте внешний адрес через sudo crazychess host ДОМЕН):'
    /usr/local/bin/crazychess address
}
install_server "$@"
