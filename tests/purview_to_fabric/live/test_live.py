"""One live test per test-kit case (``expected[area][case]``); see ``runner`` for the contract."""

import pytest

pytestmark = pytest.mark.live


def test_live_case(live_case, live_config, live_states, live_results):
    from tests.purview_to_fabric.live import runner

    result = runner.run_case(
        live_config,
        live_case["area"],
        live_case["case"],
        live_case["spec"],
        live_states,
    )
    live_results.append(result)
    assert not result["failures"], "\n".join(result["failures"])
