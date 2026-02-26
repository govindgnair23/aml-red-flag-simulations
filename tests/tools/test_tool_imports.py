"""Import smoke tests for phase 1 tools modules."""


def test_tool_modules_import() -> None:
    import src.tools.distributions  # noqa: F401
    import src.tools.entities  # noqa: F401
    import src.tools.io  # noqa: F401
    import src.tools.networks  # noqa: F401
    import src.tools.transactions  # noqa: F401
    import src.tools.validation  # noqa: F401
