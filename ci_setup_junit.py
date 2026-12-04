"""Write separate JUnit evidence from observed CI job/step outcomes."""

import argparse
import os
from pathlib import Path
from xml.etree import ElementTree as ET


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, epilog="SETUP_OUTCOMES holds one 'step=outcome' per line.")
    parser.add_argument("phase", help="setup phase; the suite is ci.setup.PHASE")
    parser.add_argument("destination", help="JUnit XML file to write")
    parser.add_argument("--suite-name", help="Explicit suite identity for downstream CI")
    parser.add_argument("--error-type", choices=("SetupError", "CIJobError", "EvidenceMissing"),
                        default="SetupError", help="Observed CI failure category; never a product-test assertion")
    args = parser.parse_args(argv)
    phase, destination = args.phase, args.destination
    suite_name = args.suite_name if args.suite_name is not None else f"ci.setup.{phase}"
    if not suite_name.strip():
        raise ValueError("Empty suite name")
    suite = ET.Element("testsuite", name=suite_name)
    errors = skipped = 0
    names: set[str] = set()
    for line in os.environ["SETUP_OUTCOMES"].splitlines():
        step, outcome = line.split("=", 1)
        step = step.strip()
        if not step or step in names:
            raise ValueError("Empty or duplicate setup step name")
        names.add(step)
        case = ET.SubElement(suite, "testcase", classname=suite_name, name=step)
        if outcome == "failure":
            errors += 1
            ET.SubElement(case, "error", type=args.error_type, message=f"{step} failed")
        elif outcome in ("", "skipped", "cancelled"):
            skipped += 1
            ET.SubElement(case, "skipped", message=outcome or "not run")
        elif outcome != "success":
            raise ValueError(f"Unexpected setup outcome: {outcome!r}")
    if not len(suite):
        raise ValueError("No setup outcomes to report")
    suite.attrib.update(tests=str(len(suite)), errors=str(errors), failures="0", skipped=str(skipped))
    report = Path(destination)
    report.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(suite).write(report, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    main()
