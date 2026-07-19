#!/usr/bin/env bash
set -euo pipefail
umask 077

[[ ${EUID:-$(id -u)} -eq 0 ]] || { echo "请使用 sudo 运行" >&2; exit 1; }
PUBLIC_KEY_FILE=${1:-}
[[ -f $PUBLIC_KEY_FILE ]] || { echo "用法：sudo bash install-deployer.sh /安全路径/deploy_key.pub" >&2; exit 64; }
PUBLIC_KEY=$(tr -d '\r\n' <"$PUBLIC_KEY_FILE")
[[ $PUBLIC_KEY =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+([[:space:]].*)?$ ]] || {
  echo "只接受专用的 Ed25519 公钥" >&2
  exit 65
}

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
id policydeploy >/dev/null 2>&1 || useradd --create-home --home-dir /var/lib/policydeploy --shell /bin/bash policydeploy
RANDOM_PASSWORD=$(openssl rand -hex 32)
usermod --password "$(openssl passwd -6 "$RANDOM_PASSWORD")" policydeploy
unset RANDOM_PASSWORD

install -o root -g root -m 0755 "$SCRIPT_DIR/policy-review-deploy" /usr/local/libexec/policy-review-deploy
install -o root -g root -m 0755 "$SCRIPT_DIR/policy-review-deploy-gateway" /usr/local/bin/policy-review-deploy-gateway
install -d -o policydeploy -g policydeploy -m 0700 /var/lib/policydeploy/.ssh
{
  printf 'restrict,command="/usr/local/bin/policy-review-deploy-gateway" %s\n' "$PUBLIC_KEY"
} >/var/lib/policydeploy/.ssh/authorized_keys
chown policydeploy:policydeploy /var/lib/policydeploy/.ssh/authorized_keys
chmod 0600 /var/lib/policydeploy/.ssh/authorized_keys

cat >/etc/sudoers.d/policy-review-deployer <<'EOF'
policydeploy ALL=(root) NOPASSWD: /usr/local/libexec/policy-review-deploy *
EOF
chmod 0440 /etc/sudoers.d/policy-review-deployer
visudo -cf /etc/sudoers.d/policy-review-deployer

echo "受限部署账号已安装。该公钥不能获得普通终端，只能调用固定部署程序。"
