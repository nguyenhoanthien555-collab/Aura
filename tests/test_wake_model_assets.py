"""Pinned model bootstrap cannot overwrite or escape its asset directory."""
import importlib.util
from pathlib import Path
import zipfile
import pytest


def bootstrap():
    path = Path(__file__).resolve().parents[1] / "scripts/fetch_wake_model.py"
    assert path.is_file(), "Offline wake model bootstrap has not been implemented"
    spec = importlib.util.spec_from_file_location("fetch_wake_model", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_safe_archive_extracts_only_expected_model_root(tmp_path):
    module = bootstrap()
    archive = tmp_path / "model.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("model/am/final.mdl", "weights")
    module.unpack_model(archive, tmp_path / "assets", "model")
    assert (tmp_path / "assets/am/final.mdl").read_text() == "weights"


@pytest.mark.parametrize("entry", ["model/../../outside", "model/C:/outside", "/outside", "other/model"])
def test_archive_path_escape_is_refused_before_writing(tmp_path, entry):
    module = bootstrap()
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("model/good", "good")
        z.writestr(entry, "bad")
    with pytest.raises(ValueError): module.unpack_model(archive, tmp_path / "assets", "model")
    assert not (tmp_path / "assets/good").exists()


def test_existing_different_asset_is_never_overwritten(tmp_path):
    module = bootstrap()
    target = tmp_path / "assets"; target.mkdir()
    (target / "file").write_text("keep")
    archive = tmp_path / "model.zip"
    with zipfile.ZipFile(archive, "w") as z: z.writestr("model/file", "different")
    with pytest.raises(ValueError): module.unpack_model(archive, target, "model")
    assert (target / "file").read_text() == "keep"
