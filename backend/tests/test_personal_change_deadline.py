"""Simulated deadline across real owned transport, thread and revision store."""
import time

import pytest
from app.api import personal, plan
from app.models import PlanResponse
from app.models.personal import ExtraNeed
from app.services import plan_jobs
from app.services.personal_planner import PersonalPlanner as RealPlanner
from fastapi.testclient import TestClient

from backend.tests.test_personal_planning_v2 import NOW, prepared, product, request, run
from backend.tests.test_privacy_erasure import _application


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    application, _, settings = _application(tmp_path, price_provider='mock',library_search_policy='smako-current-library-v2')
    for module in (plan, personal):monkeypatch.setattr(module,'get_settings',lambda:settings)
    application.include_router(plan.router);application.include_router(personal.router);personal.install_handlers(application)
    p=prepared(product('mjölk',1000,'ml',10))
    req=request(extras=[ExtraNeed(query='mjölk',quantity=100,unit='ml',confirmed=True)])
    initial=run(p,req)
    async def build(*args):return initial
    monkeypatch.setattr(plan,'_run_admitted_plan',build)
    monkeypatch.setattr(personal.GLOBAL_PREPARED_PRICE_UNIVERSES,'get_for_request',lambda *a,**kw:p)
    clock=[0.0];calls=[]
    # A fake clock and recorded calls inside the plan: it runs in this process.
    monkeypatch.setenv('SMAKO_PLAN_PROCESSES','0')
    monkeypatch.setattr(plan_jobs,'monotonic',lambda:clock[0])
    class Planner:
        def __init__(self,r,s,p,private,**kwargs):self.args=r,s,p,private,kwargs
        def create(self,**kwargs):
            calls.append(plan_jobs._planning_deadline.get())
            r,s,p,private,extra=self.args
            return RealPlanner(r,s,p,private,facts={},now=NOW,**extra).create(**kwargs)
    monkeypatch.setattr(personal,'PersonalPlanner',Planner)
    with TestClient(application) as client:
        saved=client.post('/api/plans',json=req.model_dump(mode='json'))
        assert saved.status_code==201,saved.text
        saved=saved.json();state=client.get('/api/personal/state').json()
        mutation={'action':'recalculate','revision':saved['revision'],'pantry_revision':state['revision']}
        yield client,application,saved,mutation,clock,calls,Planner,settings


def completed(client,response):
    if response.status_code!=202:return response
    # A real (small) recalculation: allow for a slow machine, up to 30 s.
    for _ in range(3000):
        result=client.get(response.json()['status_url'])
        if result.status_code!=202:return result
        time.sleep(.01)
    pytest.fail('small simulated job did not finish')


@pytest.mark.parametrize('as_job',[False,True])
def test_deadline_is_carried_to_thread_and_stops_inner_work(scenario,monkeypatch,as_job):
    client,app,saved,mutation,clock,calls,Planner,_=scenario
    def overrun(self,**kwargs):
        calls.append(plan_jobs._planning_deadline.get());clock[0]=61
        plan_jobs.check_cancelled()
    monkeypatch.setattr(Planner,'create',overrun)
    headers={'Prefer':'respond-async','X-Request-ID':'deadline-change-job'} if as_job else {}
    result=completed(client,client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation,headers=headers))
    assert result.status_code==422,result.text
    assert result.json()['code']=='SEARCH_INCOMPLETE'
    assert calls==[60.0]
    assert client.get('/api/plans/'+saved['plan_id']).json()['revision']==1
    with TestClient(app) as stranger:
        assert stranger.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation).status_code==404


def test_expired_storage_rolls_back_revision_and_mutation_receipt(scenario,monkeypatch):
    client,_app,saved,mutation,clock,_calls,_Planner,_=scenario
    dump=PlanResponse.model_dump_json
    def expire_after_serialization(self,*args,**kwargs):
        result=dump(self,*args,**kwargs);clock[0]=61;return result
    with monkeypatch.context() as patch:
        patch.setattr(PlanResponse,'model_dump_json',expire_after_serialization)
        result=client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation)
    assert result.status_code==422 and result.json()['code']=='SEARCH_INCOMPLETE'
    assert client.get('/api/plans/'+saved['plan_id']).json()['revision']==1
    clock[0]=0
    retry=client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation)
    assert retry.status_code==200,retry.text
    assert retry.json()['saved']['revision']==2


