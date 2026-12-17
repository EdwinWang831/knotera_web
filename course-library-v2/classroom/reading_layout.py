"""Conservative reading order and table/footnote separation for academic PDFs."""
import statistics


def reading_order(blocks):
    if not blocks: return []
    sizes = [b.get('_font',0) for b in blocks if b.get('_font',0)>0 and len(b['source'])>35]
    body_font = statistics.median(sizes) if sizes else 0
    for b in blocks:
        r=b['rect']; b.setdefault('kind','paragraph')
        if b['kind']=='paragraph' and body_font and b.get('_font',body_font)<body_font*.82 and r['y']>.75:
            b['kind']='footnote'
    notes=[b for b in blocks if b['kind']=='footnote']
    body=[b for b in blocks if b['kind']!='footnote']
    left=[b for b in body if b['rect']['x']<.35 and b['rect']['x']+b['rect']['w']<.56]
    right=[b for b in body if b['rect']['x']>.46 and b['rect']['w']<.5]
    if len(left)<2 or len(right)<2:
        return sorted(body,key=lambda b:(b['rect']['y'],b['rect']['x']))+notes
    gutter=(max(b['rect']['x']+b['rect']['w'] for b in left)+min(b['rect']['x'] for b in right))/2
    spanning=sorted([b for b in body if b['rect']['x']<gutter-.03 and b['rect']['x']+b['rect']['w']>gutter+.03],key=lambda b:b['rect']['y'])
    remaining=[b for b in body if b not in spanning];out=[]
    def band(items):
        return sorted(items,key=lambda b:(b['rect']['x']>=gutter,b['rect']['y'],b['rect']['x']))
    for wide in spanning:
        before=[b for b in remaining if b['rect']['y']<wide['rect']['y']]
        out.extend(band(before));out.append(wide)
        remaining=[b for b in remaining if b not in before]
    return out+band(remaining)+sorted(notes,key=lambda b:(b['rect']['y'],b['rect']['x']))


def tables_on(page, box):
    """Use ruled tables only; ambiguous borderless layouts stay as positioned text."""
    if not hasattr(page,'find_tables'): return []
    result=[]
    try:
        found=page.find_tables(strategy='lines')
        for table in found.tables:
            rows=table.extract()
            if len(rows)<2 or max(map(len,rows),default=0)<2:continue
            count=max(map(len,rows))
            clean=lambda v:str(v or '').replace('|','\\|').replace('\n',' ')
            rendered=['| '+' | '.join(clean(v) for v in row+['']*(count-len(row)))+' |' for row in rows]
            rendered.insert(1,'| '+' | '.join(['---']*count)+' |')
            result.append({'source':'\n'.join(rendered),'rect':box(table.bbox),'kind':'table','_font':0,'_line_height':0})
    except (ValueError,RuntimeError,IndexError):
        pass
    return result
