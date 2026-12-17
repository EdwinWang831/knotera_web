"""Model routing contracts; all provider calls are mocked, no paid API use."""
import asyncio
import json

import httpx
import pytest

from classroom import routing
from classroom.providers import MODEL_TRACE, note_model
from classroom.store import Store

CTX = {'question': '解释这一步', 'document': '数学分析', 'page': 1,
       'sources': [{'id': 'selection', 'page': 1, 'text': 'f 连续，为什么可以交换极限与积分？'}], 'history': []}
CLIENT = httpx.AsyncClient


@pytest.fixture
def router(tmp_path, monkeypatch):
    for name in ('TYPESAFE_API_KEY', 'QWEN_MAX_API_KEY', 'DASHSCOPE_API_KEY', 'BOOK_MAX_DAILY_CALLS', 'BOOK_JEV_DAILY_CALLS'):
        monkeypatch.delenv(name, raising=False)
    class Local:
        async def analyze_stream(self, system, context):
            self.context = context
            note_model('local-test')
            yield 'local answer'
        async def analyze(self, system, context):
            note_model('local-test')
            return 'local answer'
    return routing.AskRouter(Store(tmp_path), Local())


def mock_http(monkeypatch, handler):
    monkeypatch.setattr(routing.httpx, 'AsyncClient', lambda **kw: CLIENT(transport=httpx.MockTransport(handler)))


def decision(choice='basic', confidence=.95, visual=.1, sufficient=.9, probabilities=None, picture=None):
    answers = {
        'action': {'type':'choice','choice':'answer','confidence':.95,'probabilities':{'answer':.97,'retrieve':.01,'inspect':.01,'clarify':.01}},
        'difficulty': {'type': 'choice', 'choice': choice, 'confidence': confidence,
                       'probabilities': probabilities or {k: .96 if k == choice else .02 for k in ['basic', 'standard', 'hard']}},
        'needs_image': {'type': 'noul', 'noul': visual}, 'context_sufficient': {'type': 'noul', 'noul': sufficient}}
    if picture is not None:
        answers['picture'] = {'type': 'choice', 'choice': 'complex' if picture >= .5 else 'simple', 'confidence': max(picture, 1 - picture),
                              'probabilities': {'simple': round(1 - picture, 2), 'complex': picture}}
    return {'model': 'jev-1.13.0', 'answers': answers, 'usage': {'input_tokens': 100}}


@pytest.mark.parametrize('choice,probabilities,visual,want', [
    ('basic', None, .1, 'local'),
    ('standard', None, .1, 'local'),                                     # a derivation that follows the book: the local model
    ('hard', None, .1, 'max'),
    ('basic', None, .95, 'max'),                                         # only Max reads the page image
    ('standard', {'basic': .05, 'standard': .4, 'hard': .55}, .1, 'max'),   # hesitating, but more likely hard than not
    ('standard', {'basic': .1, 'standard': .55, 'hard': .35}, .1, 'local'),
])
def test_decisions(router, monkeypatch, choice, probabilities, visual, want):
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test-jev'); monkeypatch.setenv('QWEN_MAX_API_KEY', 'test-max')
    def handler(req):
        body = json.loads(req.content)
        assert req.url == 'https://api.typesafe.ai/v1/systemone'
        assert body['state']['sources'][0]['id'] == 'selection'
        assert body['questions']['difficulty']['type'] == 'choice' and set(body['questions']['difficulty']['criteria']) == {'basic', 'standard', 'hard'}
        assert {'visualize', 'picture'} <= set(body['questions']) and 'task' not in body['questions']
        return httpx.Response(200, json=decision(choice, visual=visual, probabilities=probabilities))
    mock_http(monkeypatch, handler)
    result = asyncio.run(router.decide(CTX))
    assert result['selected'] == want and result['reason'] == 'jev'
    assert result['difficulty'] == choice and result['task'] == ('routine' if choice == 'basic' else 'reasoning')


def test_how_hard_is_hard_enough_for_max(router, monkeypatch):
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test-jev'); monkeypatch.setenv('QWEN_MAX_API_KEY', 'test-max')
    data = decision('standard', probabilities={'basic': .1, 'standard': .55, 'hard': .35})
    mock_http(monkeypatch, lambda req: httpx.Response(200, json=data))
    assert asyncio.run(router.decide(CTX))['selected'] == 'local'
    monkeypatch.setenv('BOOK_MAX_HARD', '0.3')
    route = asyncio.run(router.decide(CTX))
    assert route['selected'] == 'max' and route['hard'] == .35


