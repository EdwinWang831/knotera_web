"""How an answer is laid out: the model that writes it decides, with a few components in its Markdown.

An answer is Markdown with LaTeX. Where a component is clearer than paragraphs, the model writes it between a line
`::name` and a line `::` (LAYOUT is the part of its instructions that describes them):

  steps       a proof or derivation: each step a `## conclusion` line followed by its working
  conditions  a theorem's conditions checked against this case: `- [x]` met, `- [ ]` not met, `- [?]` cannot tell,
              each `condition —— why`; the title after `::conditions` names the theorem
  quiz        a self-test: `? question`, options `- [ ]` and `- [x]` (exactly one correct), `> explanation`
  next        what the reader may want to ask next: `- question`, two to four of them

`[[n]]` refers to the n-th quotation in the reply's cites (from 1); knotera links it to the verified quotation.

Nothing the model writes is run. knotera draws the components with its own code (assets/knotera/answer.js reads them
the same way as `blocks` and `read` here), and the answer is stored as written. A component that cannot be read is
shown as the paragraphs it contains; a quiz question without exactly one correct option is left out, so its key is not
shown as text. `summary` records what an answer used and what could not be read, for the routes statistics.
"""
import os
import re

NAMES = ('steps', 'conditions', 'quiz', 'next')
OPEN = re.compile(r'^::(steps|conditions|quiz|next)(?:\s+(.*))?$')
CLOSE = '::'
STEP = re.compile(r'^#{2,4}\s+(.+)$')
CHECK = re.compile(r'^[-*+]\s+\[([ xX✓√×✗?？])\]\s*(.*)$')
BULLET = re.compile(r'^(?:[-*+]|\d{1,2}[.)、])\s+(.+)$')
QUESTION = re.compile(r'^[?？]\s*(.+)$')
MARKS = {'x': 'met', 'X': 'met', '✓': 'met', '√': 'met', ' ': 'unmet', '×': 'unmet', '✗': 'unmet', '?': 'unknown', '？': 'unknown'}
WHY = re.compile(r'\s*——\s*|\s+—\s+|\s+--\s+')
REF = re.compile(r'\[\[(\d{1,2})\]\]')
NEXT_MAX, NEXT_CHARS, OPTIONS = 4, 60, (2, 6)

LAYOUT = r'''
排版由你决定。默认写普通段落；只有当下面的组件比段落更清楚时才用，组件外照常写段落。学生明确指定格式、篇幅或只解释某一步时，优先满足该要求，不用组件改变指定格式或额外添加自测、接着问。组件以单独一行 ::名称 开始、单独一行 :: 结束，里面可以写 Markdown 和公式。
steps：三步以上的证明或推导。每步以“## 这一步的结论”开头，下面写推导和依据。
::steps
## 把一致收敛写成上确界趋于 0
……
## 估计 $|f_n(x)-f(x)|$
……
::
conditions：问能不能用某个定理、为什么不成立、需要什么条件时，逐条核对本题。[x] 满足，[ ] 不满足（能举反例就举），[?] 现有材料判断不了（说明缺什么）。
::conditions 定理名称
- [x] 条件 —— 为什么满足
- [ ] 条件 —— 哪里不满足
- [?] 条件 —— 缺什么
::
quiz：讲清一个概念或定理后，在末尾出 1–2 道题检查理解，只考刚讲过的内容，每题恰好一个正确选项；定位不清、请学生补充或只核对计算时不出。
::quiz
? 题目
- [ ] 错误选项
- [x] 正确选项
> 解析
::
next：放在回答最后，2–4 个学生最可能接着问的问题，每个不超过 20 字。
::next
- 问题
::
用到 cites 中第 n 条引文的句子末尾写 [[n]]（n 从 1 开始）。'''


def mode():
    """BOOK_LAYOUT: all (default), max (only Max lays its answers out), off."""
    value = os.getenv('BOOK_LAYOUT', 'all').strip().lower()
    return value if value in ('all', 'max', 'off') else 'all'


def system(base, selected):
    """The answer instructions for the model that will write it: with the components, unless they are switched off."""
    on = mode() == 'all' or (mode() == 'max' and selected == 'max')
    return base + '\n' + LAYOUT if on else base


def blocks(text):
    """The components in an answer, in order: {name, title, lines, closed}. One left open runs to the end."""
    found, current = [], None
    for line in str(text or '').split('\n'):
        bare = line.strip()
        if current is None:
            opened = OPEN.match(bare)
            if opened:
                current = {'name': opened[1], 'title': (opened[2] or '').strip(), 'lines': [], 'closed': False}
                found.append(current)
        elif bare == CLOSE:
            current['closed'], current = True, None
        else:
            current['lines'].append(line)
    return found


