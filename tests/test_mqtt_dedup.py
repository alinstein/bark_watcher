"""Tests for MQTT event deduplication and retry logic."""

import time

import pytest


def test_ttl_set_dedup():
    from services.mqtt_listener import _TTLSet

    s = _TTLSet(ttl=1.0)
    assert s.add("event-1") is True  # new
    assert s.add("event-1") is False  # duplicate
    assert s.add("event-2") is True  # different

    time.sleep(1.1)
    assert s.add("event-1") is True  # expired, now counts as new


def test_ttl_set_thread_safety():
    import threading

    from services.mqtt_listener import _TTLSet

    s = _TTLSet(ttl=60)
    results = []

    def worker(key):
        results.append(s.add(key))

    threads = [threading.Thread(target=worker, args=("same-key",)) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Exactly 1 True, 9 False
    assert results.count(True) == 1
    assert results.count(False) == 9


def test_retry_success_on_first_try():
    from services.mqtt_listener import _retry

    result = _retry(lambda: 42, max_retries=3, base_delay=0.01, description="test")
    assert result == 42


def test_retry_succeeds_after_failures():
    from services.mqtt_listener import _retry

    call_count = 0

    def flaky():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise RuntimeError("fail")
        return "ok"

    result = _retry(flaky, max_retries=3, base_delay=0.01, description="flaky")
    assert result == "ok"
    assert call_count == 3


def test_retry_raises_after_max():
    from services.mqtt_listener import _retry

    with pytest.raises(RuntimeError, match="always fails"):
        _retry(
            lambda: (_ for _ in ()).throw(RuntimeError("always fails")),
            max_retries=2,
            base_delay=0.01,
            description="doomed",
        )
