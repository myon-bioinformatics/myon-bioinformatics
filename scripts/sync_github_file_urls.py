"""Refresh the cli_args URL formatter shipped inside standalone parent tools."""
import argparse
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("gh_ops.py", "js_adopt.py", "tools/parent_pin_check.py")


def formatter(source):
    node, = (item for item in ast.parse(source).body
             if isinstance(item, ast.FunctionDef) and item.name == "github_file_urls")
    return ast.get_source_segment(source, node)


def sync(check=False):
    canonical = formatter((ROOT / "vendor/cli_args.py").read_text(encoding="utf-8"))
    stale = []
    for filename in TARGETS:
        target = ROOT / filename
        source = target.read_text(encoding="utf-8")
        current = formatter(source)
        if current != canonical:
            stale.append(filename)
            if not check:
                target.write_text(source.replace(current, canonical, 1), encoding="utf-8")
    return stale


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = sync(args.check)
    for filename in stale:
        print(filename)
    raise SystemExit(bool(stale and args.check))
