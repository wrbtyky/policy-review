#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ ${EUID:-$(id -u)} -eq 0 ]] || { echo "请使用 sudo 运行" >&2; exit 1; }

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
command -v restic >/dev/null || { echo "请先安装 restic：sudo apt install restic" >&2; exit 69; }
install -d -m 0700 /etc/policy-review /var/lib/policy-review-backup /var/backups/policy-review
install -m 0755 "$SCRIPT_DIR/policy-review-backup" /usr/local/sbin/policy-review-backup
install -d -m 0755 /usr/local/lib/policy-review
install -m 0644 "$SCRIPT_DIR/snapshot_policy.py" /usr/local/lib/policy-review/snapshot_policy.py
install -m 0755 "$SCRIPT_DIR/verify_dump.sh" /usr/local/lib/policy-review/verify_dump.sh
install -m 0755 "$SCRIPT_DIR/policy-review-restore-check" /usr/local/sbin/policy-review-restore-check
if [[ ! -f /etc/policy-review/backup.env ]]; then
  install -m 0600 "$SCRIPT_DIR/backup.env.example" /etc/policy-review/backup.env
fi
if [[ ! -f /etc/policy-review/restic-password ]]; then
  openssl rand -base64 48 >/etc/policy-review/restic-password
  chmod 0600 /etc/policy-review/restic-password
fi

cat >/etc/systemd/system/policy-review-backup.service <<'EOF'
[Unit]
Description=Encrypted Policy Review backup
After=docker.service network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/policy-review-backup --reason scheduled
EOF
cat >/etc/systemd/system/policy-review-backup.timer <<'EOF'
[Unit]
Description=Daily encrypted Policy Review backup

[Timer]
OnCalendar=*-*-* 03:20:00
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
EOF
cat >/etc/systemd/system/policy-review-restore-check.service <<'EOF'
[Unit]
Description=Monthly isolated Policy Review restore check
After=docker.service network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/policy-review-restore-check
EOF
cat >/etc/systemd/system/policy-review-restore-check.timer <<'EOF'
[Unit]
Description=Monthly isolated Policy Review restore check

[Timer]
OnCalendar=monthly
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now policy-review-backup.timer policy-review-restore-check.timer
echo "下一步：编辑 /etc/policy-review/backup.env，填写 R2 信息，再手动运行一次备份。"
