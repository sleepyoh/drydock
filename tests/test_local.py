from drydock import local


def test_disk_time(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "FOLDER", tmp_path)
    assert local.disk_time() is None
    (tmp_path / "bootable.img").touch()
    assert local.disk_time().tzinfo


def test_build_also_rechunks():
    command = local.build_command()
    assert command[:2] == ["sh", "-c"]
    assert command[2].index("build") < command[2].index("rechunk")
