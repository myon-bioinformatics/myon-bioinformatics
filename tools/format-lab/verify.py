"""Verify a workspace or PPTX benchmark receipt (Python 3.12+).

Workspace: python verify.py workspace.json
PPTX: python verify.py benchmark.json --source slides.md --pages slide-1.png slide-2.png
"""
import argparse
import base64
import binascii
import hashlib
import json
import re
from pathlib import Path


STATES = {"passed", "failed", "not_run", "page_count_mismatch"}
SHA256 = re.compile(r"[a-f0-9]{64}")
PAGE = re.compile(r"slide-([0-9]+)\.png")


def is_sha256(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def pptx_stages(report):
    """Interpret parent-owned receipt schemas without claiming final rendering."""
    if not isinstance(report, dict):
        raise ValueError("expected a JSON object")
    deck = type(report.get("bytes")) is int and report["bytes"] > 0 and is_sha256(report.get("pptx_sha256"))
    inspected = isinstance(report.get("slides"), list) and bool(report["slides"])
    pages = report.get("preview_pages")
    schema, exit_code = report.get("schema"), report.get("exit_code")
    if type(exit_code) is not int or exit_code < 0:
        raise ValueError("invalid exit code")
    if schema == "format-lab-pptx/1":
        generation = "passed" if deck else "failed" if exit_code else "not_run"
        inspection = "passed" if deck and inspected else "not_run"
        rendering = ("not_run" if inspection != "passed" else "failed" if report.get("preview_error")
                     else "passed" if isinstance(pages, list) and pages else "not_run")
    elif schema == "format-lab-pptx/2":
        stage_records = [report.get(key) for key in ("generation", "inspection", "rendering")]
        if not all(isinstance(record, dict) and isinstance(record.get("status"), str)
                   and record["status"] in STATES for record in stage_records):
            raise ValueError("invalid stage status")
        generation, inspection, rendering = (record["status"] for record in stage_records)
        if "page_count_mismatch" in (generation, inspection):
            raise ValueError("invalid generation or inspection status")
    else:
        raise ValueError("unknown PPTX report schema")
    if (generation == "passed" and not deck) or (inspection == "passed" and (generation != "passed" or not inspected)):
        raise ValueError("missing generation or inspection evidence")
    if rendering == "passed":
        if exit_code or inspection != "passed" or (schema.endswith("/2") and report["rendering"].get("requested") is not True):
            raise ValueError("inconsistent rendering evidence")
        if not isinstance(pages, list) or len(pages) != len(report["slides"]):
            rendering = "page_count_mismatch"
        else:
            for index, entry in enumerate(pages, 1):
                name = entry.get("file") if isinstance(entry, dict) else None
                match = PAGE.fullmatch(name) if isinstance(name, str) else None
                if not match or int(match[1]) != index or not is_sha256(entry.get("sha256")):
                    raise ValueError("invalid page index or SHA-256")
    return {"generation": generation, "inspection": inspection, "rendering": rendering}


def verify_pptx(report, source_sha256, page_digests):
    """Verify exact inputs and page hashes, independent of selection order.

    This is an integrity receipt, not a PNG decode or visual rendering test.
    The caller obtains hashes from actual source/PNG bytes, not from the report.
    """
    stages = pptx_stages(report)
    if stages["rendering"] != "passed":
        return {**stages, "match": False, "pages": [], "reason": stages["rendering"]}
    if not is_sha256(source_sha256) or source_sha256 != report.get("source_sha256"):
        return {**stages, "match": False, "pages": [], "reason": "source_sha256_mismatch"}
    expected = {entry["file"] for entry in report["preview_pages"]}
    if not expected.issubset(page_digests):
        return {**stages, "match": False, "pages": [], "reason": "missing_png"}
    if set(page_digests) != expected:
        return {**stages, "match": False, "pages": [], "reason": "unexpected_png"}
    if any(page_digests[entry["file"]] != entry["sha256"] for entry in report["preview_pages"]):
        return {**stages, "match": False, "pages": [], "reason": "png_sha256_mismatch"}
    return {**stages, "match": True, "pages": [entry["file"] for entry in report["preview_pages"]]}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_report_files(report, source, pages):
    hashes = {}
    for path in pages:
        if path.name in hashes:
            raise ValueError("duplicate PNG name")
        with path.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"not a PNG: {path.name}")
            stream.seek(0)
            hashes[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return verify_pptx(report, digest(source), hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--source", type=Path, help="PPTX benchmark's original Markdown")
    parser.add_argument("--pages", type=Path, nargs="+", default=[], help="PPTX benchmark PNGs (any selection order)")
    args = parser.parse_args()
    data = json.loads(args.workspace.read_text(encoding="utf-8"))
    if isinstance(data, dict) and data.get("schema") in {"format-lab-pptx/1", "format-lab-pptx/2"}:
        if args.source is None:
            parser.error("PPTX verification requires --source")
        try:
            result = verify_report_files(data, args.source, args.pages)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False))
        return int(not result["match"])
    if args.source is not None or args.pages:
        parser.error("--source/--pages are only for PPTX benchmark receipts")
    if data.get("version") != 1 or not data.get("documents"):
        parser.error("expected a version 1 workspace with at least one document")
    failures = 0
    for document in data["documents"]:
        original = document["source"].encode("utf-8")
        try:
            restored = base64.b64decode(document["base64"], validate=True)
            matched = restored == original
        except (binascii.Error, ValueError):
            matched = False
        print(json.dumps({"name": document["name"], "bytes": len(original),
                          "match": matched}, ensure_ascii=False))
        failures += not matched
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

