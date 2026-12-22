"""Page alignment and conservative evidence labels; no automatic change approval."""
from difflib import SequenceMatcher
import re
import unicodedata

import numpy as np


def normalize(text):
    # Keep numbers, formula symbols and punctuation; ignore whitespace and explicit watermarks.
    text = unicodedata.normalize("NFC", str(text))
    text = re.sub(r"\s+", "", text)
    return text.replace("仅供个人学习使用，未经授权不得另做他用", "").replace("上海教育出版社","")


def _features(pages):
    # Compare ink distribution rather than full-size pixels for sequence alignment.
    a = (255 - pages).astype("float32").reshape(len(pages), 53, 4, 25, 6)
    a = a.mean(axis=(2,4)).reshape(len(pages), -1)
    a = np.minimum(a, 100)
    return a / np.maximum(1, np.linalg.norm(a, axis=1, keepdims=True))


def align(left, right, before, after):
    weights = _features(left) @ _features(right).T
    m,n = weights.shape
    # Text anchors resolve page insertions even with slightly shifted scans.
    by_text = {s:i for i,s in enumerate(before) if len(s)>=45}
    for j,s in enumerate(after):
        if s in by_text:
            weights[by_text[s],j] = 1
    gap = .33
    costs = np.zeros((m+1,n+1))
    costs[:,0] = np.arange(m+1)*gap
    costs[0,:] = np.arange(n+1)*gap
    step = np.zeros_like(costs,dtype="int8")
    for i in range(1,m+1):
        for j in range(1,n+1):
            pair = costs[i-1,j-1] + min(.61,max(0.,1.-float(weights[i-1,j-1])))
            options = (pair,costs[i-1,j]+gap,costs[i,j-1]+gap)
            costs[i,j] = min(options)
            step[i,j] = options.index(costs[i,j])
    pairs = []
    while m or n:
        k = step[m,n] if m and n else (1 if m else 2)
        pairs.append((m if k!=2 else None,n if k!=1 else None))
        m -= int(k!=2)
        n -= int(k!=1)
    return pairs[::-1]


def compare(left,right):
    a,b = left["pages"],right["pages"]
    before = list(map(normalize,left["text"]))
    after = list(map(normalize,right["text"]))
    for i,j in align(a,b,before,after):
        if not i or not j:
            yield i,j,"候选新增页" if j else "候选删除页","","",""
            continue
        x,y = before[i-1],after[j-1]
        delta = np.abs(a[i-1].astype("int16")-b[j-1])
        changed = float((delta>28).mean())
        sample = ""
        ratio = ""
        if x==y and not delta.any():
            flag = "文字与缩略图一致"
        elif min(len(x),len(y))<30 or min(sum('\u4e00'<=c<='\u9fff' for c in s) for s in (x,y))<5:
            flag = "扫描或文字不足"
        elif x==y:
            flag = "文字一致，核图" if changed>.003 else "文字一致，轻微版面差异"
        else:
            matcher = SequenceMatcher(None,x,y,autojunk=False)
            ratio = round(matcher.ratio(),4)
            flag = "文字差异" if ratio>=.7 else "需核排版或错位"
            for tag,u,v,r,s in matcher.get_opcodes():
                if tag!="equal":
                    sample = "原 "+x[max(0,u-8):min(v+8,u+36)]+" → 另 "+y[max(0,r-8):min(s+8,r+36)]
                    break
        yield i,j,flag,ratio,round(changed,5),sample


def map_links(items, pairs):
    """Report both coordinate hypotheses. File location alone cannot identify the source."""
    first = {i:(j,status) for i,j,status,*_ in pairs if i}
    second = {j:(i,status) for i,j,status,*_ in pairs if j}
    for item in items:
        pages = item["source_pages"]
        flags = []
        mapped = []
        for lookup in (first,second):
            mapped.append(",".join(str(lookup.get(p,(None,))[0] or "—") for p in pages))
            flags.append("；".join(dict.fromkeys(lookup.get(p,(None,"页码越界"))[1] for p in pages)))
        yield [item["source_link"], item["question_id"], item["page_number"], item["column_name"],
               item["exercise_number"],",".join(map(str,pages)),mapped[0],flags[0],mapped[1],flags[1]]

