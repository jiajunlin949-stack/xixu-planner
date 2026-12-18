from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from xixu_hub.originals import Originals
from xixu_hub.page_search import PageSearch
from xixu_hub.store import Store
from xixu_hub.vectors import Retriever


def test_page_search_uses_current_version_and_paired_device(tmp_path, monkeypatch):
    store = Store(tmp_path / 'db')
    originals = Originals(tmp_path / 'originals')
    monkeypatch.delenv('XIXU_GRANITE_PATH', raising=False)
    pages = PageSearch(store, originals)
    asset = originals.put(b'%PDF-page-fixture')
    source = 'phone:first:note'
    meta = {'asset_hashes': [asset]}
    doc = store.upsert(source, '答辩通知', '', meta)
    monkeypatch.setattr(pages, 'extract', lambda path, pdf: [(1, '周五答辩', None)])
    assert pages.build()['pages'] == 1
    assert pages.build()['pages'] == 0
    assert pages.search('答辩', 5, 'first')['results'][0]['page'] == 1
    assert not pages.search('答辩', 5, 'second')['results']
    with pytest.raises(KeyError):
        pages.preview(doc['document_id'], doc['version'], asset, 1, 'second')
    store.upsert(source, '新通知', '取消', {})
    assert not pages.search('答辩', 5)['results']
    with store.connection() as db:
        assert db.execute('SELECT count(*) FROM source_pages').fetchone()[0] == 0


def test_text_search_returns_while_vector_lock_is_held(tmp_path):
    store = Store(tmp_path / 'db')
    store.upsert('notice', '答辩', '答辩周五举行')
    retriever = Retriever(store, tmp_path, enabled=True)
    ready, release = Event(), Event()

    def hold_index():
        with retriever.lock:
            ready.set()
            release.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(hold_index)
        try:
            assert ready.wait(2)
            response = retriever.search('答辩')
            assert response['results'] and not response['semantic_available']
            assert '本次已检索电脑文字资料' in response['warning']
        finally:
            release.set()
            task.result()
