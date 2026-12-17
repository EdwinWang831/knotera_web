"""OpenAI-compatible per-user model transport; endpoints come from a fixed allowlist."""
import json
import os

import httpx

from classroom.providers import ProviderError, note_model


class PersonalModel:
    def __init__(self):
        self.key = os.getenv('BOOK_USER_WEAK_KEY', '')
        self.base = os.getenv('BOOK_USER_WEAK_BASE', '')
        self.model = os.getenv('BOOK_USER_WEAK_MODEL', '')

    def payload(self, system, context, tokens, stream, json_output=False):
        if not self.key or not self.base or not self.model:
            raise ProviderError('请先在“账号与服务”中填写自己的轻量模型 API Key 和模型名称。')
        note_model(self.model)
        return {'model': self.model, 'messages': [{'role': 'system', 'content': system},
                {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                'max_tokens': min(tokens, 12000), 'stream': stream,
                **({'response_format': {'type': 'json_object'}} if json_output else {})}

    async def analyze(self, system, context, tokens=12000, json_output=False):
        payload = self.payload(system, context, tokens, False, json_output)
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), trust_env=False, follow_redirects=False) as c:
                r = await c.post(self.base + '/chat/completions', headers={'Authorization': 'Bearer ' + self.key}, json=payload)
            r.raise_for_status()
            choice = r.json()['choices'][0]
            text = choice['message'].get('content') or ''
            if choice.get('finish_reason') in ('length', 'content_filter') or not text.strip():
                raise ProviderError('个人模型的回答不完整，请检查模型设置或稍后重试。')
            return text
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            raise ProviderError('个人模型暂时不可用，请检查自己的 API Key、模型名称和额度。') from None

    async def stream(self, system, context, tokens=12000):
        payload = self.payload(system, context, tokens, True)
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), trust_env=False, follow_redirects=False) as c:
                async with c.stream('POST', self.base + '/chat/completions', headers={'Authorization': 'Bearer ' + self.key}, json=payload) as r:
                    r.raise_for_status()
                    written, finished = False, False
                    async for line in r.aiter_lines():
                        if not line.startswith('data:'):
                            continue
                        value = line[5:].strip()
                        if value == '[DONE]':
                            break
                        for choice in json.loads(value).get('choices', []):
                            if choice.get('finish_reason') in ('length', 'content_filter'):
                                raise ProviderError('个人模型的回答被截断，请重试。')
                            if choice.get('finish_reason') == 'stop':
                                finished = True
                            text = choice.get('delta', {}).get('content') or ''
                            if text:
                                written = True
                                yield text
                    if not written or not finished:
                        raise ProviderError('个人模型的回答中断，请重试。')
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            raise ProviderError('个人模型暂时不可用，请检查自己的 API Key、模型名称和额度。') from None
