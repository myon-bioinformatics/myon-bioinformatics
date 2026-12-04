"""Bootstrap the parent's locked CLI provider for checkout tools and tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_cli_args():
    """Load the provider once without installing a package or changing sys.path."""
    import importlib.util
    import sys

    name = "myon_bioinformatics_cli_args"
    source = (ROOT / "vendor/cli_args.py").resolve(strict=True)
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, source)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    provider = sys.modules[name]
    if Path(provider.__file__).resolve() != source:
        raise ImportError("cli_args already loaded from a different source")
    return provider
