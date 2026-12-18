"""Explicit public-web searches. Private RAG context is never accepted here."""
import asyncio
import html
import ipaddress
import json
import re
import threading
from urllib.parse import urlsplit

import httpx

from .privacy import redact


DESTINATION = 'https://api.search.brave.com/res/v1/web/search'


def public_web_url(value):
    try:
        value = str(value or '')
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or len(value) > 4096:
            return ''
        if parsed.port is not None and parsed.port not in (80, 443):
            return ''
        host = parsed.hostname.lower().rstrip('.')
        if host == 'localhost' or host.endswith(('.local', '.internal')) or '.' not in host:
            return ''
        try:
            ipaddress.ip_address(host)
            return ''
        except ValueError:
            return parsed.geturl()
    except ValueError:
        return ''


class WebSearch:
    def __init__(self, directory, vault, redactor=redact):
        self.redact = redactor
        self.path, self.vault = directory / 'web-search.json', vault
        self.lock = threading.RLock()

    def read(self):
        with self.lock:
            return json.loads(self.path.read_text('utf-8')) if self.path.exists() else {'enabled': False}

    def public(self):
        config = self.read()
        local = config.get('provider') == 'searxng'
        port = config.get('port', 8080)
        key = bool(self.vault.get('tool:brave-search'))
        return {'enabled': bool(config.get('enabled')), 'provider': 'SearXNG' if local else 'Brave Search',
                'provider_id': 'searxng' if local else 'brave', 'port': port,
                'destination': f'http://127.0.0.1:{port}/search' if local else DESTINATION,
                'key_configured': key, 'ready': local or key}

    def save(self, enabled, api_key=None, clear_key=False, provider='brave', port=8080):
        if provider not in ('brave', 'searxng') or not 1 <= port <= 65535:
            raise ValueError('搜索服务或端口无效。')
        with self.lock:
            if clear_key:
                self.vault.set('tool:brave-search', '')
            elif api_key is not None and api_key.strip():
                key = api_key.strip()
                if not 8 <= len(key) <= 500 or any(char.isspace() for char in key):
                    raise ValueError('搜索密钥格式无效。')
                self.vault.set('tool:brave-search', key)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'enabled': bool(enabled), 'provider': provider, 'port': port}), encoding='utf-8')
            temporary.replace(self.path)
        return self.public()

    async def search(self, query, limit=5, destination=None, review_query=False):
        settings = self.public()
        local = settings['provider_id'] == 'searxng'
        # Older clients only previewed Brave's fixed endpoint.
        if (destination or DESTINATION) != settings['destination']:
            raise ValueError('搜索目的地已改变，请重新核对。')
        if not settings['enabled'] or not settings['ready']:
            raise ValueError('请在电脑管理页启用联网搜索并保存搜索服务密钥。')
        entered = query.strip()
        query = (await asyncio.to_thread(self.redact, entered)).strip()
        if not query or len(query) > 2000:
            raise ValueError('请核对本次公开搜索词。')
        if review_query and query != entered:
            return {'requires_review': True, 'query': query, 'destination': settings['destination']}
        try:
            options = {'data': {'q': query, 'format': 'json'}} if local else {
                'params': {'q': query, 'count': min(max(limit, 1), 8)},
                'headers': {'X-Subscription-Token': self.vault.get('tool:brave-search')}}
            async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), follow_redirects=False,
                                         trust_env=not local, headers={'Accept': 'application/json'}) as client:
                async with client.stream('POST' if local else 'GET', settings['destination'], **options) as response:
                    response.raise_for_status()
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > 2 * 1024 * 1024:
                            raise ValueError('搜索服务响应过大，本次未截断返回。')
                        chunks.append(chunk)
                    value = json.loads(b''.join(chunks))
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            raise ValueError('联网搜索未完成，请核对网络、搜索密钥和服务额度。') from exc
        results, seen = [], set()
        clean = lambda text: html.unescape(re.sub(r'<[^>]*>', '', str(text)))
        envelope = value if local or not isinstance(value, dict) else value.get('web', {'results': []})
        if not isinstance(envelope, dict) or not isinstance(envelope.get('results'), list):
            raise ValueError('搜索服务没有返回结果列表，请检查 JSON 输出配置。')
        for row in envelope['results']:
            if not isinstance(row, dict):
                continue
            url = public_web_url(row.get('url', ''))
            if not url or url in seen:
                continue
            seen.add(url)
            results.append({'title': clean(row.get('title', '网页'))[:200], 'url': url,
                            'text': clean(row.get('content' if local else 'description', ''))[:1800]})
            if len(results) >= limit:
                break
        return {'results': results, 'query': query, 'provider': settings['provider'],
                'content_scope': 'search_snippets', 'private_context_sent': False}