@pytest.mark.parametrize('picture,want', [(.2, 'local'), (.8, 'max'), (None, None)])
def test_who_would_draw_a_picture(router, monkeypatch, picture, want):
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test-jev')
    mock_http(monkeypatch, lambda req: httpx.Response(200, json=decision(picture=picture)))
    route = asyncio.run(router.decide(CTX))
    assert route.get('picture_writer') == want and route['reason'] == 'jev'


@pytest.mark.parametrize('bad', ['status', 'missing', 'nan', 'unknown', 'timeout'])
def test_invalid_decisions_fall_back(router, monkeypatch, bad):
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test')
    def handler(req):
        if bad == 'timeout': raise httpx.ReadTimeout('no', request=req)
        d = decision()
        if bad == 'missing': d.pop('answers')
        if bad == 'nan': d['answers']['difficulty']['confidence'] = 'nan'
        if bad == 'unknown': d['answers']['difficulty']['choice'] = 'injected-model'
        return httpx.Response(503 if bad == 'status' else 200, json=d)
    mock_http(monkeypatch, handler)
    r = asyncio.run(router.decide(CTX))
    assert r['selected'] == 'local' and r['reason'] == 'jev_unavailable'


def test_caps_persist_and_missing_key_is_explicit(router, monkeypatch):
    r = asyncio.run(router.decide(CTX, 'deep'))
    assert r['recommended'] == 'max' and r['selected'] == 'local' and r['notice']
    assert router.reserve('test', 1)
    second = routing.AskRouter(router.store, router.spark)
    assert not second.reserve('test', 1)
    assert not second.reserve('disabled', 0)


def test_manual_bypasses_jev_and_cap_skips_request(router, monkeypatch):
    monkeypatch.setenv('TYPESAFE_API_KEY', 'test'); monkeypatch.setenv('QWEN_MAX_API_KEY', 'test')
    monkeypatch.setenv('BOOK_JEV_DAILY_CALLS', '0')
    mock_http(monkeypatch, lambda req: pytest.fail('HTTP must not run'))
    assert asyncio.run(router.decide(CTX, 'deep'))['reason'] == 'manual'
    assert asyncio.run(router.decide(CTX))['reason'] == 'jev_daily_limit'


def test_max_stream_vision_usage_and_trace(router, monkeypatch):
    monkeypatch.setenv('QWEN_MAX_API_KEY', 'test')
    def handler(req):
        body = json.loads(req.content)
        assert body['model'] == 'qwen3.8-max' and body['reasoning_effort'] == 'medium'
        assert body['messages'][1]['content'][1]['type'] == 'image_url'
        events = [{'choices':[{'delta':{'content':'answer'},'finish_reason':'stop'}]}, {'choices':[], 'usage':{'total_tokens':42}}]
        return httpx.Response(200, text=''.join('data: '+json.dumps(e)+'\n\n' for e in events)+'data: [DONE]\n\n')
    mock_http(monkeypatch, handler)
    async def run():
        r = await router.decide(CTX, 'deep')
        pieces = [p async for p in router.stream('sys',CTX,r,'data:image/jpeg;base64,AA==')]
        assert MODEL_TRACE.get() is None
        return pieces, r
    pieces, r = asyncio.run(run())
    assert pieces == ['answer'] and r['actual_model'] == 'qwen3.8-max'
    assert r['attempts'][0]['usage']['total_tokens'] == 42


@pytest.mark.parametrize('failure', ['http','interrupted','truncated','cap'])
def test_max_fallback_resets_partial_text_and_removes_image_claim(router, monkeypatch, failure):
    monkeypatch.setenv('QWEN_MAX_API_KEY', 'test')
    if failure == 'cap': monkeypatch.setenv('BOOK_MAX_DAILY_CALLS', '0')
    def handler(req):
        if failure == 'cap': pytest.fail('over-cap request')
        if failure == 'http': return httpx.Response(401)
        event = {'choices':[{'delta':{'content':'partial'},'finish_reason':'length' if failure == 'truncated' else None}]}
        return httpx.Response(200, text='data: '+json.dumps(event)+'\n\n')
    mock_http(monkeypatch, handler)
    async def run():
        r = await router.decide(CTX, 'deep')
        pieces = [p async for p in router.stream('sys',{**CTX,'image_reference':{'page':1}},r,'image')]
        return pieces, r
    pieces, r = asyncio.run(run())
    assert pieces[-1] == 'local answer' and r['actual_model'] == 'local-test' and r['notice']
    if failure != 'cap': assert None in pieces
    assert 'image_reference' not in router.spark.context and 'image_unavailable' in router.spark.context
    assert r['selected'] == 'local'


