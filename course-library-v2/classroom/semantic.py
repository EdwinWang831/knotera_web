"""Passages found by meaning, beside the passages found by shared words.

A question often names a thing in other words than the book does ("为什么这里能交换求导和积分" against a theorem
titled 含参变量积分的可微性). Each edition's passages are turned into vectors once, by an OpenAI-compatible
/embeddings endpoint — the Qwen Max key already configured by default (DashScope text-embedding-v4), or a local model
through BOOK_EMBEDDING_URL — and kept on disk next to the other book QA caches. Until a book's vectors exist, and
whenever the endpoint fails, retrieval is the keyword ranking alone, exactly as before.

The vectors only reorder candidates of the same edition: the question's ranking by meaning is fused with its ranking
by words (reciprocal rank fusion), so a passage near the top of either list is offered to the model.
"""
import hashlib
import json
import math
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np

from .routing import max_key

DASHSCOPE = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
BATCH = 10            # DashScope's limit for text-embedding-v4
CHARS = 2000          # of a passage, well inside the model's input limit
RETRY_AFTER = 600     # seconds before a failed book is tried again
FUSION_K = 60
BUILDS = threading.Semaphore(1)   # one book at a time; its batches go four at a time


def settings():
    """Where to send text for vectors, or None when semantic retrieval is off."""
    if os.getenv('BOOK_EMBEDDING', '1') == '0':
        return None
    url = os.getenv('BOOK_EMBEDDING_URL')
    key = os.getenv('BOOK_EMBEDDING_KEY') or ('' if url else max_key())
    # An account's own strong-model key goes only to the service it was made for. Vectors come from DashScope, so
    # only an account whose strong model is DashScope's gets them; the others search by words alone.
    if not url and os.getenv('CLASSROOM_SELF_SERVICE') == '1' and os.getenv('BOOK_USER_STRONG_BASE', '').rstrip('/') != DASHSCOPE:
        return None
    if not url and not key:
        return None
    url = (url or os.getenv('QWEN_MAX_BASE_URL') or DASHSCOPE).rstrip('/')
    try:
        limit = int(os.getenv('BOOK_EMBEDDING_MAX_BLOCKS', '20000'))
    except ValueError:
        limit = 20000
    return {'url': url + '/embeddings', 'key': key, 'model': os.getenv('BOOK_EMBEDDING_MODEL', 'text-embedding-v4'),
            'max_blocks': limit}


def fuse(*rankings):
    """Reciprocal rank fusion of block-index lists, best first; ties keep the first list's order."""
    score, first = {}, {}
    for ranking in rankings:
        for rank, i in enumerate(ranking):
            score[i] = score.get(i, 0) + 1 / (FUSION_K + rank + 1)
            first.setdefault(i, len(first))
    return sorted(score, key=lambda i: (-score[i], first[i]))


