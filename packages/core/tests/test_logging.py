import json

from researchlens_core.logging import configure_logging, get_logger, get_request_id, request_context


def test_request_id_is_stamped_on_every_event(capsys):
    configure_logging(level="INFO", json_logs=True, service="test")
    log = get_logger("test")

    with request_context("abc123") as request_id:
        assert request_id == "abc123"
        assert get_request_id() == "abc123"
        log.info("something.happened", detail=1)

    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["request_id"] == "abc123"
    assert payload["service"] == "test"
    assert payload["event"] == "something.happened"
    assert payload["level"] == "info"
    assert payload["detail"] == 1


def test_request_id_does_not_leak_out_of_its_context():
    with request_context("inner"):
        pass
    assert get_request_id() is None