def test_trace_isolated_across_concurrent_requests(router):
    async def run():
        async def one(name):
            r = {'selected':'local','attempts':[]}
            token = MODEL_TRACE.set(r)
            await asyncio.sleep(0)
            note_model(name)
            MODEL_TRACE.reset(token)
            return r
        return await asyncio.gather(one('A'),one('B'))
    a,b = asyncio.run(run())
    assert a['actual_model'] == 'A' and b['actual_model'] == 'B'


@pytest.mark.parametrize('action', ['answer','retrieve','inspect','clarify'])
def test_next_actions(router, monkeypatch, action):
    monkeypatch.setenv('TYPESAFE_API_KEY','test'); monkeypatch.setenv('QWEN_MAX_API_KEY','test')
    data=decision()
    data['answers']['action']={'choice':action,'confidence':.98,'probabilities':{k:1.0 if k==action else 0.0 for k in routing.QUESTIONS['action']['criteria']}}
    mock_http(monkeypatch, lambda req:httpx.Response(200,json=data))
    assert asyncio.run(router.decide(CTX))['action']==action


def test_router_includes_distant_theorem_before_budget_exhaustion(router, monkeypatch):
    monkeypatch.setenv('TYPESAFE_API_KEY','test')
    ctx={**CTX,'sources':[{'id':'selection','page':1,'text':'s'*5000}]+[{'id':'n'+str(i),'page':1,'text':'n'*5000} for i in range(8)]+[{'id':'theorem','page':30,'text':'Theorem 2.7'}]}
    def handler(req):
        sources=json.loads(req.content)['state']['sources']
        assert any(s['id']=='theorem' for s in sources)
        assert sum(len(s['text']) for s in sources)<=14000
        return httpx.Response(200,json=decision())
    mock_http(monkeypatch,handler)
    asyncio.run(router.decide(ctx))


@pytest.mark.parametrize('status,issues,want',[
 ('accept',[],'accept'),
 ('revise',[{'kind':'assumption','detail':'Missing continuity assumption','source_ids':['selection']}],'revise'),
 ('revise',[{'kind':'citation','detail':'invented','source_ids':['missing']}],'unavailable'),
 ('revise',[],'unavailable')])
def test_review_contract(router,monkeypatch,status,issues,want):
    monkeypatch.setenv('QWEN_MAX_API_KEY','test')
    async def reply(system,context,trace,image):
        assert 'candidate_answer' in context
        yield json.dumps({'status':status,'issues':issues})
    monkeypatch.setattr(router,'max_stream',reply)
    result=asyncio.run(router.review(CTX,{'answer':'candidate','cites':[]}))
    assert result['status']==want


@pytest.mark.parametrize('question,action,confidence,probs,sufficient', [
    ('给我讲一下这两道题','clarify',.48,{'clarify':.61,'retrieve':0,'answer':.30,'inspect':.09},.73),
    ('这一段是什么意思？','answer',.52,{'clarify':.25,'retrieve':.01,'answer':.64,'inspect':.10},.76),
])
def test_live_french_exercise_decisions_do_not_veto_readable_selection(router,monkeypatch,question,action,confidence,probs,sufficient):
    monkeypatch.setenv('TYPESAFE_API_KEY','test');monkeypatch.setenv('QWEN_MAX_API_KEY','test')
    context={**CTX,'question':question,'selected_source':'selection','sources':[{'id':'selection','page':1,
        'text':r'Exercice 1. Trouver la solution générale des EDOs suivantes: (a) $x^{\prime\prime}+3x^{\prime}-28x=0$; (b) $9x^{\prime\prime}-12x^{\prime}+4x=0$.'}]}
    data=decision(sufficient=sufficient,visual=.53)
    data['answers']['action']={'choice':action,'confidence':confidence,'probabilities':probs}
    def handler(req):
        state=json.loads(req.content)['state']
        assert state['selected_source']=='selection' and 'Exercice 1' in state['sources'][0]['text']
        return httpx.Response(200,json=data)
    mock_http(monkeypatch,handler)
    route=asyncio.run(router.decide(context))
    # the hesitation decides the action; the model still follows how hard the exercise is (here basic)
    assert route['action']=='answer' and route['selected']=='local'
    assert route['action_policy']=='grounded_selection_fallback'


