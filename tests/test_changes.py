from drydock.changes import Change, compare


def test_compare():
    old = {"acl": "1-1", "mesa": "26.1-1", "linux": "7.2-1", "nano": "8-1", "same": "1-1"}
    new = {"acl": "2-1", "mesa": "26.2-1", "linux": "7.3-1", "zlib": "1-1", "gamescope": "3-1", "same": "1-1"}
    result = compare(old, new)
    assert [c.name for c in result.updated] == ["linux", "mesa", "acl"]
    assert result.added == [Change("gamescope", None, "3-1"), Change("zlib", None, "1-1")]
    assert result.removed == [Change("nano", "8-1", None)]
