"""Read-only TicNote adapter based on ticnote-api skill; managed Spark transport."""
import asyncio
from contextvars import ContextVar
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT.parent / '.env', override=False)


MODEL_TRACE = ContextVar('book_model_trace', default=None)
# Set while a caller needs the reply as one JSON object: the local Qwen is then held to JSON output (a formula's
# backslashes and quotes can no longer break the object). GLM, the fallback, has no such mode and is asked as before.
JSON_REPLY = ContextVar('book_json_reply', default=False)


def note_model(name):
    trace = MODEL_TRACE.get()
    if trace is not None:
        trace['actual_model'] = name
        trace['attempts'].append({'model': name})


class ProviderError(Exception):
    pass


class TicNote:
    # Same prefix routing as ticnote-api/scripts/common.py. Never log credentials.
    ROUTES = {'tnovs_sit_sk_': 'https://ainote-sit-api.mobvoi.com',
              'tnovs_sk_': 'https://ainote-api.mobvoi.com',
              'tncn_sit_sk_': 'https://voice-api-sit.ticnote.cn',
              'tncn_sk_': 'https://voice-api.ticnote.cn'}
    AUDIO_TYPES = {'mp3','wav','m4a','caf','aac','opus','ogg','flac','mp4','mov','upload_recording','recording_file'}

    def __init__(self):
        self.key = os.environ.get('TICNOTE_APPKEY', '').strip()
        self.base = next((v for k, v in self.ROUTES.items() if self.key.startswith(k)), None)
        self.token = None
        self.expires = 0
        self.lock = asyncio.Lock()

    async def login(self):
        async with self.lock:
            if self.token and time.time() < self.expires:
                return
            if not self.base:
                raise ProviderError('请在本机 .env 中配置有效的 TICNOTE_APPKEY。')
            try:
                async with httpx.AsyncClient(timeout=30) as c:
                    r = await c.post(self.base + '/api/p1/appkey/login', json={'appkey': self.key})
                    r.raise_for_status()
                    data = r.json()
                token = (data.get('data') or {}).get('token')
                if not token:
                    raise ProviderError('TicNote 认证失败，请检查本地凭证或账户状态。')
                self.token, self.expires = token, time.time() + 23 * 3600
            except (httpx.HTTPError, ValueError):
                raise ProviderError('TicNote 认证连接失败，请稍后重试。') from None

    async def get(self, path, params=None):
        for attempt in range(2):
            await self.login()
            try:
                async with httpx.AsyncClient(timeout=40) as c:
                    r = await c.get(self.base + path, params=params, headers={'Authorization': 'Bearer ' + self.token})
                if r.status_code == 401 and attempt == 0:
                    self.token = None
                    continue
                r.raise_for_status()
                data = r.json()
                if data.get('code') not in (None, 0, 200):
                    raise ProviderError('TicNote 返回业务错误，请检查账户权限。')
                return data.get('data', data)
            except (httpx.HTTPError, ValueError):
                raise ProviderError('无法读取 TicNote，请检查网络或账户权限。') from None
        raise ProviderError('TicNote 登录已失效。')

    async def projects(self):
        data = await self.get('/api/v2/file-index/chats')
        rows = data.get('chats', []) if isinstance(data, dict) else data
        return [{'id': str(p.get('project_id') or p.get('projectInfo', {}).get('id') or p.get('id')),
                 'name': p.get('name') or p.get('project_name') or '未命名项目',
                 'count': p.get('projectInfo', {}).get('fileNum', 0)} for p in rows or []]

    async def recordings(self, project):
        data = await self.get('/api/v1/file-index/file-tree', {'rootId': project})
        rows = data.get('fileTree', []) if isinstance(data, dict) else data
        result = []
        def walk(nodes, folder=''):
            for row in nodes or []:
                name = row.get('name') or row.get('fileName') or '未命名录音'
                children = row.get('children')
                if children or row.get('type') == 'directory':
                    walk(children, folder + name + ' / ')
                elif row.get('fileType') in self.AUDIO_TYPES or Path(name).suffix.lower()[1:] in self.AUDIO_TYPES:
                    result.append({'id': str(row['id']), 'name': name, 'folder': folder})
        walk(rows)
        return result

    async def detail(self, record):
        if not str(record).isdigit():
            raise ProviderError('录音标识无效。')
        detail = await self.get('/api/v2/file-index/file-detail/' + str(record))
        if not isinstance(detail, dict):
            raise ProviderError('录音详情格式不正确。')
        return detail

    def audio_url(self, detail):
        url = detail.get('fileUrl') or detail.get('formatUrl')
        self.check_audio_url(url)
        return url

    @staticmethod
    def check_audio_url(url):
        p = urlsplit(url or '')
        allowed = {'cdn.ticnote.cn', 'voice-recorder-cdn.ticnote.com',
                   'tc-nj-ticnote-1324023246.cos.ap-nanjing.myqcloud.com',
                   'voice-recorder-1308581983.cos.na-siliconvalley.myqcloud.com'}
        if p.scheme != 'https' or p.hostname not in allowed or p.port not in (None, 443) or p.username:
            raise ProviderError('原音频地址不在 TicNote 已确认的存储域名内。')

    async def download(self, detail, destination, progress):
        url = self.audio_url(detail)
        temp = destination.with_suffix('.part')
        total = 0
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=120), follow_redirects=False) as c:
                for _ in range(4):
                    async with c.stream('GET', url) as r:
                        if r.is_redirect:
                            from urllib.parse import urljoin
                            url = urljoin(url, r.headers.get('location', ''))
                            self.check_audio_url(url)
                            continue
                        r.raise_for_status()
                        with temp.open('wb') as f:
                            async for chunk in r.aiter_bytes(1024 * 1024):
                                total += len(chunk)
                                if total > 2 * 1024**3:
                                    raise ProviderError('首版支持 2 GB 以内的单份原录音。')
                                f.write(chunk)
                                progress(total)
                        if not total:
                            raise ProviderError('下载的原录音为空。')
                        temp.replace(destination)
                        return
                raise ProviderError('原音频地址重定向次数过多。')
        except httpx.HTTPError:
            raise ProviderError('原音频下载失败，可重试此步骤。') from None
        finally:
            temp.unlink(missing_ok=True)


