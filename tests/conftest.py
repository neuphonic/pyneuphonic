import os

import pytest

from pyneuphonic import Neuphonic

# e2e tests must never run against production by accident.
E2E_HOSTS = ("qa.api.neuphonic.com", "localhost", "127.0.0.1")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "e2e: calls a Neuphonic deployment (QA or local)"
    )


def pytest_collection_modifyitems(items):
    """e2e tests run only when asked for, with NEUPHONIC_E2E=1. They open real connections, and
    CI's parallel jobs share one QA key whose plan allows a single concurrent connection."""
    run_e2e = os.environ.get("NEUPHONIC_E2E") == "1"
    skip = pytest.mark.skip(
        reason="e2e: set NEUPHONIC_E2E=1 to run against QA or a local stack"
    )

    for item in items:
        if "test_e2e" in item.module.__name__:
            item.add_marker(pytest.mark.e2e)

            if not run_e2e:
                item.add_marker(skip)


def _e2e_env():
    return os.environ.get("NEUPHONIC_API_KEY"), os.environ.get("NEUPHONIC_API_URL")


@pytest.fixture
def client(request):
    """Unit tests get an offline client; e2e tests get one for QA (or a local stack)."""
    if "test_e2e" in request.module.__name__:
        api_key, base_url = _e2e_env()

        if not api_key or not base_url:
            pytest.skip(
                "NEUPHONIC_API_KEY and NEUPHONIC_API_URL are needed for e2e tests."
            )

        assert any(
            host in base_url for host in E2E_HOSTS
        ), f"e2e tests only run against {E2E_HOSTS}, not {base_url}."

        return Neuphonic(api_key=api_key, base_url=base_url)

    return Neuphonic(api_key="test-key.00000000-0000-0000-0000-000000000000")


@pytest.fixture
def ws_client(request):
    """The websocket host. Defaults to the API host; set NEUPHONIC_WS_URL when they differ
    (e.g. a local stack with websocket-server on :4000 and api-server on :8080)."""
    api_key, base_url = _e2e_env()
    ws_url = os.environ.get("NEUPHONIC_WS_URL", base_url)

    if not api_key or not ws_url:
        pytest.skip("NEUPHONIC_API_KEY and NEUPHONIC_API_URL are needed for e2e tests.")

    assert any(host in ws_url for host in E2E_HOSTS)

    return Neuphonic(api_key=api_key, base_url=ws_url)
