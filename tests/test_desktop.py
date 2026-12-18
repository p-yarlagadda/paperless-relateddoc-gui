import pytest
import desktop


def test_install_roundtrip(tmp_path, monkeypatch):
    paths = [tmp_path / name for name in ("service", "menu", "desktop")]
    root = tmp_path / "folder with spaces"
    python = root / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    calls = []
    monkeypatch.setattr(desktop, "ROOT", root)
    monkeypatch.setattr(desktop, "targets", lambda: paths)
    monkeypatch.setattr(desktop, "systemctl", lambda *args: calls.append(args))
    desktop.install()
    desktop.install()
    assert f'ExecStart="{python}"' in paths[0].read_text()
    assert "HOST=127.0.0.1" in paths[0].read_text()
    assert paths[1].read_text() == paths[2].read_text()
    assert paths[2].stat().st_mode & 0o100
    desktop.install(remove=True)
    assert ("stop", desktop.SERVICE) in calls
    assert not any(path.exists() for path in paths)


def test_unmanaged_file(tmp_path, monkeypatch):
    path = tmp_path / "existing"
    path.write_text("Other application")
    monkeypatch.setattr(desktop, "targets", lambda: [path])
    with pytest.raises(ValueError):
        desktop.install()
    assert path.read_text() == "Other application"