class Spark:
    def __init__(self):
        self.asr = os.environ.get('CLASSROOM_ASR_URL', 'http://127.0.0.1:18003').rstrip('/')
        self.llm = os.environ.get('CLASSROOM_LLM_URL', 'http://127.0.0.1:18001').rstrip('/')
        self.personal = os.getenv('CLASSROOM_SELF_SERVICE') == '1'
        self.managed = not self.personal and not os.environ.get('CLASSROOM_ASR_URL') and not os.environ.get('CLASSROOM_LLM_URL')
        self.proc = None
        self.lock = asyncio.Lock()

    async def ensure(self, service='asr'):
        async with self.lock:
            if not self.managed:
                return
            if self.proc is not None and self.proc.returncode is None:
                return
            self.proc = await asyncio.create_subprocess_exec(
                'ssh', '-N', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=12',
                '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=2',
                '-L', '127.0.0.1:18003:127.0.0.1:8003', '-L', '127.0.0.1:18001:127.0.0.1:8001',
                os.environ.get('CLASSROOM_SPARK_HOST', 'knotera-spark'),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            # A refused local connection returns immediately while SSH is still
            # negotiating. Use elapsed time, not an attempt count, as the budget.
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                await asyncio.sleep(.25)
                if self.proc.returncode is not None:
                    raise ProviderError('Spark 隧道未能建立，请检查 SSH 连接或本机端口占用。')
                try:
                    async with httpx.AsyncClient(timeout=3, trust_env=False) as c:
                        # Text tasks must not depend on the separate ASR service.
                        target = self.llm + '/v1/models' if service == 'llm' else self.asr + '/health'
                        r = await c.get(target)
                        if r.status_code == 200:
                            return
                except httpx.HTTPError:
                    pass
            await self.close()
            raise ProviderError('Spark 连接超时，请稍后重试。')

    async def close(self):
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 3)
            except asyncio.TimeoutError:
                self.proc.kill()
                await self.proc.wait()
        self.proc = None

    async def health(self):
        if self.personal:
            return {'asr': None, 'llm': [os.getenv('BOOK_USER_WEAK_MODEL', '')], 'personal': True}
        await self.ensure()
        try:
            async with httpx.AsyncClient(timeout=20, trust_env=False) as c:
                a = await c.get(self.asr + '/health')
                b = await c.get(self.llm + '/v1/models')
                a.raise_for_status(); b.raise_for_status()
                return {'asr': a.json().get('model'), 'llm': [x['id'] for x in b.json().get('data', [])]}
        except (httpx.HTTPError, ValueError):
            raise ProviderError('Spark 模型接口暂时不可用。') from None

    async def transcribe(self, path):
        await self.ensure()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), trust_env=False) as c:
                with path.open('rb') as f:
                    r = await c.post(self.asr + '/v1/audio/transcriptions',
                                     files={'file': ('segment.wav', f, 'audio/wav')},
                                     data={'model': 'Qwen3-ASR-1.7B', 'response_format': 'verbose_json'})
                r.raise_for_status()
                raw = r.json()
                text = raw.get('text')
                if not isinstance(text, str):
                    raise ProviderError('ASR 未返回有效的原始转写。')
                return raw, text
        except (httpx.HTTPError, ValueError):
            raise ProviderError('Spark 转写失败或超时，可重试未完成片段。') from None


    async def analyze(self, system, context):
        """Qwen 为主引擎；不可用（或 10 分钟内刚失败过）时自动切 GLM-5.3-Flash 备胎。"""
        if self.personal:
            from accounts.personal_model import PersonalModel
            return await PersonalModel().analyze(system, context)
        now = time.monotonic()
        if now >= getattr(self, 'llm_down_until', 0):
            try:
                return await self._analyze_qwen(system, context)
            except ProviderError:
                self.llm_down_until = now + 600
        return await self._analyze_glm(system, context)

    async def analyze_discovery(self, system, context):
        """Discovery planning and scoring stay on the configured DGX Spark Qwen."""
        return await self._analyze_qwen(system, context, json_output=True, max_tokens=6000)

    async def translate(self, system, context):
        return await self._analyze_qwen(system, context, json_output=True, max_tokens=10000)

    async def _analyze_qwen(self, system, context, *, json_output=False, max_tokens=24000):
        if self.personal:
            from accounts.personal_model import PersonalModel
            return await PersonalModel().analyze(system, context, max_tokens, json_output)
        note_model('qwen3.8-flash-next')
        await self.ensure(service='llm')
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), trust_env=False) as c:
                r = await c.post(self.llm + '/v1/chat/completions', json={
                    'model': 'qwen3.8-flash-next', 'messages': [{'role': 'system', 'content': system},
                        {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                    'temperature': .1, 'max_tokens': max_tokens, 'stream': False,
                    **({'response_format': {'type':'json_object'}} if json_output or JSON_REPLY.get() else {}),
                    'chat_template_kwargs': {'enable_thinking': False}})
                r.raise_for_status()
                result = r.json()
                choice = result['choices'][0]
                if choice.get('finish_reason') == 'length':
                    raise ProviderError('模型输出被截断，请重试分析步骤。')
                content = choice['message'].get('content') or ''
                if content.strip():
                    return content
                raise ProviderError('Qwen 返回为空。')
        except (httpx.HTTPError, ValueError, KeyError, IndexError):
            raise ProviderError('Spark 分析失败或返回格式异常。') from None

    async def analyze_stream(self, system, context):
        """analyze() as text pieces while the model writes.

        Yields None when Qwen fails after writing part of the reply and GLM
        starts over, so the caller discards what it has received.
        """
        if self.personal:
            from accounts.personal_model import PersonalModel
            async for piece in PersonalModel().stream(system, context):
                yield piece
            return
        now = time.monotonic()
        if now >= getattr(self, 'llm_down_until', 0):
            written = False
            try:
                async for piece in self._stream_qwen(system, context):
                    written = True
                    yield piece
                return
            except ProviderError:
                self.llm_down_until = now + 600
            if written:
                yield None
        async for piece in self._stream_glm(system, context):
            yield piece

    async def _stream_qwen(self, system, context, max_tokens=24000):
        note_model('qwen3.8-flash-next')
        await self.ensure(service='llm')
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=15), trust_env=False) as c:
                async with c.stream('POST', self.llm + '/v1/chat/completions', json={
                        'model': 'qwen3.8-flash-next', 'messages': [{'role': 'system', 'content': system},
                            {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                        'temperature': .1, 'max_tokens': max_tokens, 'stream': True,
                        **({'response_format': {'type': 'json_object'}} if JSON_REPLY.get() else {}),
                        'chat_template_kwargs': {'enable_thinking': False}}) as r:
                    r.raise_for_status()
                    written = False
                    async for line in r.aiter_lines():
                        if not line.startswith('data:'):
                            continue
                        data = line[5:].strip()
                        if data == '[DONE]':
                            break
                        for choice in json.loads(data).get('choices') or []:
                            piece = (choice.get('delta') or {}).get('content') or ''
                            if piece:
                                written = True
                                yield piece
                            if choice.get('finish_reason') == 'length':
                                raise ProviderError('模型输出被截断，请重试分析步骤。')
                    if not written:
                        raise ProviderError('Qwen 返回为空。')
        except (httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError):
            raise ProviderError('Spark 分析失败或返回格式异常。') from None

    async def _stream_glm(self, system, context):
        note_model('glm-5.3-flash')
        key = os.environ.get('BIGMODEL_API_KEY') or os.environ.get('GLM_API_KEY')
        if not key:
            raise ProviderError('Qwen 不可用，且未配置 BIGMODEL_API_KEY 备胎。')
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(360, connect=15), trust_env=False) as c:
                async with c.stream('POST', 'https://open.bigmodel.cn/api/anthropic/v1/messages', headers={
                        'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'}, json={
                        'model': 'glm-5.3-flash', 'system': system,
                        'messages': [{'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                        'temperature': .1, 'max_tokens': 24000, 'stream': True,
                        'thinking': {'type': 'enabled', 'budget_tokens': 3000}}) as r:
                    if r.status_code != 200:
                        raise ProviderError(f'GLM 备胎失败 HTTP {r.status_code}。')
                    written = False
                    async for line in r.aiter_lines():
                        if not line.startswith('data:'):
                            continue
                        event = json.loads(line[5:].strip())
                        kind = event.get('type')
                        if kind == 'content_block_delta' and event.get('delta', {}).get('type') == 'text_delta':
                            piece = event['delta'].get('text') or ''
                            if piece:
                                written = True
                                yield piece
                        elif kind == 'message_delta' and event.get('delta', {}).get('stop_reason') == 'max_tokens':
                            raise ProviderError('GLM 输出被截断，请重试。')
                        elif kind == 'error':
                            raise ProviderError('GLM 备胎返回错误。')
                    if not written:
                        raise ProviderError('GLM 返回为空。')
        except (httpx.HTTPError, ValueError, KeyError, AttributeError):
            raise ProviderError('GLM 备胎连接失败。') from None

    async def proofread(self, system, context):
        """Explicit Qwen proofreading must never silently use another model."""
        try:
            return await self._analyze_qwen(system, context, json_output=True, max_tokens=6000)
        except ProviderError as exc:
            raise ProviderError('Qwen 校对暂时未完成，已保留识别结果和校对进度，请稍后继续。') from exc

    async def _analyze_glm(self, system, context):
        """GLM-5.3-Flash（BigModel Anthropic 兼容端点）作为 Qwen 的全量备胎。"""
        note_model('glm-5.3-flash')
        key = os.environ.get('BIGMODEL_API_KEY') or os.environ.get('GLM_API_KEY')
        if not key:
            raise ProviderError('Qwen 不可用，且未配置 BIGMODEL_API_KEY 备胎。')
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(360, connect=15), trust_env=False) as c:
                r = await c.post('https://open.bigmodel.cn/api/anthropic/v1/messages', headers={
                    'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'}, json={
                    'model': 'glm-5.3-flash',
                    'system': system,
                    'messages': [{'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}],
                    'temperature': .1, 'max_tokens': 24000,
                    'thinking': {'type': 'enabled', 'budget_tokens': 3000}})
                if r.status_code != 200:
                    raise ProviderError(f'GLM 备胎失败 HTTP {r.status_code}。')
                data = r.json()
                if data.get('stop_reason') == 'max_tokens':
                    raise ProviderError('GLM 输出被截断，请重试。')
                text = ''.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text').strip()
                if text:
                    return text
                raise ProviderError('GLM 返回为空。')
        except httpx.HTTPError:
            raise ProviderError('GLM 备胎连接失败。') from None
