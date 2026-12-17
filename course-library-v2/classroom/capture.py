"""Capturing articles into the library.

A link to a PDF is fetched as it is (an arXiv abstract page means its PDF). A web page becomes a clean PDF: the
article's own text, headings, figures, tables and quotations, without the site around it, laid out on narrow pages
with a heading for the title, where it came from, and an outline. Either way the result is an ordinary document in
待整理 or a subject, so reading, marking, 问书 and search work on it as on any other.

Only public addresses are fetched: every host, including each redirect and image, must resolve to global IP
addresses, on the standard ports.
"""
import asyncio
from contextlib import AsyncExitStack
import html
import io
import ipaddress
import json
import os
import re
import socket
import time
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote

import fitz
import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

from .store import dump

PAGE_LIMIT = 15 * 1024 ** 2
PDF_LIMIT = 200 * 1024 ** 2
IMAGE_LIMIT = 15 * 1024 ** 2
IMAGES = 40
TIMEOUT = httpx.Timeout(25, connect=10)
HEADERS = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) '
                         'Version/17.0 Safari/605.1.15 knotera',
           'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'}
# The local check server serves its pretend sites from 127.0.0.1; nothing else may reach private addresses.
ALLOW_PRIVATE = os.environ.get('CAPTURE_ALLOW_PRIVATE') == '1'
PAGE_W, PAGE_H, MARGIN = 420, 595, 32
CSS = '''
body { font-family: serif; font-size: 10.5pt; line-height: 1.6; color: #1d1d1b; }
h1 { font-size: 18pt; line-height: 1.25; margin: 0 0 5pt 0; }
.meta { font-size: 8.5pt; color: #6b6b66; margin: 0 0 2pt 0; }
.src { font-size: 7.5pt; color: #8a8a84; margin: 0 0 16pt 0; }
h2 { font-size: 13pt; line-height: 1.3; margin: 16pt 0 6pt 0; }
h3 { font-size: 11.5pt; line-height: 1.3; margin: 12pt 0 4pt 0; }
h4, h5, h6 { font-size: 10.5pt; margin: 10pt 0 3pt 0; }
p { margin: 0 0 7pt 0; text-align: left; }
a { color: #1d1d1b; text-decoration: none; }
img { width: 100%; margin: 4pt 0 8pt 0; }
blockquote { margin: 6pt 0 8pt 12pt; color: #44443f; font-style: italic; }
ul, ol { margin: 0 0 7pt 0; }
li { margin: 0 0 2pt 0; }
table { border-collapse: collapse; margin: 4pt 0 8pt 0; font-size: 8.5pt; }
td, th { border: 0.5pt solid #b9b9b3; padding: 2pt 4pt; }
pre, code { font-family: monospace; font-size: 8.5pt; }
pre { margin: 0 0 7pt 0; }
'''


class CaptureInput(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    to: Literal['inbox', 'subject'] = 'inbox'
    subject_id: str = Field(default='', max_length=64)


def refuse(message, status=422):
    raise HTTPException(status, message)


def about_page(url):
    """For an arXiv PDF, its abstract page, which names the paper and its authors."""
    m = re.fullmatch(r'https?://(?:www\.)?arxiv\.org/pdf/([\w./-]+?)(?:\.pdf)?', url)
    return m and f'https://arxiv.org/abs/{m.group(1)}'


def normalize(url):
    """A web address as it is stored and compared: http(s), no fragment; an arXiv abstract means its PDF."""
    url = url.strip()
    if not re.match(r'(?i)https?://', url):
        url = 'https://' + url if re.match(r'(?i)[\w.-]+\.[a-z]{2,}(/|$)', url) else url
    parts = urlsplit(url)
    if parts.scheme.lower() not in ('http', 'https') or not parts.hostname:
        refuse('请给一个 http 或 https 开头的网址。')
    path = parts.path or '/'
    arxiv = re.fullmatch(r'/abs/([\w./-]+?)(v\d+)?/?', path) if parts.hostname.lower() in ('arxiv.org', 'www.arxiv.org') else None
    if arxiv:
        path = f'/pdf/{arxiv.group(1)}{arxiv.group(2) or ""}'
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ''))


