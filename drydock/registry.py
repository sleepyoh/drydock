"""Read images from the local registry over HTTP, without downloading them."""

from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import io
import json
import re
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone

REGISTRY = "192.168.1.10:5000"
IMAGE = "bootc-arch-kde"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
TIMEOUT = 5  # seconds
MAX_SIZE = 8 << 20  # bytes, for an answer and for an unpacked package list


class RegistryError(Exception):
    """The registry can't be reached or gave an unusable answer. The message is shown to the user."""


@dataclass(frozen=True)
class Image:
    tag: str  # "latest" or "YYYYMMDD"
    digest: str  # manifest digest, "sha256:..."
    built: datetime  # timezone-aware: bootc-arch.image-version if set, otherwise the config's "created"
    packages: dict[str, str] | None  # name -> version, None if the image has no bootc-arch.packages label
    layers: dict[str, int] = field(default_factory=dict)  # ID -> size of the download


def reference(tag: str) -> str:
    """Full image name for bootc, e.g. 192.168.1.10:5000/bootc-arch-kde:latest."""
    return f"{REGISTRY}/{IMAGE}:{tag}"


def days() -> list[str]:
    """Dated tags (YYYYMMDD) in the registry, newest first."""
    try:
        tags = json.loads(_get("tags/list"))["tags"] or []
        return sorted((t for t in tags if re.fullmatch(r"[0-9]{8}", t)), reverse=True)
    except (ValueError, KeyError, TypeError) as e:
        raise RegistryError("The registry gave an unusable list of images") from e


def image(tag: str = "latest") -> Image:
    """Read an image's date and package list. `tag` can also be a manifest digest."""
    try:
        manifest = _get(f"manifests/{tag}", MANIFEST)
        content = json.loads(manifest)
        config = json.loads(_get(f"blobs/{content['config']['digest']}"))
        labels = config["config"].get("Labels") or {}
        version, packages = labels.get("bootc-arch.image-version"), labels.get("bootc-arch.packages")
        return Image(
            tag=tag,
            digest=f"sha256:{hashlib.sha256(manifest).hexdigest()}",  # same as Docker-Content-Digest
            built=parse_version(version) if version else datetime.fromisoformat(config["created"]),
            packages=_decode(packages) if packages else None,
            layers=dict(zip(config["rootfs"]["diff_ids"], (x["size"] for x in content["layers"]))),
        )
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, zlib.error) as e:
        raise RegistryError(f"The registry gave an unusable answer for {tag}") from e


def parse_version(version: str) -> datetime:
    """IMAGE_VERSION (YYYYMMDD.HHMM, UTC) as a time."""
    return datetime.strptime(version, "%Y%m%d.%H%M").replace(tzinfo=timezone.utc)


def parse_packages(text: str) -> dict[str, str]:
    """Output of pacman -Q and bootc --version: name -> version."""
    return dict(line.split(maxsplit=1) for line in text.splitlines())


def _decode(label: str) -> dict[str, str]:
    """The bootc-arch.packages label: pacman -Q, gzip, then base64."""
    packed = io.BytesIO(base64.b64decode(label, validate=True))
    return parse_packages(gzip.GzipFile(fileobj=packed).read(MAX_SIZE).decode())


def _get(path: str, accept: str = "*/*") -> bytes:
    request = urllib.request.Request(f"http://{REGISTRY}/v2/{IMAGE}/{path}", headers={"Accept": accept})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read(MAX_SIZE)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise RegistryError(f"The registry doesn't have {IMAGE} {path.rpartition('/')[2]}") from e
        raise RegistryError(f"The registry answered with error {e.code}") from e
    except (OSError, http.client.HTTPException) as e:
        raise RegistryError(f"Can't reach the registry at {REGISTRY}") from e
