from openpipe.app import say


def test_say():
    assert say() == "Hello World!"
