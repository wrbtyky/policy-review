from __future__ import annotations

import builtins
import hashlib
import json
import sys

import fitz
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from scripts import private_blind_review as blind


@pytest.fixture(scope="module")
def originals(tmp_path_factory):
    root = tmp_path_factory.mktemp("synthetic-blind-source")
    plain = root / "synthetic-source.pdf"
    document = canvas.Canvas(str(plain), pagesize=(300, 400))
    for page in (1, 2):
        document.setFont("Helvetica", 16)
        document.drawString(30, 350, f"ORIGINAL SOURCE PAGE {page}")
        document.setFont("Helvetica", 11)
        document.drawString(30, 315, "Raw total: 101.01")
        document.showPage()
    document.save()
    protected = root / "synthetic-locked-source.pdf"
    writer = PdfWriter(clone_from=PdfReader(plain))
    writer.encrypt("sample-only-123", algorithm="AES-256")
    writer.write(protected)
    return plain, protected


def test_blind_bundle_contains_all_raw_pages_and_no_candidate_answers(
    originals, tmp_path, monkeypatch
):
    private = tmp_path / "private"
    original_import = builtins.__import__

    def reject_policy_parser(name, *args, **kwargs):
        if name == "app.parser":
            raise AssertionError("Blind review must not import the policy parser")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_policy_parser)
    target = blind.create_blind_bundle(
        originals[1], "sample-only-123", private / "blind", private_root=private
    )
    manifest = json.loads((target / "source-manifest.json").read_text(encoding="utf-8"))
    template = json.loads((target / "review-template.json").read_text(encoding="utf-8"))
    assert manifest["page_count"] == 2
    assert manifest["source_sha256"] == hashlib.sha256(originals[1].read_bytes()).hexdigest()
    assert manifest["status"] == "unreviewed"
    assert [page["page"] for page in manifest["pages"]] == [1, 2]
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == digest
    for page in manifest["pages"]:
        with Image.open(target / page["image"]) as image:
            assert image.size == (450, 600)
            image.verify()
    assert template["recordType"] == "blank_template_not_evidence"
    assert template["status"] == "not_reviewed"
    assert template["holdout_declaration"] is None
    assert all(value is None for value in template["independent_review"].values())
    assert template["overview"]["total_paid"] is None
    assert template["policy_rows"] == template["monthly_premium_rows"] == []
    assert not list(target.glob("*.pdf"))
    assert not (target / "candidate-evidence.json").exists()
    for file in target.glob("*.json"):
        text = file.read_text(encoding="utf-8")
        assert "sample-only-123" not in text
        assert originals[1].name not in text
        assert '"parsed"' not in text


def test_bad_password_does_not_publish_or_create_output(originals, tmp_path):
    private = tmp_path / "private"
    with pytest.raises(blind.BlindReviewPasswordError):
        blind.create_blind_bundle(originals[1], "wrong", private, private_root=private)
    assert not private.exists()


def test_output_outside_private_root_is_rejected(originals, tmp_path):
    with pytest.raises(ValueError, match="PRIVATE_OUTPUT_REQUIRED"):
        blind.create_blind_bundle(
            originals[0], "", tmp_path / "public", private_root=tmp_path / "private"
        )
    assert not (tmp_path / "public").exists()


def test_render_failure_removes_partial_bundle(originals, tmp_path, monkeypatch):
    private = tmp_path / "private"
    original_render = fitz.Page.get_pixmap

    def fail_on_second_page(page, *args, **kwargs):
        if page.number == 1:
            raise ValueError("synthetic rendering failure")
        return original_render(page, *args, **kwargs)

    monkeypatch.setattr(fitz.Page, "get_pixmap", fail_on_second_page)
    with pytest.raises(ValueError, match="synthetic rendering failure"):
        blind.create_blind_bundle(originals[0], "", private, private_root=private)
    assert list(private.iterdir()) == []


def test_source_change_during_render_is_rejected(originals, tmp_path, monkeypatch):
    private = tmp_path / "private"
    original_digest = blind.file_sha256
    calls = 0

    def changed_digest(path):
        nonlocal calls
        if path == originals[0]:
            calls += 1
            if calls == 2:
                return "0" * 64
        return original_digest(path)

    monkeypatch.setattr(blind, "file_sha256", changed_digest)
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        blind.create_blind_bundle(originals[0], "", private, private_root=private)
    assert list(private.iterdir()) == []


def test_repeated_packages_never_overwrite_previous_material(originals, tmp_path):
    private = tmp_path / "private"
    first = blind.create_blind_bundle(originals[0], "", private, private_root=private)
    before = (first / "review-template.json").read_bytes()
    second = blind.create_blind_bundle(originals[0], "", private, private_root=private)
    assert first != second
    assert (first / "review-template.json").read_bytes() == before
    assert len(list(private.iterdir())) == 2


def test_cli_uses_hidden_input_and_never_prints_sensitive_exception(
    originals, tmp_path, monkeypatch, capsys
):
    private = tmp_path / "private"
    monkeypatch.setattr(blind, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(blind, "PRIVATE_ROOT", private)
    monkeypatch.setattr(sys, "argv", ["private_blind_review.py", str(originals[1])])
    monkeypatch.setattr(blind.getpass, "getpass", lambda _: "sample-only-123")

    def fail(*args, **kwargs):
        raise ValueError("synthetic-private-value-do-not-print")

    monkeypatch.setattr(blind, "create_blind_bundle", fail)
    assert blind.main() == 3
    message = capsys.readouterr().out
    assert "synthetic-private-value-do-not-print" not in message
    assert "sample-only-123" not in message
    assert str(originals[1]) not in message


def test_cli_retries_wrong_password_without_saving_it(originals, tmp_path, monkeypatch, capsys):
    private = tmp_path / "private"
    monkeypatch.setattr(blind, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(blind, "PRIVATE_ROOT", private)
    monkeypatch.setattr(sys, "argv", ["private_blind_review.py", str(originals[1])])
    passwords = iter(["wrong", "sample-only-123"])
    monkeypatch.setattr(blind.getpass, "getpass", lambda _: next(passwords))
    assert blind.main() == 0
    message = capsys.readouterr().out
    assert "密码不正确" in message
    assert "sample-only-123" not in message
    assert str(originals[1]) not in message
    assert len(list((private / "blind").iterdir())) == 1
