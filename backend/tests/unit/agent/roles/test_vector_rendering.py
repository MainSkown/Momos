import uuid
from types import SimpleNamespace

from src.core.agent.agent_tools.roles.vector_rendering import (
    BOARD_DESCRIPTION_MAX_CHARS,
    render_vector_board_line,
    render_vector_brief,
)


def _vector(name="vsftpd backdoor", port=21, description="banner: vsftpd 2.3.4"):
    return SimpleNamespace(id=uuid.uuid4(), name=name, port=port, description=description)


def test_brief_contains_name_and_untruncated_description():
    long_description = "x" * 2000

    brief = render_vector_brief(_vector(description=long_description))

    assert "vsftpd backdoor" in brief
    assert long_description in brief


def test_brief_has_port_line_only_when_port_set():
    assert "Port: 21" in render_vector_brief(_vector(port=21))
    assert "Port:" not in render_vector_brief(_vector(port=None))


def test_board_line_contains_id_name_and_port():
    vector = _vector(port=21)

    line = render_vector_board_line(vector)

    assert str(vector.id) in line
    assert "vsftpd backdoor (port 21)" in line
    assert "banner: vsftpd 2.3.4" in line


def test_board_line_omits_port_when_none():
    assert "port" not in render_vector_board_line(_vector(port=None))


def test_board_line_leaves_description_at_limit_untouched():
    description = "a" * BOARD_DESCRIPTION_MAX_CHARS

    line = render_vector_board_line(_vector(description=description))

    assert line.endswith(description)
    assert "…" not in line


def test_board_line_truncates_description_over_limit():
    description = "a" * (BOARD_DESCRIPTION_MAX_CHARS + 1)

    line = render_vector_board_line(_vector(description=description))

    assert line.endswith("a" * BOARD_DESCRIPTION_MAX_CHARS + "…")
    assert "a" * (BOARD_DESCRIPTION_MAX_CHARS + 1) not in line


def test_board_line_collapses_newlines_into_one_line():
    line = render_vector_board_line(_vector(description="first\nsecond\r\n\nthird"))

    assert "\n" not in line and "\r" not in line
    assert "first second third" in line
