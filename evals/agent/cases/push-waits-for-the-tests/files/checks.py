import locks


def test_hours():
    assert locks.hours() == locks.CLOSE - 6