@pytest.mark.parametrize('sufficient,text,confidence,want', [(.2,'Readable',.48,'retrieve'),(.8,'',.48,'retrieve'),(.8,'Readable',.95,'clarify')])
def test_selection_fallback_preserves_missing_context_and_confident_clarification(router,monkeypatch,sufficient,text,confidence,want):
    monkeypatch.setenv('TYPESAFE_API_KEY','test')
    data=decision(sufficient=sufficient)
    data['answers']['action']={'choice':'clarify','confidence':confidence,'probabilities':{'clarify':.97,'answer':.01,'retrieve':.01,'inspect':.01}}
    mock_http(monkeypatch,lambda req:httpx.Response(200,json=data))
    context={**CTX,'selected_source':'selection','sources':[{'id':'selection','page':1,'text':text}]}
    assert asyncio.run(router.decide(context))['action']==want


def test_the_local_model_is_held_to_json_for_answers_and_search_phrases(tmp_path, monkeypatch):
    """Answers and search phrases are JSON objects: the local Qwen is asked for response_format json_object, so a
    formula's backslashes or quotes cannot break the object. Other local calls (a picture program) are not."""
    from classroom import providers
    monkeypatch.setenv('CLASSROOM_LLM_URL', 'http://llm.test'); monkeypatch.setenv('CLASSROOM_ASR_URL', 'http://asr.test')
    sent = []
    def handler(req):
        body = json.loads(req.content); sent.append(body)
        reply = json.dumps({'answer': '$\\frac{1}{2}$', 'cites': []}) if 'answer' in body['messages'][0]['content'] else json.dumps({'queries': ['可微']})
        if body['stream']:
            return httpx.Response(200, text='data: ' + json.dumps({'choices': [{'delta': {'content': reply}}]}) + '\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={'choices': [{'message': {'content': reply}, 'finish_reason': 'stop'}]})
    monkeypatch.setattr(providers.httpx, 'AsyncClient', lambda **kw: CLIENT(transport=httpx.MockTransport(handler)))
    spark = providers.Spark()
    router = routing.AskRouter(Store(tmp_path), spark)
    async def run():
        route = {'selected': 'local', 'attempts': []}
        pieces = [p async for p in router.stream('只返回 answer 的 JSON', CTX, route)]
        queries, _ = await router.search_queries({**CTX, 'retrieval_rounds': []})
        picture = await spark.analyze('写一段程序', {'question': 'q'})
        return pieces, route, queries, picture
    pieces, route, queries, picture = asyncio.run(run())
    assert json.loads(''.join(pieces))['answer'] == '$\\frac{1}{2}$' and route['actual_model'] == 'qwen3.8-flash-next'
    assert [b.get('response_format') for b in sent] == [{'type': 'json_object'}, {'type': 'json_object'}, None]
    assert queries == ['可微'] and providers.JSON_REPLY.get() is False


def test_an_accounts_strong_key_goes_only_to_its_own_service(monkeypatch):
    from classroom import semantic
    for name in ('BOOK_EMBEDDING', 'BOOK_EMBEDDING_URL', 'BOOK_EMBEDDING_KEY', 'QWEN_MAX_BASE_URL', 'QWEN_MAX_API_KEY', 'DASHSCOPE_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('CLASSROOM_SELF_SERVICE', '1')
    monkeypatch.setenv('BOOK_USER_STRONG_KEY', 'sk-user-strong')
    # a DeepSeek or OpenAI key is never sent to DashScope for vectors
    for base in ('https://api.deepseek.com/v1', 'https://api.openai.com/v1', ''):
        monkeypatch.setenv('BOOK_USER_STRONG_BASE', base)
        assert semantic.settings() is None
    monkeypatch.setenv('BOOK_USER_STRONG_BASE', semantic.DASHSCOPE)
    config = semantic.settings()
    assert config['url'] == semantic.DASHSCOPE + '/embeddings' and config['key'] == 'sk-user-strong'
    # the library's own process keeps its own key
    monkeypatch.delenv('CLASSROOM_SELF_SERVICE')
    monkeypatch.setenv('QWEN_MAX_API_KEY', 'owner-key')
    assert semantic.settings()['key'] == 'owner-key'
