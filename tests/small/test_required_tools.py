"""Tools OpenPipe shells out to must be reported when the server is started outside the Nix dev shell."""

from openpipe.docker_engine import REQUIRED_TOOLS, missing_tools


def test_missing_tools_lists_what_is_not_on_the_path() -> None:
    assert missing_tools(lambda _tool: "/bin/x") == []
    assert missing_tools(lambda tool: None if tool == "act" else "/bin/x") == ["act"]
    assert missing_tools(lambda _tool: None) == list(REQUIRED_TOOLS)
