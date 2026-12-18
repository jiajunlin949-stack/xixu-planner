"""Local page projections of explicitly synced originals, tied to the source revision."""
import io
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from .store import tokens


@contextmanager
def page_images(path, pdf):
    from PIL import Image, ImageOps
    if pdf:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(str(path)) as document:
            def render(number):
                page = document[number - 1]
                try:
                    width, height = page.get_size()
                    bitmap = page.render(scale=min(2, 1400 / max(1, width, height)))
                    try:
                        return bitmap.to_pil().convert('RGB')
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            yield len(document), render
    else:
        with Image.open(path) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError('图片像素过多。')
            def render(number):
                rgb = ImageOps.exif_transpose(image).convert('RGB')
                rgb.thumbnail((1400, 1400))
                return rgb
            yield 1, render


class PageSearch:
    def __init__(self, store, originals):
        self.store, self.originals = store, originals
        folder = os.getenv('XIXU_GRANITE_PATH')
        self.folder = Path(folder).resolve() if folder else None
        self.profile = str(self.folder or 'text-only')
        self.encoder = None
        self.build_lock = threading.Lock()
        self.model_lock = threading.Lock()
        # PDFium requires serial access even to different documents.
        self.render_lock = threading.Lock()
        with store.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS source_pages(
                document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
                version TEXT, asset TEXT, page INTEGER, pdf INTEGER, profile TEXT,
                text TEXT, embedding BLOB, PRIMARY KEY(document_id,asset,page))""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS expire_source_pages AFTER UPDATE OF version ON documents
                WHEN NEW.version != OLD.version BEGIN
                    DELETE FROM source_pages WHERE document_id=OLD.id;
                END""")

    def encode(self, value, query=False):
        import numpy as np
        with self.model_lock:
            if self.encoder is None:
                from sentence_transformers import MultiVectorEncoder
                if not self.folder or not self.folder.is_dir():
                    raise ValueError('请指定已下载且核对过的 Granite 本地目录。')
                self.encoder = MultiVectorEncoder(str(self.folder), trust_remote_code=True,
                                                  local_files_only=True)
            method = self.encoder.encode_query if query else self.encoder.encode_document
            vector = method([value], output_value=None)[0]['sentence_embedding']
            array = vector.detach().cpu().float().numpy().astype('<f4')
            if array.shape != (768,) or not np.isfinite(array).all():
                raise ValueError('图片向量不符合模型规格。')
            return array

    def build(self):
        if not self.build_lock.acquire(False):
            return {'busy': True}
        updated = skipped = failed = 0
        errors = []
        try:
            for doc in self.store.documents():
                meta = json.loads(doc['metadata'])
                for key in set(meta.get('asset_hashes', [])):
                    try:
                        with self.store.connection() as db:
                            if db.execute('SELECT 1 FROM source_pages WHERE document_id=? AND version=? AND asset=? AND profile=?',
                                          (doc['id'], doc['version'], key, self.profile)).fetchone():
                                continue
                        path = self.originals.path(key)
                        with path.open('rb') as stream:
                            header = stream.read(16)
                        pdf = header.startswith(b'%PDF-')
                        image = header.startswith((b'\x89PNG', b'\xff\xd8\xff')) or header[8:12] == b'WEBP'
                        if not pdf and not (image and self.folder):
                            skipped += 1
                            continue
                        self.originals.verify(key)
                        pages = self.extract(path, pdf)
                        with self.store.connection() as db:
                            db.execute('BEGIN IMMEDIATE')
                            current = db.execute('SELECT version FROM documents WHERE id=?', (doc['id'],)).fetchone()
                            if not current or current[0] != doc['version']:
                                continue
                            db.execute('DELETE FROM source_pages WHERE document_id=? AND asset=?', (doc['id'], key))
                            db.executemany('INSERT INTO source_pages VALUES (?,?,?,?,?,?,?,?)',
                                           [(doc['id'], doc['version'], key, n, pdf, self.profile, txt, vec)
                                            for n, txt, vec in pages])
                        updated += len(pages)
                    except Exception as exc:
                        failed += 1
                        if len(errors) < 3:
                            errors.append(f"{doc['title']}（{type(exc).__name__}）")
            return {'pages': updated, 'skipped': skipped, 'failed': failed, 'errors': errors}
        finally:
            self.build_lock.release()

    def extract(self, path, pdf):
        from contextlib import ExitStack
        with ExitStack() as stack:
            editor = None
            if pdf:
                from docling_parse import PdfEditor, PdfExtractionMode
                editor = stack.enter_context(PdfEditor(source=str(path)))
            count = editor.page_count() if editor else 1
            if count > 500:
                raise ValueError('单份原件超过 500 页。')
            pages = []
            for n in range(1, count + 1):
                text = editor.extract_text(page_no=n, extraction_mode=PdfExtractionMode.LAYOUT) if editor else ''
                embedding = None
                if self.folder:
                    with self.render_lock, page_images(path, pdf) as (_, render):
                        image = render(n)
                    with image:
                        embedding = self.encode(image).tobytes()
                pages.append((n, text or '', embedding))
            return pages

    def search(self, query, limit, owner=None):
        import heapq
        query_terms = set(tokens(query))
        warning = ''
        vector = None
        if self.folder:
            try:
                vector = self.encode(query, query=True)
            except Exception:
                warning = '图片语义模型不可用，本次只检索页面文字。'
        with self.store.connection() as db:
            rows = db.execute("""SELECT p.*, d.title FROM source_pages p JOIN documents d
                               ON d.id=p.document_id AND d.version=p.version
                               WHERE (? IS NULL OR d.source_key LIKE ?)""", (owner, f'phone:{owner}:%'))
            lexical, visual = [], []
            for row in rows:
                hit = {k: row[k] for k in ('document_id','version','asset','page','title')}
                hit['text'] = row['text'][:240]
                key = (hit['document_id'], hit['asset'], hit['page'])
                def keep(heap, score):
                    if score > 0:
                        heapq.heappush(heap, (score, key, hit))
                        if len(heap) > limit * 4:
                            heapq.heappop(heap)
                words = set(tokens(row['text']))
                keep(lexical, len(words & query_terms) / max(1, len(query_terms)))
                if vector is not None and row['embedding'] and row['profile'] == self.profile:
                    import numpy as np
                    keep(visual, float(vector @ np.frombuffer(row['embedding'], dtype='<f4')))
        scores, hits = {}, {}
        for ranking in (lexical, visual):
            for rank, (_, key, hit) in enumerate(sorted(ranking, reverse=True), 1):
                scores[key] = scores.get(key, 0) + 1 / (60 + rank)
                hits[key] = hit
        return {'results': [hits[k] for k in sorted(scores, key=scores.get, reverse=True)[:limit]], 'warning': warning}

    def preview(self, document_id, version, asset, number, owner=None):
        with self.store.connection() as db:
            row = db.execute("""SELECT pdf FROM source_pages p JOIN documents d ON d.id=p.document_id AND d.version=p.version
                WHERE p.document_id=? AND p.version=? AND asset=? AND page=? AND (? IS NULL OR d.source_key LIKE ?)""",
                (document_id, version, asset, number, owner, f'phone:{owner}:%')).fetchone()
        if row is None:
            raise KeyError('资料已更新，请重新检索。')
        with self.render_lock, page_images(self.originals.path(asset), row[0]) as (_, render), render(number) as image:
            buffer = io.BytesIO()
            if owner is not None:
                image.thumbnail((900, 900))
            image.save(buffer, format='JPEG', quality=78 if owner else 88)
            return buffer.getvalue()
