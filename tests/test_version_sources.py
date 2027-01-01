"""Every file that repeats the version says the same as VERSION."""
import importlib.util
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "set_version", ROOT / "packaging" / "set_version.py")
sv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sv)


def test_all_version_sources_agree():
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert sv.differing(version) == []


def test_set_version_writes_them_all(tmp_path):
    for name in sv.PLACES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    assert len(sv.differing("9.8.7", tmp_path)) == len(sv.PLACES)
    sv.write("9.8.7", tmp_path)
    assert sv.differing("9.8.7", tmp_path) == []
    info = (tmp_path / "packaging/version_info.txt").read_text()
    assert info.count("(9, 8, 7, 0)") == 2


def test_setup_exe_has_its_own_name():
    spec = (ROOT / "puck_dynasty_setup.spec").read_text(encoding="utf-8")
    assert "packaging/setup_version_info.txt" in spec
    info = (ROOT / "packaging/setup_version_info.txt").read_text()
    assert "PuckDynastySetup.exe" in info
