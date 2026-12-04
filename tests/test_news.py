import io
from datetime import datetime, timezone

import pytest

from drydock import news

FEED = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Arch Linux: Recent news updates</title>
<item><title>Old</title><link>https://archlinux.org/news/old/</link><pubDate>Wed, 21 Oct 2026 13:52:37 +0000</pubDate></item>
<item><title>Newer</title><link>https://archlinux.org/news/newer/</link><pubDate>Thu, 03 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Newest ≥ 1</title><link>https://archlinux.org/news/newest/</link><pubDate>Fri, 04 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Bad</title><link>file:///etc/passwd</link><pubDate>Fri, 04 Dec 2026 11:00:00 +0000</pubDate></item>
</channel></rss>"""


def serve(monkeypatch, text):
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout: io.BytesIO(text.encode()))


def test_since(monkeypatch):
    serve(monkeypatch, FEED)
    items = news.since(datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert [i.title for i in items] == ["Newest ≥ 1", "Newer"]
    assert items[1].date == datetime(2026, 12, 3, 10, tzinfo=timezone.utc)


@pytest.mark.parametrize("text", ["<html>", FEED.replace("Wed, 21 Oct", "soon"), "<rss><item/></rss>"])
def test_bad_feed(monkeypatch, text):
    serve(monkeypatch, text)
    with pytest.raises(news.NewsError):
        news.since(datetime(2026, 12, 1, tzinfo=timezone.utc))
