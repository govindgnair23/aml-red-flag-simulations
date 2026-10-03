"""Import smoke tests for phase 1 tools modules."""


def test_tool_modules_import() -> None:
    import src.tools.catalog  # noqa: F401
    import src.tools.discovery  # noqa: F401
    import src.tools.distributions  # noqa: F401
    import src.tools.entities  # noqa: F401
    import src.tools.io  # noqa: F401
    import src.tools.monitoring  # noqa: F401
    import src.tools.networks  # noqa: F401
    import src.tools.patterns  # noqa: F401
    import src.tools.registry  # noqa: F401
    import src.tools.scheduling  # noqa: F401
    import src.tools.seeding  # noqa: F401
    import src.tools.transactions  # noqa: F401
    import src.tools.validation  # noqa: F401
