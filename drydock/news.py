"""Arch Linux news."""

from __future__ import annotations

import http.client
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

FEED = "https://archlinux.org/feeds/news/"
MAX_SIZE = 1 << 20


class NewsError(Exception):
    """The news can't be read. The message is shown to the user."""


@dataclass(frozen=True)
class Item:
    title: str
    link: str
    date: datetime  # timezone-aware


def since(when: datetime) -> list[Item]:
    """News posted after `when`, newest first."""
    try:
        with urllib.request.urlopen(FEED, timeout=10) as response:
            feed = response.read(MAX_SIZE)
    except (OSError, http.client.HTTPException) as e:
        raise NewsError("Can't reach archlinux.org for news") from e
    try:
        items = [_item(entry) for entry in ET.fromstring(feed).iter("item")]
    except (ET.ParseError, ValueError, TypeError) as e:
        raise NewsError("The Arch news can't be read") from e
    items = [i for i in items if i.date > when and i.link.startswith(("https://", "http://"))]
    return sorted(items, key=lambda i: i.date, reverse=True)


def _item(entry: ET.Element) -> Item:
    return Item(
        title=" ".join(entry.findtext("title", "").split()),
        link=entry.findtext("link", "").strip(),
        date=parsedate_to_datetime(entry.findtext("pubDate")).astimezone(),
    )
