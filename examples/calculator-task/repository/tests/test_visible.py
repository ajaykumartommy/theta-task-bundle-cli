from calculator import add


def test_add_is_callable() -> None:
    assert callable(add)


def test_add_returns_an_integer() -> None:
    assert isinstance(add(2, 3), int)

