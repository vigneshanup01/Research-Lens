"""ResearchLens HTTP API."""

__all__ = ["create_app"]


def __getattr__(name: str) -> object:
    # Imported lazily so ``import researchlens_api`` stays cheap for tooling.
    if name == "create_app":
        from researchlens_api.main import create_app

        return create_app
    raise AttributeError(name)
