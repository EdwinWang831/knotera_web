"""Max's review of an answer, after the answer.

The answer is recorded and shown as soon as it is written: the reader reads it, follows its quotations and asks on,
while the review runs. Its verdict then joins the answer (ask_reviews, and the answer's own verification in
ask_log.reader_context, so the shelf and a reload see it). A review that asks for changes rewrites nothing by itself:
the reader can ask for the revision (「按复核意见修改」), which comes as a follow-up below, so the answer being read is
never cleared and the two can be compared.

Status: pending, accept, revise, uncertain, unavailable; revised once a revision has been asked for and written.
"""
import asyncio
import json
import time

WARNINGS = {'revise': '复核认为这段回答有需要修改的地方，可以按复核意见修改。', 'uncertain': '复核仍有疑点，请核对证明条件。',
            'unavailable': '本次未完成数学复核。'}


class Reviews:
    def __init__(self, store, router):
        self.store, self.router, self.tasks = store, router, {}

    def start(self, ask_id, context, answer, image, issues):
        """Review a recorded answer in the background; `issues` (a quotation that did not match) are kept with it."""
        now = time.time()
        self.store.execute('INSERT OR REPLACE INTO ask_reviews(ask_id,status,issues,created,updated) VALUES(?,?,?,?,?)',
                           (ask_id, 'pending', json.dumps(issues, ensure_ascii=False), now, now))
        task = asyncio.get_running_loop().create_task(self.router.review(context, answer, image))
        self.tasks[ask_id] = task
        def done(t):
            self.tasks.pop(ask_id, None)
            result = t.result() if not t.cancelled() and t.exception() is None else {'status': 'unavailable', 'issues': []}
            self.finish(ask_id, result.get('status', 'unavailable'), result.get('issues', []), result.get('trace'))
        task.add_done_callback(done)
        return {'status': 'pending', 'issues': issues, 'revised': False}

    def finish(self, ask_id, status, issues, trace=None):
        row = self.store.one('SELECT * FROM ask_reviews WHERE ask_id=?', (ask_id,))
        if not row:
            return
        issues = list(issues) + json.loads(row['issues'] or '[]')
        self.store.execute('UPDATE ask_reviews SET status=?,issues=?,trace=?,updated=? WHERE ask_id=?',
                           (status, json.dumps(issues, ensure_ascii=False), json.dumps(trace or {}, ensure_ascii=False), time.time(), ask_id))
        self._follow(ask_id, status, issues)

    def _follow(self, ask_id, status, issues=None):
        """The answer's own record follows the review: its verification, a warning, and what a follow-up is told."""
        ask = self.store.one('SELECT reader_context FROM ask_log WHERE id=?', (ask_id,))
        if not ask:
            return
        context = json.loads(ask['reader_context'] or '{}')
        grounding = context.setdefault('grounding', {})
        verification = grounding.setdefault('verification', {'revised': False})
        verification['status'] = status
        if issues is not None:
            verification['issues'] = issues
        warning = WARNINGS.get(status)
        if warning and warning not in grounding.setdefault('warnings', []):
            grounding['warnings'].append(warning)
        state = context.get('discussion_state')
        if isinstance(state, dict):
            state['revision_status'] = status
            if issues is not None:
                state['unresolved_review_issues'] = issues
        self.store.execute('UPDATE ask_log SET reader_context=? WHERE id=?', (json.dumps(context, ensure_ascii=False), ask_id))

    def get(self, ask_id):
        row = self.store.one('SELECT * FROM ask_reviews WHERE ask_id=?', (ask_id,))
        if not row:
            return None
        # pending with nothing reviewing it: the server restarted meanwhile
        if row['status'] == 'pending' and ask_id not in self.tasks:
            self.finish(ask_id, 'unavailable', [])
            row = self.store.one('SELECT * FROM ask_reviews WHERE ask_id=?', (ask_id,))
        return {'status': row['status'], 'issues': json.loads(row['issues'] or '[]'), 'revised_by': row['revised_by']}

    def revisable(self, ask_id):
        """The issues a revision would address, when the review raised any and no revision was written yet."""
        review = self.get(ask_id)
        if not review or review['status'] not in ('revise', 'uncertain') or not review['issues']:
            return None
        return review['issues']

    def revised(self, ask_id, by):
        self.store.execute("UPDATE ask_reviews SET status='revised',revised_by=?,updated=? WHERE ask_id=?", (by, time.time(), ask_id))
        self._follow(ask_id, 'revised')
