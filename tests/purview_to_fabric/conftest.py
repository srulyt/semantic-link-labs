"""Pytest configuration for the Purview to Fabric suites."""


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "scale: opt-in load test (250k objects); runs only with P2F_SCALE=1",
    )
