"""CI-only container smoke checks with fictional customers and synthetic PDFs."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

BASE_URL = "http://127.0.0.1:8000"


def synthetic_report_pdf(*, reported_premium: str = "3,603.60") -> bytes:
    """Generate a text-layer PDF without host font files or OCR."""
    pages = [
        """CI 合成保单报告（所有人物与保单均为虚构）
客户姓名:合成客户甲
2026-11-01 09:00:00
2件 有效保单件数
1件 仅作为投保人
0件 仅作为被保人
1件 作为投保人和被保人
3.000075万元 累计已交保费
现金价值 1.50003万元
账户价值 0.000000万元
累计红利 0.000000万元
保障责任汇总 保障金额-一级
身故责任 300000.00
医疗责任 200000.00
豁免 否""",
        """保单明细
保单号:T100**0001 合成保险
保单号:T200**0002 合成保险
个人
主险 合成终身寿险甲 身故受益人法定
• 被保人:合成客户甲 • 投保人:合成客户甲
• 险种类别:人寿保险
• 生效日期:2026-01-01 • 满期日期:终身
• 交费频率:月交 • 交费期间:10年
已交保费:10000.25
现金价值:7000.10
账户价值:0.00
个人
主险 合成医疗保险乙 身故受益人法定
• 被保人:合成家属乙 • 投保人:合成客户甲
• 险种类别:健康-医疗保险
• 生效日期:2026-01-01 • 满期日期:2036-01-01
• 交费频率:月交 • 交费期间:10年
已交保费:20000.50
现金价值:8000.20
账户价值:0.00""",
        f"月度交费备忘录\n未来1年的月度待交费金额合计为 {reported_premium}元\n"
        + "\n".join(
            f"{(2026 * 12 + 10 + offset) // 12}年"
            f"{(2026 * 12 + 10 + offset) % 12 + 1}月\n"
            "T100**0001 100.10\nT200**0002 200.20\n月度合计 300.30"
            for offset in range(12)
        ),
    ]
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    output = BytesIO()
    document = Canvas(output, pagesize=(595, 842), invariant=1)
    for page in pages:
        document.setFont("STSong-Light", 10)
        for index, line in enumerate(page.splitlines()):
            document.drawString(36, 806 - index * 15, line)
        document.showPage()
    document.save()
    return output.getvalue()

def _upload(client: httpx.Client, content: bytes = b"%PDF-1.7\ninvalid") -> dict:
    response = client.post(
        "/api/v1/review-jobs",
        headers={"X-Policy-Review-Consent": "privacy-v2"},
        files={"files": ("synthetic.pdf", content, "application/pdf")},
    )
    response.raise_for_status()
    return response.json()


def _wait_job(client: httpx.Client, job_id: str, expected: str) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/review-jobs/{job_id}")
        response.raise_for_status()
        state = response.json()
        status = state["status"]
        if status == expected:
            return state
        assert status in {"queued", "processing"}, f"Unexpected job status: {status}"
        time.sleep(0.2)
    raise AssertionError(f"Job did not reach {expected} within 30 seconds")


def _wait_cleanup(directory: Path) -> None:
    # The job commits its terminal state before finally removing uploaded files.
    deadline = time.monotonic() + 5
    while directory.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not directory.exists(), "Synthetic upload was not removed"


def exercise_successful_review(client: httpx.Client, temp_dir: Path) -> None:
    """Run the same real-parser business checks in pytest and the CI container."""
    job = _upload(client, synthetic_report_pdf(reported_premium="3,653.60"))
    assert job["status"] == "awaiting_password"
    assert len(job["files"]) == 1
    unlock = client.post(
        f"/api/v1/review-jobs/{job['id']}/unlock",
        json={"passwords": {job["files"][0]["id"]: ""}},
    )
    unlock.raise_for_status()
    state = _wait_job(client, job["id"], "completed")
    assert state["progress"] == 100 and state["error"] is None and state["review_id"]
    _wait_cleanup(temp_dir / job["id"])

    url = f"/api/v1/reviews/{state['review_id']}"
    response = client.get(url)
    response.raise_for_status()
    review = response.json()
    assert review["status"] == "draft" and review["snapshot_id"] is None
    assert review["schema_version"] == 2 and review["source_count"] == 1
    assert review["customer_name"] == "合成客户甲"
    summary = review["summary"]
    assert summary["policy_count"] == len(review["policies"]) == 2
    assert summary["total_paid"] == 30000.75 and summary["cash_value"] == 15000.30
    assert {p["policy_number"] for p in review["policies"]} == {"T100**0001", "T200**0002"}
    assert len(review["schedules"]) == 12
    assert sum(Decimal(str(s["amount"])) for s in review["schedules"]) == Decimal("3603.60")
    assert summary["next_year_premium"] == 3653.60
    initial = summary["premium_reconciliation"]
    assert initial["status"] == "source_inconsistent" and initial["difference"] == 50
    assert initial["selected_basis"] is None and initial["requires_confirmation"] is True
    assert [issue["code"] for issue in review["issues"]] == ["PREMIUM_SCHEDULE_MISMATCH"]
    assert review["issues"][0]["resolved"] is False
    assert client.post(f"{url}/exports", json={"format": "pdf"}).status_code == 409
    assert client.post(
        f"{url}/confirm", headers={"If-Match": str(review["revision"])}
    ).status_code == 409

    note = "CI synthetic verification: adopt all twelve monthly rows."
    response = client.patch(
        f"{url}/draft",
        json={
            "schema_version": 2,
            "revision": review["revision"],
            "premium_reconciliation": {
                "selected_basis": "schedule",
                "confirmation_note": note,
            },
        },
    )
    response.raise_for_status()
    updated = response.json()
    assert updated["revision"] == review["revision"] + 1
    response = client.get(url)
    response.raise_for_status()
    persisted = response.json()
    assert persisted["revision"] == updated["revision"]
    assert persisted["summary"] == updated["summary"]
    summary = persisted["summary"]
    assert summary["reported_next_year_premium"] == 3653.60
    assert summary["calculated_next_year_premium"] == summary["next_year_premium"] == 3603.60
    decision = summary["premium_reconciliation"]
    assert decision["reported_total"] == 3653.60 and decision["schedule_total"] == 3603.60
    assert decision["difference"] == 50 and decision["status"] == "source_inconsistent"
    assert decision["selected_basis"] == "schedule" and decision["selected_premium"] == 3603.60
    assert decision["requires_confirmation"] is False
    assert decision["confirmation_note"] == note
    assert decision["confirmed_by"] and decision["confirmed_at"]
    assert len(persisted["issues"]) == 1 and persisted["issues"][0]["resolved"] is True
    assert persisted["issues"][0]["resolved_by"] == decision["confirmed_by"]

    response = client.post(f"{url}/confirm", headers={"If-Match": str(persisted["revision"])})
    response.raise_for_status()
    confirmed = response.json()
    assert confirmed["status"] == "confirmed" and confirmed["snapshot_id"]
    assert confirmed["revision"] == persisted["revision"] + 1
    response = client.get(url)
    response.raise_for_status()
    saved = response.json()
    assert saved["status"] == "confirmed" and saved["snapshot_id"] == confirmed["snapshot_id"]
    assert saved["revision"] == confirmed["revision"]
    assert saved["summary"] == persisted["summary"]

    pdf = client.post(f"{url}/exports", json={"format": "pdf"})
    pdf.raise_for_status()
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert 'filename="policy-review.pdf"' in pdf.headers["content-disposition"]
    assert pdf.content.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(pdf.content))
    assert len(reader.pages) > 0
    text = re.sub(r"\s+", "", "".join(page.extract_text() or "" for page in reader.pages))
    for expected in ("合成客户甲", "T100**0001", "T200**0002", confirmed["snapshot_id"]):
        assert expected in text
    # Current report presentation rounds to whole yuan; JSON above checks cents.
    assert "未来一年待交¥3,604" in text
    assert "正式采用逐月明细合计" in text

    png = client.post(f"{url}/exports", json={"format": "png"})
    png.raise_for_status()
    assert png.headers["content-type"].startswith("image/png")
    with Image.open(BytesIO(png.content)) as image:
        assert image.format == "PNG" and image.width == 1600 and image.height > 0
        image.verify()

    html = client.post(f"{url}/exports", json={"format": "html", "password": "synthetic-only"})
    html.raise_for_status()
    assert html.headers["content-type"].startswith("text/html")
    assert b"AES-GCM" in html.content and b"Content-Security-Policy" in html.content
    assert "合成客户甲".encode() not in html.content
    assert b"T100**0001" not in html.content and b"T200**0002" not in html.content
    match = re.search(r"const payload=(\{.*?\});const dec=", html.text)
    assert match is not None
    payload = json.loads(match.group(1))
    key = hashlib.pbkdf2_hmac(
        "sha256", b"synthetic-only", base64.b64decode(payload["salt"]),
        payload["iterations"], dklen=32,
    )
    data = json.loads(AESGCM(key).decrypt(
        base64.b64decode(payload["nonce"]), base64.b64decode(payload["ciphertext"]), None,
    ))
    assert data["snapshotId"] == confirmed["snapshot_id"]
    assert data["customerName"] == "合成客户甲"
    assert data["summary"]["next_year_premium"] == 3603.60
    assert data["summary"]["premium_reconciliation"]["selected_basis"] == "schedule"


def main() -> int:
    # Keep importing the PDF helper safe: no app configuration or database at import time.
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import ReviewJob
    from app.services import sweep_temp_storage

    settings = get_settings()
    assert not settings.ai_feature_enabled and not settings.integration_enabled
    with httpx.Client(base_url=BASE_URL, timeout=30, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={
                "username": os.environ["APP_ADMIN_USERNAME"],
                "password": os.environ["APP_ADMIN_PASSWORD"],
            },
        )
        login.raise_for_status()
        # Production cookies are Secure. The smoke test reaches the container's
        # private HTTP socket directly, so forward the signed cookie explicitly.
        client.headers["Cookie"] = login.headers["set-cookie"].split(";", 1)[0]

        failed_job = _upload(client)
        file_id = failed_job["files"][0]["id"]
        unlock = client.post(
            f"/api/v1/review-jobs/{failed_job['id']}/unlock",
            json={"passwords": {file_id: ""}},
        )
        unlock.raise_for_status()
        _wait_job(client, failed_job["id"], "failed")
        _wait_cleanup(settings.temp_dir / failed_job["id"])

        exercise_successful_review(client, settings.temp_dir)
        abandoned_job = _upload(client)
        abandoned_dir = settings.temp_dir / abandoned_job["id"]
        assert abandoned_dir.exists()

    with SessionLocal() as db:
        row = db.get(ReviewJob, abandoned_job["id"])
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        sweep_temp_storage(db, settings)
    # A concurrent maintenance sweep may have removed it first; check the target,
    # not a global counter, and avoid reusing SQLAlchemy's identity-map cache.
    with SessionLocal() as db:
        assert db.get(ReviewJob, abandoned_job["id"]) is None
    _wait_cleanup(abandoned_dir)
    print("CI API container smoke passed: invalid PDF, success/confirm/exports, cleanup.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
