"""Bootstrap the parent's locked CLI provider for checkout tools and tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # the parent checkout (this file lives in tools/)


def load_cli_args():
    """vendor/cli_args.py as "myon_bioinformatics_cli_args", loaded and source-checked by its own load_vendored."""
    import runpy, sys

    source = ROOT / "vendor/cli_args.py"
    load = getattr(sys.modules.get("myon_bioinformatics_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
    return load("myon_bioinformatics_cli_args", source)