class Vectors:
    def __init__(self, root):
        self.dir = root / 'book-qa-vectors'
        self.lock = threading.Lock()
        self.building, self.failed = set(), {}
        self.done = {}                      # digest -> threading.Event, set when a build ends either way
        self.queries = OrderedDict()        # (settings, text) -> vector, the last few questions
        self.query_down_until = 0           # after a question could not be embedded, keywords alone for a minute

    @staticmethod
    def _embed(config, texts, timeout):
        """Unit vectors for texts, in order. Raises on anything but a complete, well-formed reply."""
        headers = {'Authorization': 'Bearer ' + config['key']} if config['key'] else {}
        with httpx.Client(timeout=httpx.Timeout(timeout, connect=min(timeout, 10)), trust_env=False) as c:
            r = c.post(config['url'], headers=headers,
                       json={'model': config['model'], 'input': [t[:CHARS] or ' ' for t in texts], 'encoding_format': 'float'})
            r.raise_for_status()
            data = sorted(r.json()['data'], key=lambda d: d['index'])
        if len(data) != len(texts):
            raise ValueError('embedding count')
        matrix = np.asarray([d['embedding'] for d in data], dtype=np.float32)
        if matrix.ndim != 2 or not matrix.shape[1] or not np.isfinite(matrix).all():
            raise ValueError('embedding shape')
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix / np.where(norms > 0, norms, 1)

    @staticmethod
    def digest(config, index):
        texts = [b['text'][:CHARS] for b in index['blocks']]
        return hashlib.sha256(json.dumps([config['url'], config['model'], texts], ensure_ascii=False).encode()).hexdigest()

    def state(self, index):
        """'ready', 'building', 'failed', 'too_large' or 'off' for this edition's vectors right now."""
        config = settings()
        if not config:
            return 'off'
        if index.get('vectors') is not None and index.get('vectors_for') == (config['url'], config['model']):
            return 'ready'
        if len(index['blocks']) > config['max_blocks']:
            return 'too_large'
        digest = index.get('vector_digest')
        if not digest or index.get('vectors_for') != (config['url'], config['model']):
            digest = index['vector_digest'] = self.digest(config, index)
            index['vectors_for'], index['vectors'] = (config['url'], config['model']), None
        target = self.dir / (digest + '.npy')
        if target.is_file():
            try:
                matrix = np.load(target)
                if matrix.shape[0] == len(index['blocks']):
                    index['vectors'] = matrix
                    return 'ready'
            except (OSError, ValueError):
                pass
            target.unlink(missing_ok=True)
        with self.lock:
            if digest in self.building:
                return 'building'
            if time.monotonic() - self.failed.get(digest, -RETRY_AFTER) < RETRY_AFTER:
                return 'failed'
            self.building.add(digest)
            self.done[digest] = threading.Event()
        texts = [b['text'] for b in index['blocks']]
        threading.Thread(target=self._build, args=(config, digest, texts), daemon=True, name='book-vectors').start()
        return 'building'

    def _build(self, config, digest, texts):
        try:
            with BUILDS:
                batches = [texts[i:i + BATCH] for i in range(0, len(texts), BATCH)]
                def run(batch):
                    for attempt in range(3):
                        try:
                            return self._embed(config, batch, 60)
                        except (httpx.HTTPError, ValueError, KeyError, TypeError):
                            if attempt == 2:
                                raise
                            time.sleep(2 ** attempt)
                with ThreadPoolExecutor(4) as pool:
                    parts = list(pool.map(run, batches))
                matrix = np.concatenate(parts) if parts else np.zeros((0, 1), dtype=np.float32)
                self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                temp = self.dir / f'{digest}.{time.time_ns()}.tmp.npy'
                np.save(temp, matrix)
                temp.chmod(0o600)
                os.replace(temp, self.dir / (digest + '.npy'))
        except Exception:
            with self.lock:
                self.failed[digest] = time.monotonic()
        finally:
            with self.lock:
                self.building.discard(digest)
                self.done[digest].set()

    def wait(self, index, timeout=60):
        """Block until this edition's build, if one is running, has ended (for tools and tests)."""
        event = self.done.get(index.get('vector_digest'))
        return event.wait(timeout) if event else True

    def query(self, texts, timeout=4):
        """Vectors for the question's texts, or None if the endpoint does not answer in time."""
        config = settings()
        texts = [t.strip()[:CHARS] for t in texts if t and t.strip()]
        if not config or not texts:
            return None
        keys = [(config['url'], config['model'], t) for t in texts]
        with self.lock:
            found = {k: self.queries[k] for k in keys if k in self.queries}
        missing = [t for k, t in zip(keys, texts) if k not in found]
        if missing:
            if time.monotonic() < self.query_down_until:
                return None
            try:
                found.update(zip([(config['url'], config['model'], t) for t in missing], self._embed(config, missing, timeout)))
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                self.query_down_until = time.monotonic() + 60
                return None
        with self.lock:
            for k in keys:
                self.queries[k] = found[k]
                self.queries.move_to_end(k)
            while len(self.queries) > 64:
                self.queries.popitem(last=False)
        return np.stack([found[k] for k in keys])

    @staticmethod
    def rankings(index, vectors, allowed, limit=40):
        """For each query vector, the allowed blocks closest in meaning, best first."""
        matrix = index.get('vectors')
        if matrix is None or vectors is None or vectors.shape[1] != matrix.shape[1]:
            return []
        allowed = np.asarray(sorted(allowed), dtype=np.int64)
        if not len(allowed):
            return []
        scores = matrix[allowed] @ vectors.T
        out = []
        for column in scores.T:
            top = np.argsort(-column, kind='stable')[:limit]
            out.append([int(allowed[j]) for j in top if math.isfinite(column[j])])
        return out

    def search(self, index, texts, allowed, limit=40):
        """rankings() for these texts when this edition's vectors are ready; otherwise none, and the build starts."""
        status = self.state(index)
        if status != 'ready':
            return [], status
        vectors = self.query(texts)
        if vectors is None:
            return [], 'query_failed'
        return self.rankings(index, vectors, allowed, limit), 'ready'
