"""Local original-page package for human review; never supplies parser answers."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import fitz

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PRIVATE_ROOT = PROJECT_ROOT / "tests/private"


class BlindReviewPasswordError(ValueError):
    pass


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_blind_bundle(
    pdf: Path, password: str, output: Path, *, private_root: Path = PRIVATE_ROOT
) -> Path:
    """Render every source page, atomically publishing an explicitly blank review template."""
    private = private_root.resolve()
    output = output.resolve()
    if not output.is_relative_to(private):
        raise ValueError("PRIVATE_OUTPUT_REQUIRED")
    source_hash = file_sha256(pdf)
    with fitz.open(pdf) as document:
        if document.needs_pass and not document.authenticate(password):
            raise BlindReviewPasswordError("INVALID_PASSWORD")
        if not document.page_count:
            raise ValueError("EMPTY_DOCUMENT")
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".blind-pending-", dir=output) as temporary:
            pending = Path(temporary)
            pending.chmod(0o700)
            pages = []
            for index, page in enumerate(document):
                # A malformed oversized page must fail, not produce a partial 'complete' bundle.
                if page.rect.width * page.rect.height * 1.5**2 > 16_000_000:
                    raise ValueError("PAGE_TOO_LARGE")
                image = pending / f"page-{index + 1:04d}.png"
                page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).save(image)
                pages.append({"page": index + 1, "image": image.name})
            if file_sha256(pdf) != source_hash:
                raise ValueError("SOURCE_CHANGED")
            template = {
                "recordType": "blank_template_not_evidence",
                "source_sha256": source_hash,
                "page_count": document.page_count,
                "status": "not_reviewed",
                "holdout_declaration": None,
                "independent_review": {
                    "first_reviewer": None,
                    "first_reviewed_at": None,
                    "second_reviewer": None,
                    "second_reviewed_at": None,
                    "disagreements_resolved": None,
                },
                "overview": {
                    "report_date": None,
                    "policy_count": None,
                    "total_paid": None,
                    "cash_value": None,
                    "account_value": None,
                    "next_year_premium": None,
                    "source_pages": [],
                },
                "policy_rows": [],
                "monthly_premium_rows": [],
                "exceptions_and_missing_material": [],
            }
            (pending / "review-template.json").write_text(
                json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (pending / "READ-ME.txt").write_text(
                "本机盲审材料包，状态为未复核，不是标准答案。\n"
                "包含原 PDF 的全部页面，不进行保单业务解析、OCR 判断或系统答案填充。\n"
                "先按原页填写事实、页码和原始行；不得查看解析候选、旧 Excel 或旧报告。\n"
                "空白/未知不等于零或确认没有；原报告期间不等于今天状态。\n"
                "逐月金额需记录月份、逐保单行、原月合计及来源页，使用独立表格复算。\n"
                "保单行需记录产品、投被保人、日期、责任、金额、状态及原页证据。\n"
                "再由另一位实务人员复核并记录分歧；没有合同或需求资料时保留待核实。\n"
                "留出样本资格必须由人确认，不能由文件名或本工具自动授予。\n"
                "页面图片含敏感原文且未加密，只在已忽略的本机私密目录保管；"
                "不要提交 Git、发公开群或上传 AI，复核完成后自行安全清理。\n"
                "本包不复制原 PDF、不保存密码、不访问服务器；也不验证人工签名真假。\n",
                encoding="utf-8",
            )
            files = {path.name: file_sha256(path) for path in pending.iterdir()}
            (pending / "source-manifest.json").write_text(
                json.dumps(
                    {
                        "source_sha256": source_hash,
                        "page_count": document.page_count,
                        "status": "unreviewed",
                        "pages": pages,
                        "files": files,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            for path in pending.iterdir():
                path.chmod(0o600)
            target = output / f"{source_hash[:16]}-{uuid4().hex[:12]}"
            if target.exists() or not target.resolve().is_relative_to(private):
                raise ValueError("PRIVATE_OUTPUT_REQUIRED")
            # A same-volume directory rename publishes only fully generated packages.
            pending.rename(target)
            return target


def main() -> int:
    parser = argparse.ArgumentParser(description="仅本机生成未附系统答案的原页盲审包")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--output", type=Path, default=PRIVATE_ROOT / "blind")
    args = parser.parse_args()
    if not PRIVATE_ROOT.resolve().is_relative_to(PROJECT_ROOT.resolve()) or not (
        args.output.resolve().is_relative_to(PRIVATE_ROOT.resolve())
    ):
        parser.error("输出必须位于已忽略的 tests/private 内")
    os.umask(0o077)
    for _ in range(2):
        password = ""
        try:
            password = getpass.getpass("PDF password (hidden): ")
            create_blind_bundle(args.pdf, password, args.output, private_root=PRIVATE_ROOT)
            print("本机盲审包已生成；所有复核字段为空，状态仍为未复核。")
            print("请在指定私密目录查看原始页面；不要把本包当作独立验收通过。")
            return 0
        except BlindReviewPasswordError:
            print("密码不正确，请重新输入；不会记录密码。")
        except Exception:
            # Paths, source names, PDF contents and exception values may contain PII.
            print("盲审包生成失败，没有发布不完整材料；请在本机检查原文件。")
            return 3
        finally:
            del password
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