async def resolve(host):
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return {info[4][0] for info in infos}


async def check_public(url):
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        refuse('只能收藏 http 或 https 网址。')
    if ALLOW_PRIVATE:
        return
    if parts.port not in (None, 80, 443):
        refuse('只能收藏公开网站上的内容（标准端口）。')
    try:
        addresses = await resolve(parts.hostname)
    except OSError:
        refuse(f'找不到网站 {parts.hostname}。')
    if not addresses or not all(ipaddress.ip_address(a.split('%')[0]).is_global for a in addresses):
        refuse('只能收藏公开网站上的内容。')


def make_client():
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, headers=HEADERS)


class FetchError(HTTPException):
    def __init__(self, message, temporary=False):
        super().__init__(422, message)
        self.temporary = temporary


def browser_client(profile):
    from curl_cffi.requests import AsyncSession
    return AsyncSession(impersonate=profile, timeout=25, allow_redirects=False)


async def response_bytes(response, limit):
    # Redirect/error bodies are irrelevant and may be arbitrarily large.
    if response.status_code >= 300:
        return b''
    body = bytearray()
    iterator = getattr(response, 'aiter_bytes', None) or response.aiter_content
    async for chunk in iterator():
        body += chunk
        if len(body) > limit:
            refuse(f'内容超过 {limit // 1024 ** 2} MB，没有收藏。', 413)
    return bytes(body)


def fetch_failure(status, headers):
    if headers.get('cf-mitigated') == 'challenge':
        return FetchError('网站要求浏览器验证，暂时无法自动抓取。可打开原文阅读，或存成 PDF 后上传。', True)
    if status == 401:
        return FetchError('网站要求登录才能读取，请打开原文登录后阅读，或上传你保存的 PDF。')
    if status == 403:
        return FetchError('网站拒绝了自动抓取（403）。可打开原文阅读，或存成 PDF 后上传。', True)
    if status == 429:
        return FetchError('网站暂时限制了请求频率（429），请稍后重试。', True)
    if status in (404, 410):
        return FetchError(f'原文不存在或已被移除（{status}）。')
    return FetchError(f'网站返回了 {status}，没能取到内容。', status >= 500)


async def fetch(client, url, limit, accept='*/*'):
    """Bounded public GET, browser-compatible fallback, checked redirects and transient retries.

    Browser transports are tried only after access rejection. They do not log in or solve challenges.
    Cookies are scoped to this fetch; every redirect is checked before either transport connects.
    """
    async with AsyncExitStack() as stack:
        browsers, transport, profile = {}, client, None
        for _ in range(6):
            await check_public(url)
            attempts, tried = 0, set()
            if profile:
                tried.add(profile)
            while True:
                try:
                    async with transport.stream('GET', url, headers={'Accept': accept}) as response:
                        status, headers = response.status_code, httpx.Headers(dict(response.headers))
                        data = await response_bytes(response, limit)
                except HTTPException:
                    raise
                except Exception as exc:
                    # Both httpx and curl_cffi transport errors are retriable; programming errors are not.
                    if not isinstance(exc, httpx.HTTPError) and not type(exc).__module__.startswith('curl_cffi'):
                        raise
                    if attempts < 2:
                        attempts += 1
                        await asyncio.sleep(attempts)
                        continue
                    raise FetchError('连接网站超时或中断，已重试，请稍后再试。', True) from exc
                challenge = headers.get('cf-mitigated') == 'challenge'
                if status == 403 or challenge:
                    next_profile = next((p for p in ('chrome', 'safari') if p not in tried), None)
                    if next_profile:
                        tried.add(next_profile)
                        if next_profile not in browsers:
                            browsers[next_profile] = await stack.enter_async_context(browser_client(next_profile))
                        profile, transport = next_profile, browsers[next_profile]
                        continue
                if (status == 429 or status >= 500) and attempts < 2:
                    # Respect long Retry-After values by deferring to the next run, never retrying early.
                    retry = headers.get('retry-after', '')
                    try:
                        delay = float(retry) if retry else attempts + 1
                    except ValueError:
                        delay = 60  # an HTTP-date: leave it for a later run
                    if 0 <= delay <= 5:
                        attempts += 1
                        await asyncio.sleep(delay)
                        continue
                break
            if status in (301, 302, 303, 307, 308) and headers.get('location'):
                url = urljoin(url, headers['location'])
                continue
            if status >= 400 or challenge:
                raise fetch_failure(status, headers)
            return str(url), headers.get('content-type', '').split(';')[0].strip().lower(), data, headers
    refuse('网址跳转次数过多。')


