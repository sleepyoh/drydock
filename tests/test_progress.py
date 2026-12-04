import json

from drydock.progress import ON_PC, Progress

MB = 1_000_000


def event(steps, cached, **layers):
    tasks = [{"id": k, "bytes": b, "bytesTotal": t} for k, (b, t) in layers.items()]
    return json.dumps({"type": "ProgressBytes", "steps": steps, "stepsCached": cached, "subtasks": tasks})


def test_progress():
    p = Progress()
    assert p.text == "Starting…" and p.percent is None
    assert p.feed(f"{ON_PC} oci-config-x oci-layer-old1 oci-layer-old2 refs", 0)
    assert p.feed('{"type": "Start", "version": "0.1.0"}', 0)
    p.layers = {"old1": 900 * MB, "old2": 5, "a": 200 * MB, "b": 50 * MB}
    p.feed(event(0, 1, a=(0, 200 * MB)), 0)
    p.feed(event(0, 1, a=(100 * MB, 200 * MB)), 1)
    assert p.percent == 40
    assert p.text == "0 of 2 new layers (4 in total),  100 MB of 250 MB,  100 MB/s"
    p.feed(event(1, 1, b=(0, 50 * MB)), 2)  # a is finished
    assert p.percent == 80 and p.text.startswith("1 of 2")
    p.feed(event(2, 2), 3)
    assert p.installing and p.text == "Installing…" and p.percent is None


def test_without_the_layers_on_the_pc():
    p = Progress()
    p.layers = {"a": 200 * MB}
    p.feed(f"{ON_PC} ", 0)
    p.feed(event(0, 0, a=(0, 200 * MB)), 0)
    p.feed(event(0, 0, a=(100 * MB, 200 * MB)), 1)
    assert p.percent is None and p.text == "Downloaded 100 MB,  100 MB/s"


def test_other_output_goes_to_the_log():
    p = Progress()
    assert not any(p.feed(line, 0) for line in ("Queued for next boot", "{broken", '{"a": 1}', ""))
