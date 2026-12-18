import asyncio
import sqlite3
import time
from urllib.parse import parse_qs

import httpx
import pytest

from xixu_hub.models import provider_http_error
from xixu_hub.privacy import RedactionPolicy
from xixu_hub.search_tools import DESTINATION, WebSearch
from xixu_hub.store import Store
from xixu_hub.telemetry import Telemetry


def test_review_and_destination_binding_precede_search(tmp_path, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == 'POST'
        assert str(request.url) == 'http://127.0.0.1:8888/search'
        assert 'x-subscription-token' not in request.headers
        assert parse_qs(request.content.decode()) == {'q': ['[姓名已隐藏]的通知'], 'format': ['json']}
        row = {'title': '通知', 'url': 'https://example.org/notice', 'content': '<b>公开摘要</b>'}
        return httpx.Response(200, json={'results': [row, row, {'url': '/private'}]})

    client = httpx.AsyncClient

    def make_client(**options):
        assert not options['trust_env'] and not options['follow_redirects']
        return client(**options, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(httpx, 'AsyncClient', make_client)
    search = WebSearch(tmp_path, {}, lambda q: q.replace('合成人名', '[姓名已隐藏]'))
    settings = search.save(True, provider='searxng', port=8888)
    query = '合成人名的通知'
    with pytest.raises(ValueError, match='目的地'):
        asyncio.run(search.search(query, destination=DESTINATION))
    preview = asyncio.run(search.search(query, destination=settings['destination'], review_query=True))
    assert preview['requires_review'] and not calls
    result = asyncio.run(search.search(preview['query'], destination=settings['destination'], review_query=True))
    assert len(calls) == 1
    assert result['results'] == [{'title': '通知', 'url': 'https://example.org/notice', 'text': '公开摘要'}]


def test_entity_windows_and_unavailable_model(tmp_path, monkeypatch):
    monkeypatch.setenv('XIXU_GLINER_PATH', str(tmp_path / 'missing'))
    policy = RedactionPolicy(tmp_path)

    class LocalRecognizer:
        def predict_entities(self, text, labels, threshold):
            assert labels == ['person']
            start = text.find('示例同学')
            return [] if start < 0 else [{'start': start, 'end': start + 4}]

    policy.entity_model = LocalRecognizer()
    for offset in (196, 218):
        text = '甲' * offset + '示例同学' + '乙' * 30
        assert policy.apply(text) == text.replace('示例同学', '[姓名已隐藏]')
    policy.entity_model = None
    with pytest.raises(ValueError, match='本地人名识别不可用'):
        policy.apply('有个人名')


def test_old_traces_survive_migration_and_stage_fields_are_filtered(tmp_path):
    path = tmp_path / 'traces.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE request_traces(id TEXT, at TEXT, route TEXT, elapsed_ms INTEGER, sources INTEGER, confirmed INTEGER, outcome TEXT)')
        db.execute("INSERT INTO request_traces VALUES ('old','then','lookup',2,1,0,'completed')")
    telemetry = Telemetry(Store(path))
    telemetry.record('cloud-stream', time.monotonic(), timings={'first_text_ms': 21, 'question': '合成私人内容'})
    recent, old = telemetry.recent()
    assert recent['timings'] == {'first_text_ms': 21}
    assert old['timings'] == {} and old['id'] == 'old'


@pytest.mark.parametrize('status,hint', [(403, '权限'), (422, '协议'), (429, '限流'), (503, '稍后')])
def test_provider_error_points_to_specific_remedy(status, hint):
    assert hint in str(provider_http_error(status))
