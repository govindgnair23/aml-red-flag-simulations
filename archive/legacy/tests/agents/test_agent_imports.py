"""Import smoke tests for phase 1 agent modules."""


def test_agent_modules_import() -> None:
    import src.agents.seeder  # noqa: F401
    import src.agents.simulator  # noqa: F401
    import src.agents.specifier  # noqa: F401
    import src.agents.verifier  # noqa: F401
