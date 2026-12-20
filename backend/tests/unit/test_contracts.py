import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_packaged_anchors_match_contract():
    a = json.loads((ROOT / "contracts" / "nh44_anchors.json").read_text(encoding="utf-8"))
    b = json.loads((ROOT / "backend" / "src" / "core" / "nh44_anchors.json").read_text(encoding="utf-8"))
    c = json.loads((ROOT / "frontend" / "src" / "data" / "nh44_anchors.json").read_text(encoding="utf-8"))
    assert a == b
    assert a == c
