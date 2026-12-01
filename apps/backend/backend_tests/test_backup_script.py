from __future__ import annotations

import importlib.util
import io
import sqlite3
import tarfile
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "backup.py"


@pytest.fixture
def backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("nexus_backup_script", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(
        mod, "AREAS", {"backend": tmp_path / "state" / "backend", "bridge": tmp_path / "state" / "bridge"}
    )
    return mod


def _fill(mod: ModuleType) -> None:
    be, br = mod.AREAS["backend"], mod.AREAS["bridge"]
    be.mkdir(parents=True)
    (br / "profiles" / "default").mkdir(parents=True)
    (be / "secret.key").write_text("secret")
    (br / "api-token").write_text("token")
    (br / "profiles" / "default" / "Cookies").write_text("cookie jar")
    with sqlite3.connect(be / "nexus.db") as db:
        db.execute("create table t(x)")
        db.execute("insert into t values (42)")


def test_backup_is_private_consistent_and_leaves_browser_profiles_out(backup: ModuleType, tmp_path: Path) -> None:
    _fill(backup)
    archive = backup.create(tmp_path / "out", with_profiles=False)
    assert archive.stat().st_mode & 0o777 == 0o600
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert "backend/secret.key" in names and "backend/nexus.db" in names and "bridge/api-token" in names
    assert not any("profiles" in n for n in names)
    with tarfile.open(backup.create(tmp_path / "out2", with_profiles=True)) as tar:
        assert any(n.endswith("Cookies") for n in tar.getnames())


def test_restore_brings_the_data_back_and_refuses_to_overwrite_without_force(
    backup: ModuleType, tmp_path: Path
) -> None:
    _fill(backup)
    archive = backup.create(tmp_path / "out", with_profiles=False)
    with pytest.raises(SystemExit):
        backup.restore(archive, force=False)  # the folders are not empty
    (backup.AREAS["backend"] / "nexus.db").unlink()
    backup.restore(archive, force=True)
    with sqlite3.connect(backup.AREAS["backend"] / "nexus.db") as db:
        assert db.execute("select x from t").fetchone() == (42,)
    assert (backup.AREAS["backend"] / "secret.key").stat().st_mode & 0o777 == 0o600


def test_restore_rejects_paths_that_escape(backup: ModuleType, tmp_path: Path) -> None:
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as tar:
        info = tarfile.TarInfo("backend/../../escape.txt")
        info.size = 3
        tar.addfile(info, io.BytesIO(b"bad"))
    with pytest.raises(SystemExit):
        backup.restore(evil, force=True)
    assert not (tmp_path / "escape.txt").exists()