# ---------- what a page says about itself ----------
def decode(data, headers):
    charset = re.search(r'charset=["\']?([\w-]+)', headers.get('content-type', ''), re.I) \
        or re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', data[:4096], re.I)
    name = charset.group(1) if charset else 'utf-8'
    name = name.decode('ascii', 'ignore') if isinstance(name, bytes) else name
    try:
        return data.decode({'gb2312': 'gb18030', 'gbk': 'gb18030'}.get(name.lower(), name), errors='replace')
    except LookupError:
        return data.decode('utf-8', errors='replace')


def session_content(text, url):
    """SNIA session pages append other talks: keep only this talk's abstract and speaker."""
    parts = urlsplit(url)
    if re.sub(r'^www\.', '', parts.hostname or '') != 'snia.org' or not re.fullmatch(r'/sniadeveloper/session/\d+/?', parts.path):
        return None
    from lxml import html as dom
    root = dom.fromstring(text)
    abstracts = root.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," session-body-content ")]')
    if not abstracts:
        refuse('未能读取这场报告的摘要，网站结构可能已变化。')
    speakers = root.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," speaker-info ")]')
    author = re.sub(r'\s+', ' ', ' '.join(speakers[0].itertext())).strip()[:200] if speakers else ''
    return {'body': dom.tostring(abstracts[0], encoding='unicode'), 'author': author,
            'summary': re.sub(r'\s+', ' ', ' '.join(abstracts[0].itertext())).strip()[:1800]}


def page_meta(text, url):
    """Title, author, date and site, from the page's own declarations; nothing guessed from its prose."""
    def tag(*names):
        for name in names:
            m = re.search(r'<meta\s[^>]*(?:property|name)=["\']' + re.escape(name) + r'["\'][^>]*>', text, re.I)
            if m:
                c = re.search(r'content=["\']([^"\']*)["\']', m.group(0), re.I)
                if c and c.group(1).strip():
                    return html.unescape(c.group(1)).strip()
        return ''
    ld = {}
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', text, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else data.get('@graph', [data]) if isinstance(data, dict) else []:
            if isinstance(item, dict) and str(item.get('@type', '')).lower().endswith(('article', 'posting', 'report', 'webpage')):
                ld = ld or item
    authors = ld.get('author') or []
    authors = [a.get('name', '') if isinstance(a, dict) else str(a) for a in (authors if isinstance(authors, list) else [authors])]
    title = tag('og:title', 'twitter:title', 'citation_title') or (ld.get('headline') or '') \
        or html.unescape(re.sub(r'\s+', ' ', (re.search(r'<title[^>]*>(.*?)</title>', text, re.S | re.I) or [None, ''])[1])).strip()
    cited = [html.unescape(a).strip() for a in re.findall(r'<meta\s[^>]*name=["\']citation_author["\'][^>]*content=["\']([^"\']+)', text, re.I)]
    author = '、'.join(cited[:8]) + (' 等' if len(cited) > 8 else '') if cited else tag('author', 'article:author') or '、'.join(a for a in authors if a)
    date = tag('article:published_time', 'citation_publication_date', 'citation_date', 'date', 'dc.date') or str(ld.get('datePublished') or '')
    date = (re.match(r'\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2}|\d{4}', date) or [''])[0].replace('/', '-')
    host = urlsplit(url).hostname or ''
    site = tag('og:site_name') or re.sub(r'^www\.', '', host)
    if author.startswith('http'):
        author = ''
    meta = {'title': title[:200], 'author': author[:200], 'date': date, 'site': site[:100],
            'description': (tag('og:description', 'description') or '')[:400]}
    session = session_content(text, url)
    if session is not None:
        meta.update(title=meta['title'].split(' | SNIA')[0], author=session['author'],
                    description=session['summary'], content_kind='会议报告摘要')
    return meta


