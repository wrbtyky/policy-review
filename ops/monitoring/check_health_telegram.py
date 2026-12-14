#!/usr/bin/env python3
"""Health, disk, TLS certificate, and worker monitor with Telegram + dead-man alerts.

Run from cron or systemd timer (zero third-party dependencies).
Environment variables:
  MONITOR_READY_URL      e.g. https://review.example.invalid/api/health/ready
  MONITOR_DISK_PATH      default: /
  MONITOR_MIN_DISK_GB    default: 5
  MONITOR_TLS_HOST       optional hostname for TLS expiry check
  MONITOR_MIN_TLS_DAYS   default: 14
  TELEGRAM_BOT_TOKEN     optional Bot API token for alert notifications
  TELEGRAM_CHAT_ID       optional target chat ID
  HEALTHCHECKS_PING_URL  optional dead-man URL pinged only when all checks pass
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime


def check_ready_endpoint(url: str, timeout: float = 10.0) -> list[str]:
    problems: list[str] = []
    req = urllib.request.Request(url, headers={"User-Agent": "policy-review-monitor/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                problems.append(f"就绪接口状态异常：HTTP {resp.status}")
                return problems
            body = json.loads(resp.read().decode("utf-8"))
            if body.get("status") != "ok":
                problems.append(f"就绪检查未通过：{body.get('status')}")
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        problems.append(f"无法访问就绪接口：{exc}")
    return problems


def check_disk_free(path: str, min_gb: float) -> list[str]:
    usage = shutil.disk_usage(path)
    free_gb = usage.free / (1024**3)
    if free_gb < min_gb:
        return [f"磁盘剩余空间不足：{free_gb:.1f} GiB < {min_gb:.1f} GiB ({path})"]
    return []


def check_tls_expiry(host: str, min_days: int, port: int = 443) -> list[str]:
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls_sock:
                cert = tls_sock.getpeercert()
        not_after = cert.get("notAfter") if cert else None
        if not not_after:
            return ["无法读取 TLS 证书到期时间"]
        expires = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=UTC)
        days_left = (expires - datetime.now(UTC)).days
        if days_left < min_days:
            return [f"TLS 证书即将过期：剩余 {days_left} 天"]
    except (OSError, ValueError, ssl.SSLError) as exc:
        return [f"TLS 证书检查失败：{exc}"]
    return []


def send_telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10):
        pass


def ping_deadman(url: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "policy-review-monitor/1.0"})
    with urllib.request.urlopen(req, timeout=10):
        pass


def run_checks(env: dict[str, str] | None = None) -> list[str]:
    cfg = env if env is not None else dict(os.environ)
    problems: list[str] = []
    ready_url = cfg.get("MONITOR_READY_URL", "").strip()
    if ready_url:
        problems.extend(check_ready_endpoint(ready_url))
    disk_path = cfg.get("MONITOR_DISK_PATH", "/")
    min_disk = float(cfg.get("MONITOR_MIN_DISK_GB", "5"))
    problems.extend(check_disk_free(disk_path, min_disk))
    tls_host = cfg.get("MONITOR_TLS_HOST", "").strip()
    if tls_host:
        min_days = int(cfg.get("MONITOR_MIN_TLS_DAYS", "14"))
        problems.extend(check_tls_expiry(tls_host, min_days))
    return problems


def main() -> int:
    problems = run_checks()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    ping_url = os.getenv("HEALTHCHECKS_PING_URL", "").strip()

    if problems:
        summary = "【衡见保单检视告警】\n" + "\n".join(f"- {item}" for item in problems)
        print(summary, file=sys.stderr)
        if token and chat_id:
            try:
                send_telegram(token, chat_id, summary)
            except OSError as exc:
                print(f"Telegram 告警发送失败: {exc}", file=sys.stderr)
        return 1

    if ping_url:
        try:
            ping_deadman(ping_url)
        except OSError as exc:
            print(f"Dead-man ping 失败: {exc}", file=sys.stderr)
    print("monitor ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
