"""Compile a readable book with exact source-page mapping and resumable pages."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import zipfile

import fitz

from .providers import ProviderError
from .store import dump

TEMPLATE_VERSION = 'book-layout-1'
PREAMBLE = r'''\documentclass[11pt]{ctexart}
\usepackage[paperwidth=170mm,paperheight=240mm,margin=18mm,top=20mm,bottom=22mm]{geometry}
\usepackage{amsmath,amssymb,mathtools,mathrsfs,bm,graphicx,longtable,booktabs,array}
\usepackage{adjustbox}
\setCJKmainfont{Noto Serif CJK SC}
\setCJKsansfont{Noto Sans CJK SC}
\setlength{\parindent}{0pt}
\setlength{\parskip}{5pt}
\linespread{1.18}
\setlength{\jot}{7pt}
\allowdisplaybreaks
\emergencystretch=2em
\providecommand{\tightlist}{\setlength{\itemsep}{0pt}\setlength{\parskip}{0pt}}
\providecommand{\overparen}[1]{\overset{\frown}{#1}}
\pagestyle{plain}
'''

# Only mathematical commands can pass through Pandoc's Math nodes. Other text
# is escaped by Pandoc; raw TeX, links, and external images never execute.
MATH_COMMANDS = set('''alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa varkappa lambda mu nu xi omicron pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega
Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega
frac dfrac tfrac cfrac binom dbinom tbinom sqrt root of over atop choose
left right middle big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr Biggl Biggr
sum prod coprod int iint iiint iiiint oint oiint lim limsup liminf varlimsup varliminf inf sup max min sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh coth log ln lg exp det dim ker gcd hom deg arg Pr mod bmod pmod pod
infty partial nabla ell hbar imath jmath wp Re Im aleph beth emptyset varnothing forall exists nexists neg lnot top bot
in ni notin subset supset subseteq supseteq subsetneq supsetneq subsetneqq supsetneqq nsubseteq nsupseteq
cup cap bigcup bigcap uplus sqcup sqcap biguplus bigsqcup setminus smallsetminus complement
le ge leq geq leqslant geqslant neq ne equiv approx sim simeq asymp cong propto doteq triangleq ll gg prec succ preceq succeq lesssim gtrsim nleq ngeq
to mapsto longmapsto gets rightarrow leftarrow leftrightarrow Rightarrow Leftarrow Leftrightarrow longrightarrow longleftarrow longleftrightarrow Longrightarrow Longleftarrow Longleftrightarrow uparrow downarrow updownarrow Uparrow Downarrow Updownarrow nearrow searrow nwarrow swarrow hookrightarrow hookleftarrow rightharpoonup rightharpoondown leftharpoonup leftharpoondown rightleftharpoons leadsto
times div cdot ast star circ bullet pm mp oplus ominus otimes oslash odot bigoplus bigotimes bigodot
land lor wedge vee bigwedge bigvee angle measuredangle triangle triangleleft triangleright perpendicular perp parallel nparallel mid nmid vert Vert lvert rvert lVert rVert langle rangle lceil rceil lfloor rfloor lbrace rbrace backslash
ldots cdots vdots ddots dots dotsc dotsb dotsm dotsi dotso colon prime doubleprime degree checkmark square Box Diamond diamond blacksquare therefore because
hat widehat bar overline underline tilde widetilde vec dot ddot dddot ddddot breve check acute grave mathring overbrace underbrace overrightarrow overleftarrow overleftrightarrow underrightarrow overparen overset underset stackrel substack sideset
text textrm textnormal textbf textit textsf texttt mbox mathrm mathbf mathit mathsf mathtt mathcal mathbb mathfrak mathscr boldsymbol bm operatorname mathop mathrel mathbin mathord mathpunct mathopen mathclose
displaystyle textstyle scriptstyle scriptscriptstyle limits nolimits displaylimits nonumber notag tag label begin end hline cline multicolumn rowcolor color
quad qquad enspace thinspace medspace thickspace negthinspace negmedspace negthickspace hspace vspace phantom hphantom vphantom smash strut mathstrut rule
not limits cases textcircled TeX LaTeX braces bracevert mkern kern vcenter subarray array aligned alignedat gathered split smallmatrix matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix
cr rm bf it cal displaylines cases dhat idotsint D H S P L l O o i j aa AA oe OE ae AE ss copyright pounds percent'''.split())
ENVIRONMENTS = {'array','aligned','alignedat','gathered','split','smallmatrix','matrix','pmatrix','bmatrix','Bmatrix','vmatrix','Vmatrix','cases','dcases','rcases','subarray','equation','equation*','align','align*','gather','gather*'}


def available():
    return bool(shutil.which('pandoc') and shutil.which('xelatex'))


def safe_math(text):
    if '^^' in text or any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        raise ValueError('Unsupported math escape')
    for command in re.findall(r'\\([A-Za-z]+)', text):
        if command not in MATH_COMMANDS:
            raise ValueError('Unsupported math command: ' + command)
    for environment in re.findall(r'\\(?:begin|end)\s*\{([^{}]+)\}', text):
        if environment not in ENVIRONMENTS:
            raise ValueError('Unsupported math environment')
    return text


def clean_ast(value):
    if isinstance(value, list):
        return [clean_ast(v) for v in value]
    if not isinstance(value, dict):
        return value
    kind = value.get('t')
    if kind == 'Math':
        safe_math(value['c'][1])
    elif kind in ('RawBlock', 'RawInline'):
        literal = {'t':'Str', 'c':value['c'][1]}
        return {'t':'Para', 'c':[literal]} if kind == 'RawBlock' else literal
    elif kind == 'Link':
        return {'t':'Span', 'c':[['',[],[]], clean_ast(value['c'][1])]}
    elif kind == 'Image':
        return {'t':'Span', 'c':[['',[],[]], [{'t':'Str','c':'〔插图见原页或本页附图〕'}]]}
    return {k:clean_ast(v) for k,v in value.items()}


async def command(args, cwd, stdin=None, timeout=90, env=None):
    proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=env,
                                              stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                                              stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(stdin), timeout)
    finally:
        if proc.returncode is None:
            proc.kill(); await proc.wait()
    if proc.returncode:
        raise ValueError('Conversion failed')
    return stdout


async def latex_body(text, folder):
    # Native PDF text need not have math delimiters. Never invent lost symbols.
    # Recognize Mathpix's heading notation before disabling arbitrary raw TeX.
    text = re.sub(r'\\(?:section|subsection|subsubsection)\*?\{([^{}\n]+)\}', r'\n## \1\n', text)
    raw = await command(['pandoc','--from=markdown+tex_math_dollars+tex_math_single_backslash-raw_tex-raw_html','--to=json'], folder, text.encode())
    ast = clean_ast(json.loads(raw))
    body = (await command(['pandoc','--from=json','--to=latex','--wrap=none'], folder, json.dumps(ast).encode())).decode()
    def fit_display(match):
        math = re.sub(r'\\tag\*?\{([^{}]*)\}', r'\\qquad\\text{(\1)}', match[1])
        return '\\begin{center}\\adjustbox{max width=\\linewidth}{$\\displaystyle ' + math + '$}\\end{center}'
    # Shrink only displays wider than the column; small equations keep font size.
    return re.sub(r'\\\[(.*?)\\\]', fit_display, body, flags=re.S)


async def typeset(pipeline, id, document):
    if not available():
        raise ProviderError('LaTeX 排版工具尚未就绪，识别与校对结果已保留。')
    store = pipeline.store; data = store.job(id)['data']
    state = data.setdefault('typesetting', {'pages':{}, 'status':'running'})
    folder = store.root / 'jobs' / id / 'latex'
    folder.mkdir(parents=True, exist_ok=True)
    completed = state.setdefault('pages', {})
    def save():
        store.update_job(id, phase='typeset', data=data, progress={'done':len(completed), 'total':len(document['pages'])})
    state['status'] = 'running'; save()
    env = {k:v for k,v in os.environ.items() if k in ('PATH','LANG','LC_ALL','TZ')}
    env.update(HOME=str(folder), openin_any='p', openout_any='p', shell_escape='f', max_print_line='1000')
    bodies = []; next_page = 1
    with fitz.open(document['path']) as source:
        for page in document['pages']:
            number = page['page']; key = str(number)
            digest = hashlib.sha256((TEMPLATE_VERSION + str(next_page) + page['text'] + dump(page.get('ocr_lines',[]))).encode()).hexdigest()
            target = folder / f'page-{number}.pdf'; body_path = folder / f'body-{number}.tex'
            if completed.get(key, {}).get('digest') == digest and target.exists() and body_path.exists():
                bodies.append(body_path.read_text()); next_page += completed[key]['page_count']; continue
            try:
                body = await latex_body(page['text'], folder)
                raw_page = source[number-1]
                figures = [line for line in page.get('ocr_lines', []) if line.get('type') in ('diagram','chart','table','image') and line.get('w',0) > .01 and line.get('h',0) > .01]
                fallback = not page['text'].strip()
                if fallback:
                    figures = [{'x':0,'y':0,'w':1,'h':1}]
                    body = r'\noindent 本页未识别出可重排文字，保留原页。' + '\n'
                for index, figure in enumerate(figures):
                    clip = fitz.Rect(figure['x']*raw_page.rect.width, figure['y']*raw_page.rect.height,
                                     (figure['x']+figure['w'])*raw_page.rect.width, (figure['y']+figure['h'])*raw_page.rect.height) & raw_page.rect
                    if clip.is_empty:
                        continue
                    name = f'figure-{number}-{index}.png'
                    raw_page.get_pixmap(matrix=fitz.Matrix(2,2), clip=clip, alpha=False).save(folder/name)
                    body += '\n\\begin{center}\\includegraphics[width=.94\\linewidth,height=.72\\textheight,keepaspectratio]{' + name + '}\\end{center}\n'
                body_path.write_text(body)
                tex_path = folder / f'page-{number}.tex'
                tex_path.write_text(PREAMBLE + '\n\\begin{document}\n\\setcounter{page}{' + str(next_page) + '}\n' + body + '\n\\end{document}\n')
                # Credentials are not inherited, shell escape disabled, and TeX
                # cannot open absolute or parent paths supplied by math content.
                await command(['xelatex','-no-shell-escape','-interaction=nonstopmode','-halt-on-error',tex_path.name], folder, timeout=90, env=env)
                with fitz.open(target) as compiled:
                    if len(compiled) < 1:
                        raise ValueError('Empty typeset page')
                    page_count = len(compiled)
                log = tex_path.with_suffix('.log').read_text(errors='replace')
                overfull = max([float(x) for x in re.findall(r'Overfull \\hbox \(([\d.]+)pt too wide\)', log)] or [0])
                if overfull > 8:
                    raise ValueError('Formula too wide')
                completed[key] = {'digest':digest,'fallback':fallback,'figures':len(figures),'page_count':page_count}
                next_page += page_count
                bodies.append(body); save()
            except (ValueError, OSError, asyncio.TimeoutError):
                state.update(status='failed', failed_page=number); save()
                raise ProviderError(f'第 {number} 页未通过 LaTeX 排版检查，请核对本页公式；识别和已完成排版已保留，原书可继续阅读。') from None
    merged = fitz.open(); mapping=[]; first_pages={}
    for page in document['pages']:
        number=page['page']; first_pages[number]=len(merged)+1
        with fitz.open(folder/f'page-{number}.pdf') as part:
            for local in range(len(part)):
                mapping.append([len(merged)+local+1, number])
            merged.insert_pdf(part)
    with fitz.open(document['path']) as source:
        toc = [[level,title,first_pages.get(page,1)] for level,title,page in source.get_toc() if page>0]
    if not toc:
        toc = [[1,f'原书第 {p} 页',r] for p,r in first_pages.items()]
    merged.set_toc(toc)
    documents = store.root/'documents'
    destination = documents/f'{document["id"]}.retypeset.pdf'
    temp = documents/f'{document["id"]}.retypeset.tmp.pdf'
    merged.save(temp, deflate=True); merged.close()
    map_path = documents/f'{document["id"]}.retypeset-map.json'
    map_temp=map_path.with_suffix('.tmp'); map_temp.write_text(dump(mapping)); map_temp.replace(map_path)
    temp.replace(destination)
    (folder/'book.tex').write_text(PREAMBLE + '\n\\begin{document}\n' + '\n\\clearpage\n'.join(bodies) + '\n\\end{document}\n')
    bundle = documents/f'{document["id"]}.latex.zip'
    temp_bundle = bundle.with_suffix('.tmp')
    with zipfile.ZipFile(temp_bundle,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(folder/'book.tex','book.tex')
        for path in folder.glob('figure-*.png'):
            archive.write(path,path.name)
        archive.write(map_path,'source-pages.json')
        archive.writestr('README.txt','使用 XeLaTeX 编译 book.tex。PDF 中每页对应的原书物理页见 source-pages.json。原 PDF 未修改。\n')
    temp_bundle.replace(bundle)
    state.update(status='completed', page_count=len(mapping), fallback_pages=[int(n) for n,r in completed.items() if r['fallback']])
    state.pop('failed_page',None); save()


def page_map(store, document_id, default=None):
    path = store.root/'documents'/f'{document_id}.retypeset-map.json'
    if path.is_file():
        return json.loads(path.read_text())
    return default
