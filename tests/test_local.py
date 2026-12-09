import subprocess

from drydock import local


def test_disk_time(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "FOLDER", tmp_path)
    assert local.disk_time() is None
    (tmp_path / "bootable.img").touch()
    assert local.disk_time().tzinfo


def test_available(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "FOLDER", tmp_path)
    assert not local.available()
    (tmp_path / "Justfile").touch()
    assert local.available()


def test_flavors(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "FOLDER", tmp_path)
    assert local.flavors() == ["kde"]  # no flavors folder
    for name in ("gnome", "template", "kde"):
        (tmp_path / "flavors" / name).mkdir(parents=True)
    (tmp_path / "flavors" / "README").touch()
    assert local.flavors() == ["kde", "gnome", "template"]


def test_build_also_rechunks():
    command = local.build_command("template")
    assert command[:2] == ["sh", "-c"] and command[4] == "template"
    assert command[2].index("build") < command[2].index("rechunk")


def test_commands_for_a_flavor():
    for command in (local.push_command("template"), local.disk_command("template")):
        assert command[0] == "just" and command[-1] == "template"


def test_steps_run_just_with_the_flavor():
    """Runs the real sh script, with echo instead of just."""
    _sh, _c, script, name, flavor, *_ = local.build_push_command("my flavor")
    out = subprocess.run(["sh", "-c", script, name, flavor, "echo"], capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == ["build my flavor", "rechunk my flavor", "push my flavor"]