def _outside_math(text, pattern):
    """The first match of `pattern` not inside $…$."""
    for m in pattern.finditer(text):
        before = re.sub(r'\\\$', '', text[:m.start()])
        if before.count('$') % 2 == 0:
            return m
    return None


def read(block):
    """One component's parts, and `problem` when it cannot be shown as a component."""
    name, lines = block['name'], [l.rstrip() for l in block['lines']]
    if name == 'steps':
        intro, steps = [], []
        for line in lines:
            head = STEP.match(line.strip())
            if head:
                steps.append({'title': head[1].strip(), 'body': []})
            elif steps:
                steps[-1]['body'].append(line)
            else:
                intro.append(line)
        steps = [{**s, 'body': '\n'.join(s['body']).strip()} for s in steps]
        return _part(len(steps) >= 2, '少于两步', intro='\n'.join(intro).strip(), steps=steps)
    if name == 'conditions':
        intro, items = [], []
        for line in lines:
            item = CHECK.match(line.strip())
            if item:
                text, why = item[2].strip(), ''
                cut = _outside_math(text, WHY)
                if cut:
                    text, why = text[:cut.start()].strip(), text[cut.end():].strip()
                items.append({'state': MARKS[item[1]], 'text': text, 'why': why})
            elif items and line.strip():
                items[-1]['why'] = (items[-1]['why'] + '\n' + line.strip()).strip()
            elif not items:
                intro.append(line)
        items = [i for i in items if i['text']]
        return _part(bool(items), '没有条件', intro='\n'.join(intro).strip(), items=items)
    if name == 'quiz':
        questions, problems = [], []
        for line in lines:
            bare = line.strip()
            asked, option = QUESTION.match(bare), CHECK.match(bare)
            if asked:
                questions.append({'text': asked[1].strip(), 'options': [], 'explain': []})
            elif not questions:
                continue
            elif option:
                questions[-1]['options'].append({'text': option[2].strip(), 'correct': MARKS[option[1]] == 'met'})
            elif bare.startswith('>'):
                questions[-1]['explain'].append(bare[1:].strip())
            elif bare:
                q = questions[-1]
                if q['explain']: q['explain'].append(bare)
                elif q['options']: q['options'][-1]['text'] += ' ' + bare
                else: q['text'] += ' ' + bare
        kept = []
        for i, q in enumerate(questions):
            right = [j for j, o in enumerate(q['options']) if o['correct']]
            if not q['text'] or not OPTIONS[0] <= len(q['options']) <= OPTIONS[1] or len(right) != 1 or not all(o['text'] for o in q['options']):
                problems.append(f'第 {i + 1} 题不是两到六个选项、恰好一个正确')
                continue
            kept.append({'index': i, 'text': q['text'], 'options': [o['text'] for o in q['options']], 'answer': right[0],
                         'explain': '\n'.join(q['explain']).strip()})
        # the questions that can be asked are shown, the rest left out
        return {'usable': bool(kept), 'problem': '；'.join(problems) or (None if kept else '没有题目'), 'questions': kept}
    if name == 'next':
        items = [m[1].strip() for m in (BULLET.match(l.strip()) for l in lines) if m]
        items = [i for i in items if len(i) <= NEXT_CHARS][:NEXT_MAX]
        return _part(bool(items), '没有问题', items=items)
    return _part(False, '不认识的组件')


def _part(ok, problem, **parts):
    return {'usable': ok, 'problem': None if ok else problem, **parts}


def quiz_question(text, item):
    """The question `item` ("k.j": the k-th quiz's j-th question, from 0) of an answer, or None."""
    try:
        k, j = (int(x) for x in str(item).split('.'))
    except ValueError:
        return None
    quizzes = [b for b in blocks(text) if b['name'] == 'quiz']
    if not 0 <= k < len(quizzes):
        return None
    return next((q for q in read(quizzes[k])['questions'] if q['index'] == j), None)


def summary(text, cites=()):
    """What an answer's layout is: the components shown, what could not be read, and quotation references that
    point at no verified quotation."""
    shown, problems = [], []
    for b in blocks(text):
        part = read(b)
        if part['usable']:
            shown.append(b['name'])
        if part['problem']:
            problems.append(f"{b['name']}：{part['problem']}")
        if not b['closed']:
            problems.append(f"{b['name']}：没有结束行")
    known = {n for c in cites for n in c.get('n', [])}
    refs = sorted({int(n) for n in REF.findall(str(text or ''))})
    return {'components': shown, 'problems': problems, 'refs': refs, 'unverified_refs': [n for n in refs if n not in known]}
