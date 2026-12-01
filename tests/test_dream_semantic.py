"""Semantic learning stays extractive, tentative and tied to real user messages."""
import json
from datetime import date,datetime
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from memory.models import Base,Message
from memory.episodic import EpisodicStore
from memory.user_model import UserModel


@pytest.fixture
def rig():
    engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine);session=sessionmaker(bind=engine,expire_on_commit=False)()
    session.add_all([Message(role='user',content='I prefer Python for automation.',timestamp='2026-11-01T19:00:00'),
        Message(role='assistant',content='You enjoy Java.',timestamp='2026-11-01T19:00:01'),
        Message(role='user',content='My password is super-secret-123456789',timestamp='2026-11-01T19:01:00')]);session.commit()
    yield EpisodicStore(session=session),UserModel(session=session)
    session.close();engine.dispose()


def service(rig,model):
    import memory.dream as module
    cls=getattr(module,'SemanticDreamLearner',None)
    assert cls is not None,'Semantic daily conversation learning is missing'
    return cls(rig[0],rig[1],llm=model,batch_size=1)


def test_semantic_selection_requires_verbatim_user_evidence_and_survives_restart(rig):
    class Model:
        calls=0
        def generate_data(self,prompt):
            self.calls+=1
            assert 'super-secret' not in prompt and 'You enjoy Java' not in prompt
            return json.dumps({'facts':[{'source_id':1,'quote':'prefer Python for automation','category':'preference'}]})
    model=Model();result=service(rig,model).consolidate(date(2026,11,1))
    assert result['accepted']==1 and not result['truncated']
    beliefs=rig[1].all();assert len(beliefs)==1 and not beliefs[0].confirmed and beliefs[0].valid_until
    assert beliefs[0].value=='prefer Python for automation'
    assert service(rig,model).consolidate(date(2026,11,1))['accepted']==1
    assert model.calls==1


def test_hallucinated_quotes_unknown_sources_and_executable_plans_are_refused(rig):
    for response in [{'facts':[{'source_id':1,'quote':'I love Java','category':'preference'}]},
        {'facts':[{'source_id':999,'quote':'Python','category':'preference'}]},
        {'steps':[{'tool':'run_command'}]}]:
        model=SimpleNamespace(generate_data=lambda _:json.dumps(response))
        with pytest.raises(ValueError):service(rig,model).consolidate(date(2026,11,1))
    assert rig[1].all()==[]


def test_long_messages_report_incomplete_coverage_instead_of_silently_claiming_all(rig):
    session=rig[0].session
    session.add(Message(role='user',content='A long daily conversation. '*150,timestamp='2026-11-01T21:00:00'));session.commit()
    result=service(rig,SimpleNamespace(generate_data=lambda _:json.dumps({'facts':[]}))).consolidate(date(2026,11,1))
    assert result['truncated'] is True and result['messages_shortened']==1


@pytest.mark.asyncio
async def test_nightly_worker_defers_on_battery_or_unknown_power(monkeypatch):
    from server.companion_maintenance import CompanionMaintenance
    from server.routes import dream
    digest=Mock();monkeypatch.setattr(dream,'get_dream_service',lambda:digest)
    runtime=SimpleNamespace(memory=SimpleNamespace(last_said_at=lambda:None))
    worker=CompanionMaintenance(SimpleNamespace(dream_enabled=True,dream_require_ac=True),runtime,
        clock=lambda:datetime(2026,11,2,2,1),power_connected=lambda:False)
    await worker.tick();digest.consolidate.assert_not_called()
    worker.power_connected=lambda:None
    await worker.tick();digest.consolidate.assert_not_called()
    worker.power_connected=lambda:True
    await worker.tick();digest.consolidate.assert_called_once()
