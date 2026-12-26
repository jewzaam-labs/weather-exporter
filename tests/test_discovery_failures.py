"""Checks main() survives a failing Prometheus query and prunes dead threads."""

import importlib
import sys
import time

import requests

from weather_exporter import exporter
from tests.test_dynamic_sites import CONFIG, _FakeThread


def _run(tmp_path, get, config=CONFIG):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(config, encoding="utf-8")

    module = importlib.reload(exporter)
    _FakeThread.instances = []
    sleeps = []

    real_argv, real_sleep, real_get = sys.argv, time.sleep, requests.get
    real_metrics = module.metrics_utility.metrics
    module.Thread = _FakeThread
    module.debug = lambda *args: None
    module.metrics_utility.metrics = lambda port: None
    time.sleep = sleeps.append
    requests.get = get
    sys.argv = ["weather_exporter", "--config", str(config_path)]
    try:
        module.main()
    finally:
        sys.argv, time.sleep, requests.get = real_argv, real_sleep, real_get
        module.metrics_utility.metrics = real_metrics
    return module, sleeps


def test_a_raising_prometheus_query_does_not_end_the_loop(tmp_path):
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs)
        raise requests.ConnectionError("prometheus down")

    _, sleeps = _run(tmp_path, get)

    assert calls and calls[0]["timeout"] > 0, calls
    assert sleeps, "main() crashed before reaching the poll sleep"


def test_a_garbage_prometheus_body_does_not_end_the_loop(tmp_path):
    class Response:
        status_code = 200
        text = "<html>not json</html>"

    _, sleeps = _run(tmp_path, lambda url, **kwargs: Response())

    assert sleeps, "main() crashed before reaching the poll sleep"


def test_every_dead_thread_is_pruned_in_one_pass(tmp_path):
    one = "      - name: weathergov\n        refresh_frequency_seconds: 300\n"
    two = one + "      - name: weathergov\n        refresh_frequency_seconds: 600\n"
    config = CONFIG.replace("    sources:\n" + one, "    sources:\n" + two)
    _, sleeps = _run(tmp_path, lambda url, **kwargs: None, config=config)

    # Removing from the list while iterating it skipped the second dead thread
    # and cost an extra pass (and a 15 s sleep) per skipped entry.
    assert len(_FakeThread.instances) >= 2
    assert len(sleeps) == 1, sleeps