def article_body(text, url):
    """The article itself as simple HTML (headings, paragraphs, lists, quotations, tables and images), and the links
    in its text, which 发现 follows."""
    try:
        import trafilatura
    except ImportError:
        refuse('服务器还没有安装 trafilatura（见 requirements.txt），暂时只能收藏 PDF 链接。', 503)
    session = session_content(text, url)
    if session is not None:
        text = '<html><body><article><h2>会议报告摘要</h2>' + session['body'] + '<p>' + html.escape(session['author']) + '</p></article></body></html>'
    body = trafilatura.extract(text, url=url, output_format='html', include_images=True, include_tables=True,
                               include_formatting=True, include_links=True, favor_recall=True) or ''
    body = re.sub(r'(?s)^.*?<body[^>]*>|</body>.*$', '', body)
    links = {}
    for m in re.finditer(r'<a\b[^>]*\shref=["\']([^"\']+)["\'][^>]*>(.*?)</a>', body, re.S):
        link = urljoin(url, html.unescape(m.group(1))).split('#')[0]
        if link.startswith('http') and link not in links and len(links) < 80:
            links[link] = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', m.group(2)))).strip()[:200]
    body = re.sub(r'</?a\b[^>]*>', '', body)
    words = re.sub(r'<[^>]+>|\s+', '', body)
    if len(words) < 200:
        refuse('没能从这个网页里取出正文：它可能需要登录，或者内容由脚本生成。可以把网页存成 PDF 再放进来。')
    return body, [{'url': u, 'text': t} for u, t in links.items()]


async def figures(client, body, base):
    """Each image of the article fetched (public addresses only) and made into a file the layout can place."""
    sources = []
    for m in re.finditer(r'<img\b[^>]*>', body):
        src = re.search(r'\ssrc=["\']([^"\']+)["\']', m.group(0))
        if src and len(sources) < IMAGES:
            sources.append(urljoin(base, html.unescape(src.group(1))))
    files, gate = {}, asyncio.Semaphore(6)

    async def one(i, src):
        async with gate:
            try:
                _, kind, data, _ = await fetch(client, src, IMAGE_LIMIT, 'image/png,image/jpeg;q=0.9,image/svg+xml;q=0.8,*/*;q=0.5')
                files[src] = await asyncio.to_thread(picture, data, kind, i)
            except Exception:
                pass   # a figure that cannot be fetched or read (AVIF, say) is left out; its caption stays
    await asyncio.gather(*(one(i, s) for i, s in enumerate(dict.fromkeys(sources))))
    return files


def picture(data, kind, i):
    """An image as (name, bytes): JPEG kept as it is, anything else (PNG, GIF, WebP, SVG) redrawn as PNG."""
    if 'svg' in kind or data.lstrip()[:5] in (b'<?xml', b'<svg '):
        with fitz.open(stream=data, filetype='svg') as svg:
            pix = svg[0].get_pixmap(dpi=160)
    else:
        try:
            pix = fitz.Pixmap(data)
        except Exception:
            pix, kind = fitz.Pixmap(redrawn(data)), 'image/png'   # WebP or AVIF, which MuPDF does not read
    if pix.width < 24 or pix.height < 24:
        raise ValueError('an icon, not a figure')
    if kind == 'image/jpeg' and pix.width <= 2400:
        return f'f{i}.jpg', data
    while pix.width > 2000:
        pix.shrink(1)
    if pix.colorspace and pix.colorspace.n not in (1, 3):   # CMYK and the like; transparency is kept
        pix = fitz.Pixmap(fitz.csRGB, pix)
    return f'f{i}.png', pix.tobytes('png')


