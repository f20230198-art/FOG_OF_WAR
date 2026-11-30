import pytest


@pytest.fixture(autouse=True)
def isolated_learner_home(tmp_path_factory, monkeypatch):
    """Tests must never read or write the developer's real ~/.fogofwar profile."""
    monkeypatch.setenv("FOG_HOME", str(tmp_path_factory.mktemp("fog_home")))
