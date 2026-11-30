"""Publish the format lab (PySaiyanWeBoo's ``formatlab`` component) with its CLIs and its offline ZIP into a fresh directory.

The page is PySaiyanWeBoo's: ``component_document("formatlab")`` writes the HTML, the shared stylesheet and the module that binds it, so nothing here
draws or styles it (myon-bioinformatics#419). This folder keeps what runs outside the page: ``inspect_format.py`` (Python and TOML
static checks), ``pptx_bench.py`` (Markdown → PPTX benchmark), ``verify.py`` (the exported workspace) and the vendored js-yaml the
page loads for a YAML check."""
import argparse
import zipfile
from pathlib import Path

import pysaiyanweboo as ui

SOURCE = Path(__file__).resolve().parent
CLIS = {"inspect": "inspect_format.py", "bench": "pptx_bench.py", "verify": "verify.py"}
BESIDE = (*CLIS.values(), "vendor/js-yaml/js-yaml.min.js", "vendor/js-yaml/LICENSE.txt")


def page(*, bundle=True):
    """The format lab's one page; ``bundle`` links the offline ZIP (the ZIP's own copy does not link itself)."""
    return ui.component_document("formatlab", title="🗃️ 形式変換・検証", files={**CLIS, **({"bundle": "format-lab.zip"} if bundle else {})})


def publish(destination):
    destination = Path(destination)
    destination.mkdir(parents=True)
    (destination / "index.html").write_text(page(), encoding="utf-8")
    with zipfile.ZipFile(destination / "format-lab.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.html", page(bundle=False))
        for name in BESIDE:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((SOURCE / name).read_bytes())
            archive.write(target, name)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("destination", type=Path, help="a new folder for index.html, the CLIs and format-lab.zip")
    publish(parser.parse_args().destination)
