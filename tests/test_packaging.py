"""Prüft, dass sich das Repository über HACS / den HA-Marketplace installieren lässt."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "battery_storage_manager"


def test_hacs_json_liegt_im_hauptverzeichnis():
    """Der Marketplace lädt hacs.json nur aus dem Hauptverzeichnis des Tags."""
    data = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert data["name"] == "Battery Storage Manager"
    assert not (COMPONENT / "hacs.json").exists()


def test_versionsnummern_stimmen_ueberein():
    version = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))["version"]
    init = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.search(r'CARD_VERSION = "([^"]+)"', init).group(1) == version
    assert f"version-{version}-blue" in readme
