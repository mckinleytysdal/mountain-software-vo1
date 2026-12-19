"""The real manifest without its 11,000ers catalogue (D77): the three study peaks only.

Tests written around the three study peaks (fake Avalanche Canada areas, region boxes) use
this, so adding catalogue peaks does not change what they test.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / "data/routes/manifest.toml"


def core_manifest(tmp_path: Path) -> Path:
    text = REAL.read_text(encoding="utf-8")
    core, n = re.subn(r"^peak_lists = .*$", "", text, flags=re.M)
    assert n == 1
    folder = tmp_path / "core_routes"
    folder.mkdir(exist_ok=True)
    (folder / "manifest.toml").write_text(core, encoding="utf-8")
    return folder / "manifest.toml"
