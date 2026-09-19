"""The worker's wiring: tasks are registered, routed, and runnable in-process."""

from researchlens_worker.celery_app import celery_app
from researchlens_worker.tasks import ping


def test_tasks_are_registered():
    assert "researchlens.ping" in celery_app.tasks
    assert "researchlens.smoke" in celery_app.tasks


def test_ping_runs_without_a_broker():
    assert ping.apply().get() == "pong"


def test_expensive_stages_route_to_their_own_queues():
    routes = celery_app.conf.task_routes
    assert routes["researchlens.parse.*"]["queue"] == "parse"
    assert routes["researchlens.ml.*"]["queue"] == "ml"


def test_broker_comes_from_settings():
    assert celery_app.conf.broker_url.startswith("redis://")
