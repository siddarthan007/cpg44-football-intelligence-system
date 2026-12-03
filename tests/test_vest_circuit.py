"""The vest circuit meets every datasheet limit and matches the firmware pins."""

import importlib.util
import sys
import re
from pathlib import Path

spec = importlib.util.spec_from_file_location("check_vest_circuit", Path(__file__).resolve().parents[1] / "scripts" / "check_vest_circuit.py")
check = importlib.util.module_from_spec(spec)
sys.modules["check_vest_circuit"] = check
spec.loader.exec_module(check)


def test_no_electrical_or_pin_failures():
    rep = check.run()
    assert not rep.failures, rep.failures
    assert len(rep.rows) >= 40


def test_readme_pin_table_matches_the_wiring():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    table = readme.split("## Vest wiring")[1].split("## Tests")[0]
    pins = {int(n) for n in re.findall(r"\b\d+\b", re.sub(r"[A-Z]+-?\d+\w*", "", table))}
    for _, gpio, _, _, _ in check.WIRES:
        assert gpio in pins, gpio