@pytest.mark.parametrize('as_job',[False,True])
def test_completed_late_commit_is_recoverable_and_retry_does_not_duplicate(scenario,monkeypatch,as_job):
    client,app,saved,mutation,clock,calls,_Planner,_=scenario
    store=app.state.plan_store;append=store.append
    def late_commit(**kwargs):
        result=append(**kwargs);clock[0]=61;return result
    headers={'Prefer':'respond-async','X-Request-ID':'late-change-commit'} if as_job else {}
    with monkeypatch.context() as patch:
        patch.setattr(store,'append',late_commit)
        result=completed(client,client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation,headers=headers))
    assert result.status_code==422,result.text
    assert result.json()['planning_diagnostics']['committed_revision']==2
    assert client.get('/api/plans/'+saved['plan_id']).json()['revision']==2
    clock[0]=0
    retry=client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation)
    assert retry.status_code==200 and retry.json()['saved']['revision']==2
    assert len(calls)==1


def test_legacy_has_no_new_deadline(scenario,monkeypatch):
    client,_app,saved,mutation,clock,calls,Planner,settings=scenario
    legacy=__import__('dataclasses').replace(settings,library_search_policy='legacy')
    for module in (plan,personal):monkeypatch.setattr(module,'get_settings',lambda:legacy)
    create=Planner.create
    def late(self,**kwargs):
        clock[0]=61
        return create(self,**kwargs)
    monkeypatch.setattr(Planner,'create',late)
    result=client.post('/api/personal/plans/'+saved['plan_id']+'/change',json=mutation)
    assert result.status_code==200,result.text
    assert calls==[None]


@pytest.mark.asyncio
async def test_external_cancellation_joins_current_worker_without_deadline_error(monkeypatch):
    import asyncio
    from threading import Event
    from types import SimpleNamespace

    monkeypatch.setenv('SMAKO_PLAN_PROCESSES','0')  # watches the worker thread's events

    started=Event();finished=Event()
    def work():
        started.set()
        try:
            while True:
                plan_jobs.check_cancelled()
                time.sleep(.001)
        finally:
            finished.set()
    async def operation():return await plan._run_personal_thread(work)
    task=asyncio.create_task(plan._with_current_deadline(SimpleNamespace(library_search_policy='smako-current-library-v2'),operation))
    assert await asyncio.to_thread(started.wait,1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):await task
    assert finished.is_set()
    assert plan_jobs._planning_deadline.get() is None


def test_new_intent_survives_owned_get_and_cannot_silently_revert_to_legacy(scenario,monkeypatch):
    from dataclasses import replace

    client,_app,saved,_mutation,_clock,_calls,_Planner,settings=scenario
    revision=client.get('/api/personal/state').json()['revision']
    body={**saved['request'],'variation_intent':{'version':'explicit-over-default-v2',
        'field_origins':{'max_same_primary_ingredient_meals':'default'}}}
    body['personal']={**body['personal'],'pantry_revision':revision}
    template=PlanResponse.model_validate(saved['plan'])
    template.personal.pantry_revision=revision
    async def build(*args):return template
    monkeypatch.setattr(plan,'_run_admitted_plan',build)
    created=client.post('/api/plans',json=body)
    assert created.status_code==201,created.text
    created=created.json()
    assert client.get('/api/plans/'+created['plan_id']).json()['request']['variation_intent']==body['variation_intent']
    legacy=replace(settings,library_search_policy='legacy')
    for module in (plan,personal):monkeypatch.setattr(module,'get_settings',lambda:legacy)
    assert client.get('/api/plans/'+created['plan_id']).status_code==200
    mutation={'action':'recalculate','revision':1,'pantry_revision':client.get('/api/personal/state').json()['revision']}
    rejected=client.post('/api/personal/plans/'+created['plan_id']+'/change',json=mutation)
    assert rejected.status_code==422 and rejected.json()['code']=='SEARCH_POLICY_UNAVAILABLE'
    assert client.post('/api/plans',json=body).json()['code']=='SEARCH_POLICY_UNAVAILABLE'
    assert client.get('/api/plans/'+created['plan_id']).json()['revision']==1


def test_state_says_whether_this_person_can_still_change_the_plan(scenario):
    client, app, saved, *_ = scenario
    known = lambda who, plan_id: who.get('/api/personal/state', params={'plan_id': plan_id}).json()['plan_known']
    assert known(client, saved['plan_id']) is True
    assert known(client, 'finns-inte') is False
    with TestClient(app) as somebody_else:
        assert known(somebody_else, saved['plan_id']) is False
    assert 'plan_known' not in client.get('/api/personal/state').json()
