"""Remapping busy service ports in workflow text."""

from itertools import count

from openpipe.port_remap import remap_ports

WORKFLOW = """jobs:
  test:
    services:
      db:
        image: postgres
        ports:
          - "5432:5432"
          - 6379:6379
    steps:
      - run: psql -h localhost:5432
        env:
          DSN: postgres://127.0.0.1:5432/app
"""


def test_busy_host_port_is_remapped_with_its_references() -> None:
    fresh = count(40000)
    text, moved = remap_ports(WORKFLOW, lambda port: port == 5432, lambda: next(fresh))
    assert moved == {5432: 40000}
    assert '- "40000:5432"' in text
    assert "- 6379:6379" in text
    assert "localhost:40000" in text
    assert "127.0.0.1:40000/app" in text


def test_free_ports_leave_the_text_untouched() -> None:
    text, moved = remap_ports(WORKFLOW, lambda _port: False, lambda: 1)
    assert text == WORKFLOW
    assert moved == {}


def test_ports_outside_a_ports_list_are_ignored() -> None:
    text, moved = remap_ports("env:\n  - 5432:5432\n", lambda _port: True, lambda: 1)
    assert moved == {}
    assert text == "env:\n  - 5432:5432\n"


TWO_JOBS = """jobs:
  first:
    services:
      db:
        ports:
          - 5432:5432
    steps:
      - run: psql localhost:5432
  second:
    services:
      db:
        ports:
          - 5432:5432
    steps:
      - run: psql localhost:5432
"""


def test_a_port_published_by_an_earlier_job_is_moved_for_the_next_one() -> None:
    text, moved = remap_ports(TWO_JOBS, lambda _port: False, iter([40001]).__next__)
    assert moved == {5432: 40001}
    first, second = text.split("  second:")
    assert "5432:5432" in first
    assert "localhost:5432" in first
    assert "40001:5432" in second
    assert "localhost:40001" in second
