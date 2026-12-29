import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import SupportAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore
from app.tools import Admission, ScalePolicy


@pytest.fixture
def settings():
    return Settings(model_provider="offline", model_quota=8)


@pytest.fixture
def policy(settings):
    return ScalePolicy.from_settings(settings)


@pytest.fixture
def store():
    s = MemoryStore()
    seed(s)
    return s


@pytest.fixture
def agent(store, settings):
    return SupportAgent(store, OfflineModel(), Admission(settings.model_quota), settings)


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c
