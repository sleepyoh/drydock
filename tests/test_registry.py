import base64
import gzip
import hashlib
import io
import json
import urllib.error
from datetime import datetime, timezone

import pytest

from drydock import registry

MANIFEST = b'{"schemaVersion": 2, "config": {"digest": "sha256:8198b461"}, "layers": [{"size": 7}]}'
TAGS = b'{"name":"bootc-arch-kde","tags":["20261201","20261203","20261202","latest","test"]}'
PACKAGES = base64.b64encode(gzip.compress(b"linux 7.3.6.arch1-2\nmesa 1:26.2.0-1\n")).decode()


@pytest.fixture
def serve(monkeypatch):
    """Answer requests from a dict of paths. Returns the dict."""
    answers = {"tags/list": TAGS, "manifests/latest": MANIFEST}
    monkeypatch.setattr(registry, "_source", lambda: ("192.168.1.10:5000", "bootc-arch-kde"))

    def urlopen(request, timeout):
        path = request.full_url.removeprefix("http://192.168.1.10:5000/v2/bootc-arch-kde/")
        if path not in answers:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(answers[path])

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return answers


def config(**labels):
    return json.dumps({"created": "2026-12-04T16:38:08.580705459Z", "config": {"Labels": labels}, "rootfs": {"diff_ids": ["sha256:a"]}}).encode()


def test_days(serve):
    assert registry.days() == ["20261203", "20261202", "20261201"]


def test_image_without_labels(serve):
    serve["blobs/sha256:8198b461"] = config()
    image = registry.image()
    assert image.digest == "sha256:" + hashlib.sha256(MANIFEST).hexdigest()
    assert image.built == datetime(2026, 12, 4, 16, 38, 8, 580705, timezone.utc)
    assert image.packages is None and image.layers == {"sha256:a": 7}


def test_image_with_labels(serve):
    labels = {"bootc-arch.image-version": "20261204.1636", "bootc-arch.packages": PACKAGES}
    serve["blobs/sha256:8198b461"] = config(**labels)
    image = registry.image()
    assert image.built == datetime(2026, 12, 4, 16, 36, tzinfo=timezone.utc)
    assert image.packages == {"linux": "7.3.6.arch1-2", "mesa": "1:26.2.0-1"}


@pytest.mark.parametrize("packages", ["!", "AAAA", PACKAGES[:20]])
def test_bad_package_list(serve, packages):
    serve["blobs/sha256:8198b461"] = config(**{"bootc-arch.packages": packages})
    with pytest.raises(registry.RegistryError, match="unusable"):
        registry.image()


def test_errors(serve, monkeypatch):
    with pytest.raises(registry.RegistryError, match="doesn't have bootc-arch-kde 20200101"):
        registry.image("20200101")
    serve["tags/list"] = b"<html>"
    with pytest.raises(registry.RegistryError, match="unusable"):
        registry.days()

    def unreachable(request, timeout):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr("urllib.request.urlopen", unreachable)
    with pytest.raises(registry.RegistryError, match="Can't reach"):
        registry.image()


def test_source_is_what_this_pc_tracks(monkeypatch):
    """The image comes from bootc's origin file, so a laptop on another flavor reads its own image."""
    monkeypatch.setattr("drydock.system.tracked", lambda: ("192.168.1.10:5000", "bootc-arch-niri", "latest"))
    assert registry.reference("20261202") == "192.168.1.10:5000/bootc-arch-niri:20261202"


def test_source_unknown(monkeypatch):
    from drydock import system

    def fail():
        raise system.StateError("This PC isn't running a bootc-arch image")

    monkeypatch.setattr(system, "tracked", fail)
    with pytest.raises(registry.RegistryError, match="isn't running"):
        registry.image()
