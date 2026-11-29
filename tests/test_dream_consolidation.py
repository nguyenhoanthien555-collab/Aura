from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from memory.models import Base
from memory.episodic import EpisodicStore
from memory.dream import DreamConsolidator, DreamDigestRecord
from memory.graph import EntityGraphStore

@pytest.fixture
def stores():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    episodic = EpisodicStore(session=session)
    yield episodic, EntityGraphStore(session=session)
    session.close(); engine.dispose()

def seed(episodic):
    episodic.remember("Finish the Aura release", category="plan", importance=0.9,
        occurred_at="2026-11-01T19:00:00")
    episodic.remember("I prefer concise explanations", category="preference",
        occurred_at="2026-11-01T20:00:00")
    episodic.remember("A model invented this", source="assistant", occurred_at="2026-11-01T20:00:00")
    episodic.remember("Outside target day", occurred_at="2026-10-31T20:00:00")

def test_digest_retains_real_sources_and_does_not_delete_originals(stores):
    episodes, graph = stores; seed(episodes)
    original_ids = {x.id for x in episodes.recent()}
    result = DreamConsolidator(episodes, graph).consolidate(date(2026,11,1))
    assert len(result["source_ids"]) == 2
    assert "invented" not in result["summary"]
    assert "Outside" not in result["summary"]
    assert original_ids <= {x.id for x in episodes.recent()}
    assert graph.get_entity(f"user_plan_episode_{result['source_ids'][0]}") is not None

def test_same_day_is_idempotent_including_after_new_service_instance(stores):
    episodes, graph = stores; seed(episodes)
    first = DreamConsolidator(episodes, graph).consolidate(date(2026,11,1))
    count = len(episodes)
    second = DreamConsolidator(episodes, graph).consolidate(date(2026,11,1))
    assert second["unchanged"]
    assert first["fingerprint"] == second["fingerprint"]
    assert len(episodes) == count

def test_graph_failure_remains_pending_and_retry_recovers_without_duplicate_digest(stores):
    episodes, graph = stores; seed(episodes)
    failing = Mock(); failing.add_entity.side_effect = OSError("storage unavailable")
    with pytest.raises(OSError):
        DreamConsolidator(episodes, failing).consolidate(date(2026,11,1))
    assert episodes.session.get(DreamDigestRecord,"2026-11-01").graph_status == "pending"
    count = len(episodes)
    assert DreamConsolidator(episodes,graph).consolidate(date(2026,11,1))["graph_status"] == "complete"
    assert len(episodes) == count

def test_no_sources_is_a_valid_empty_digest(stores):
    result = DreamConsolidator(stores[0]).consolidate(date(2026,11,1))
    assert result["summary"] == ""
    assert result["source_ids"] == []


def test_user_model_keeps_dream_excerpts_tentative_and_preserves_confirmed_facts(stores):
    from memory.user_model import UserModel
    import hashlib
    episodes, graph = stores; seed(episodes)
    model=UserModel(session=episodes.session)
    key="dream_"+hashlib.sha256("I prefer concise explanations".lower().encode()).hexdigest()[:32]
    model.confirm(key,"User-confirmed replacement")
    DreamConsolidator(episodes,graph,user_model=model).consolidate(date(2026,11,1))
    assert model.get(key).confirmed
    assert model.get(key).value == "User-confirmed replacement"
    plans=[x for x in model.all() if x.key!=key]
    assert len(plans)==1
    assert not plans[0].confirmed
    assert plans[0].value == "Finish the Aura release"

@pytest.mark.asyncio
async def test_maintenance_runs_only_in_idle_night_window(monkeypatch):
    from server.companion_maintenance import CompanionMaintenance
    from server.routes import dream
    service = Mock()
    monkeypatch.setattr(dream,"get_dream_service",lambda:service)
    runtime = SimpleNamespace(memory=SimpleNamespace(last_said_at=lambda:None))
    current = [datetime(2026,11,2,1,59)]
    worker = CompanionMaintenance(SimpleNamespace(dream_enabled=True),runtime,clock=lambda:current[0])
    await worker.tick(); service.consolidate.assert_not_called()
    current[0] = datetime(2026,11,2,2,1)
    runtime.memory.last_said_at = lambda: datetime(2026,11,2,2,0)
    await worker.tick(); service.consolidate.assert_not_called()
    runtime.memory.last_said_at = lambda: None
    await worker.tick(); await worker.tick()
    service.consolidate.assert_called_once_with(date(2026,11,1))
