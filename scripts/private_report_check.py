"""Local-only evidence collection, never a self-generated accuracy benchmark.

Passwords are read without echo, are never written, and are never sent to AI.
Outputs belong only in the ignored private directory. Review raw pages independently.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import sys
from pathlib import Path

import fitz


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))
    from app.parser import (
        PDFPasswordError,
        UnsupportedReportError,
        _extract_pages,
        _reader,
        parse_pdf,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--output", type=Path, default=Path("tests/private/phase1"))
    parser.add_argument("--raw-only", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    private = (root / "tests/private").resolve()
    if not output.is_relative_to(private):
        parser.error("输出必须位于已忽略的 tests/private 内")
    for _ in range(2):
        password = getpass.getpass("PDF password (hidden): ")
        try:
            reader = _reader(args.pdf, password)
            if args.raw_only:
                with fitz.open(args.pdf) as document:
                    if document.needs_pass:
                        document.authenticate(password)
                    for index, page in enumerate(document):
                        text = reader.pages[index].extract_text() or ""
                        if len(text.strip()) < 80:
                            print(
                                f"Sparse page {index + 1}; text={len(text)}; "
                                f"images={len(page.get_images())}"
                            )
                return 0
            pages = _extract_pages(args.pdf, password, reader)
            report = parse_pdf(args.pdf, password, "private-source")
            break
        except PDFPasswordError:
            print("Password not accepted; retry without logging it.")
        except UnsupportedReportError:
            print("Source needs OCR verification; no completeness claim.")
            return 2
        except Exception:
            print("Private extraction failed; no evidence was certified. Check parser tests.")
            return 3
    else:
        return 1
    digest = hashlib.sha256(args.pdf.read_bytes()).hexdigest()
    target = output / digest[:16]
    target.mkdir(parents=True, exist_ok=True)
    evidence = {
        "notice": "Private parser candidate, not independently verified truth",
        "source_sha256": digest,
        "pages": [{"page": index + 1, "text": text} for index, text in enumerate(pages)],
        "parsed": {
            "summary": report.summary,
            "policies": report.policies,
            "schedules": report.schedules,
            "issues": report.issues,
        },
    }
    (target / "candidate-evidence.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with fitz.open(args.pdf) as document:
        if document.needs_pass:
            document.authenticate(password)
        selected = {
            index
            for index, text in enumerate(pages)
            if "有效保单件数" in text
            or "月度交费备忘录" in text
            or any(index + 1 in row.get("source_pages", []) for row in report.schedules)
        }
        selected.update(number - 1 for number in pages.unverified_ocr_pages)
        for index in sorted(selected):
            document[index].get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).save(
                target / f"source-page-{index + 1}.png"
            )
    del password
    print(f"Private evidence collected: {len(pages)} pages; {len(report.policies)} policies.")
    print("No accuracy claim. Independently compare rendered pages and enter reviewed labels.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