def redrawn(data):
    """An image MuPDF cannot read, as PNG, through Pillow."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        image.thumbnail((2000, 2000 * 8))
        out = io.BytesIO()
        image.convert('RGBA' if image.mode in ('RGBA', 'LA', 'P') else 'RGB').save(out, 'PNG')
        return out.getvalue()


def layout(meta, url, body, files):
    """The article on narrow pages, with its outline; returns PDF bytes."""
    archive = fitz.Archive()

    def image(m):
        src = re.search(r'\ssrc=["\']([^"\']+)["\']', m.group(0))
        found = src and files.get(urljoin(url, html.unescape(src.group(1))))
        if not found:
            return ''
        archive.add(found[1], found[0])
        return f'<img src="{found[0]}"/>'
    body = re.sub(r'<img\b[^>]*>', image, body)
    # the article's own first heading, when it only repeats the title the page opens with
    same = lambda a, b: re.sub(r'\W+', '', a).lower() == re.sub(r'\W+', '', b).lower()
    first = re.match(r'\s*<h[1-3][^>]*>(.*?)</h[1-3]>', body, re.S)
    if first and same(html.unescape(re.sub(r'<[^>]+>', '', first.group(1))), meta['title']):
        body = body[first.end():]
    line = ' · '.join(x for x in (meta['site'], meta['author'], meta['date']) if x)
    page = (f'<h1>{html.escape(meta["title"])}</h1>' + (f'<p class="meta">{html.escape(line)}</p>' if line else '')
            + f'<p class="src">{html.escape(unquote(url))}</p>' + body)
    story = fitz.Story(html=page, user_css=CSS, archive=archive)
    out, heads, number = io.BytesIO(), [], 0

    def heading(pos):
        if pos.heading in (2, 3) and pos.open_close & 1 and pos.text.strip():
            heads.append([pos.heading - 1, re.sub(r'\s+', ' ', pos.text).strip()[:120], number])
    writer = fitz.DocumentWriter(out)
    more = True
    while more:
        number += 1
        device = writer.begin_page(fitz.Rect(0, 0, PAGE_W, PAGE_H))
        more, _ = story.place(fitz.Rect(MARGIN, MARGIN, PAGE_W - MARGIN, PAGE_H - MARGIN))
        story.element_positions(heading)
        story.draw(device)
        writer.end_page()
        if number > 600:
            refuse('文章太长，超过 600 页，没有收藏。')
    writer.close()
    with fitz.open(stream=out.getvalue(), filetype='pdf') as pdf:
        pdf.set_metadata({'title': meta['title'], 'author': meta['author'], 'subject': url, 'creator': 'knotera'})
        if heads and heads[0][0] == 1:
            pdf.set_toc(heads)
        elif heads:
            pdf.set_toc([[1, t, p] for _, t, p in heads])
        return pdf.tobytes(garbage=3, deflate=True)


def file_name(meta, url, headers, pdf):
    if not pdf or meta['title']:
        name = meta['title'] or urlsplit(url).hostname or '网页'
    else:
        disposition = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', headers.get('content-disposition', ''), re.I)
        name = unquote(disposition.group(1)) if disposition else unquote(urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]) or 'document'
        name = re.sub(r'\.pdf$', '', name, flags=re.I)
    name = re.sub(r'[\\/:*?"<>|\s]+', ' ', name).strip()[:150] or '文章'
    return name + '.pdf'


def install(app, store, register_bytes, inbox_add, file_into_subject):
    def source_of(document_id):
        row = store.one('SELECT url, data, captured FROM library_sources WHERE document_id=?', (document_id,))
        return row and json.loads(row['data']) | {'url': row['url'], 'captured': row['captured']}

    def deliver(body, document, source):
        if body.to == 'inbox':
            result = inbox_add(document)
        else:
            result = file_into_subject(body.subject_id, document, '', '')
        return result | {'source': source}

    def registered(url):
        row = store.one('SELECT s.document_id FROM library_sources s JOIN documents d ON d.id=s.document_id WHERE s.url=?', (url,))
        return row and described(row['document_id'])

    def described(document_id):
        doc = store.document(document_id)
        pages = doc['pages']
        return {'id': doc['id'], 'name': doc['name'], 'page_count': len(pages), 'usable_pages': sum(p['usable'] for p in pages),
                'inspection': {'total_pages': len(pages), 'text_layer_pages': [p['page'] for p in pages if p['text'].strip()],
                               'usable_text_pages': [p['page'] for p in pages if p['usable']],
                               'needs_ocr_pages': [p['page'] for p in pages if not p['usable']]}}

    async def capture_impl(body: CaptureInput):
        """Fetch a web article or a PDF by its address into 待整理 or straight into a subject."""
        if body.to == 'subject' and not store.one('SELECT id FROM library_subjects WHERE id=?', (body.subject_id,)):
            refuse('未找到科目，请先创建科目。', 404)
        url = normalize(body.url)
        # The same address captured again is the same document: no second fetch.
        known = registered(url)
        if known:
            return deliver(body, known, source_of(known['id'])) | {'captured_before': True}
        async with make_client() as client:
            final, kind, data, headers = await fetch(client, url, PDF_LIMIT,
                                                     'text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.5')
            pdf = kind == 'application/pdf' or data[:5] == b'%PDF-'
            if pdf:
                meta = {'title': '', 'author': '', 'date': '', 'site': re.sub(r'^www\.', '', urlsplit(final).hostname or ''), 'description': ''}
                try:
                    with fitz.open(stream=data, filetype='pdf') as doc:
                        info = doc.metadata or {}
                    meta |= {'title': (info.get('title') or '').strip()[:200], 'author': (info.get('author') or '').strip()[:200]}
                except (fitz.FileDataError, RuntimeError, ValueError):
                    pass
                if about_page(final):
                    try:
                        _, _, page, page_headers = await fetch(client, about_page(final), PAGE_LIMIT, 'text/html')
                        meta |= {k: v for k, v in page_meta(decode(page, page_headers), about_page(final)).items() if v and k != 'site'}
                    except HTTPException:
                        pass
                content = data
            else:
                if 'html' not in kind and not data.lstrip()[:1] == b'<':
                    refuse('这个网址既不是网页也不是 PDF。')
                if len(data) > PAGE_LIMIT:
                    refuse('网页太大，没有收藏。', 413)
                text = decode(data, headers)
                meta = page_meta(text, final)
                article, links = await asyncio.to_thread(article_body, text, final)
                doi = re.search(r'<meta\s[^>]*name=["\'](?:citation_doi|dc\.identifier)["\'][^>]*content=["\'](?:doi:)?(10\.\d{4,9}/[^"\'\s]+)', text, re.I)
                files = await figures(client, article, final)
                content = await asyncio.to_thread(layout, meta, final, article, files)
        document = await asyncio.to_thread(register_bytes, content, file_name(meta, final, headers, pdf))
        if not pdf:
            # The text of a captured page is the page's own, exactly: a short last page or a page of figures is not
            # something to recognise.
            doc = store.document(document['id'])
            for page in doc['pages']:
                page['usable'] = bool(page['text'].strip())
            store.execute('UPDATE documents SET pages=? WHERE id=?', (dump(doc['pages']), doc['id']))
            document = described(doc['id'])
        source = {'kind': 'pdf' if pdf else 'web', 'final_url': final} | {k: v for k, v in meta.items() if v}
        if not pdf:
            source |= {'links': links} | ({'doi': doi.group(1)} if doi else {})
        now = time.time()
        store.execute('INSERT INTO library_sources(document_id,url,data,captured) VALUES(?,?,?,?) '
                      'ON CONFLICT(document_id) DO NOTHING', (document['id'], url, dump(source), now))
        return deliver(body, document, source_of(document['id']))

    @app.post('/api/library/capture')
    async def capture(body: CaptureInput):
        url = normalize(body.url)
        error = '收藏未完成，请稍后重试。'
        try:
            result = await capture_impl(body)
            error = ''
            return result
        except HTTPException as exc:
            error = str(exc.detail)
            raise
        finally:
            # Keep a failed pick actionable after refresh; never mark it saved on failure.
            row = store.one('SELECT id,data FROM discover_items WHERE url=?', (url,))
            if row:
                data = json.loads(row['data'])
                if error:
                    data['capture_error'] = error
                else:
                    data.pop('capture_error', None)
                store.execute('UPDATE discover_items SET data=? WHERE id=?', (dump(data), row['id']))

    return source_of
