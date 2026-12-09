"""Read-only, source-located local reference preparation for CLI/Web planning."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _title(text):
    return re.sub(r"^[#\s]+|[*_`]+", "", text).strip()


def _blocks(content):
    """Preserve paragraph/table/code boundaries and original line locations."""
    result, pending, start, fence = [], [], 1, None
    def flush(end):
        if pending:
            text = '\n'.join(pending)
            kind = 'code' if fence else ('caption' if re.match(r'\s*(?:\*\*)?(?:Fig(?:ure)?\.?\s*[Ss]?\d+|图\s*\d+)', text, re.I) else 'paragraph')
            result.append({'text': text, 'kind': kind, 'line_start': start, 'line_end': end})
            pending.clear()
    for number, line in enumerate(content.splitlines(), 1):
        marker = re.match(r'^\s*(`{3,}|~{3,})', line)
        if fence:
            pending.append(line)
            if marker and marker[1][0] == fence[0]:
                flush(number)
                fence = None
            continue
        if marker:
            flush(number - 1)
            start, fence = number, marker[1]
            pending.append(line)
        elif re.match(r'^\s{0,3}#{1,6}\s+', line):
            flush(number - 1)
            result.append({'text': line, 'kind': 'heading', 'line_start': number, 'line_end': number})
        elif not line.strip():
            flush(number - 1)
        else:
            if not pending:
                start = number
            pending.append(line)
    flush(len(content.splitlines()))
    return result


def _priority(text, section, kind, query):
    if kind in {'caption', 'code'} or re.search(r'method|parameter|pre.processing|方法|参数|supplement|section\s*[34]', section, re.I):
        return 0
    if re.search(r'data availability|code availability|supplement|github|zenodo|数据|代码', text, re.I):
        return 0
    if re.search(r'LC.?MS|liquid chromatography|质谱|非挥发', query, re.I) and re.search(r'LC.?MS|non.volatile|PLS|PCA|hierarch|QC|MZmine|metNor|MS[¹²12]', text, re.I):
        return 0
    return 1 if kind == 'heading' else 2


def _ocr(source, blocks, cache_dir=None):
    records, candidates = [], []
    for index, block in enumerate(blocks):
        for raw in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', block['text']):
            caption = next((b['text'] for b in reversed(blocks[max(0, index-2):index]) if b['kind'] == 'caption'), '')
            candidates.append((0 if re.search(r'LC.?MS|PLS|PCA|metabol|molecular network', caption, re.I) else 1, raw, caption))
    executable = shutil.which('tesseract')
    version = ''
    if executable:
        version = subprocess.run([executable, '--version'], capture_output=True, text=True, timeout=5).stdout.splitlines()[0]
    started, count, seen = time.monotonic(), 0, set()
    for _, raw, caption in sorted(candidates, key=lambda row: row[0]):
        if raw in seen:
            continue
        seen.add(raw)
        row = {'source_path': str(source), 'image_reference': raw, 'caption': caption, 'method': 'tesseract', 'version': version, 'language': 'eng', 'psm': 11}
        records.append(row)
        if re.match(r'https?://|data:', raw, re.I):
            row.update(status='unreadable', reason='remote image not fetched')
            continue
        path = (source.parent / raw).resolve()
        row['image_path'] = str(path)
        if not path.is_relative_to(source.parent.resolve()):
            row.update(status='unreadable', reason='image outside supplied document directory')
            continue
        if not path.is_file() or not executable:
            row.update(status='unreadable', reason='missing image or tesseract')
            continue
        row['image_hash'] = _hash(path)
        key = hashlib.sha256((row['image_hash'] + version + 'eng-psm11-v2').encode()).hexdigest()
        cached = Path(cache_dir) / (key + '.json') if cache_dir else None
        if cached and cached.is_file():
            payload = json.loads(cached.read_text())
            row.update(status=payload['status'], text=payload.get('text', ''), cache_hit=True)
            continue
        if count >= 8 or time.monotonic() - started >= 120:
            row.update(status='unreadable', reason='OCR image/time budget')
            continue
        count += 1
        try:
            result = subprocess.run([executable, str(path), 'stdout', '-l', 'eng', '--psm', '11'], capture_output=True, text=True, timeout=min(30, max(0.1, 120 - (time.monotonic()-started))))
            row.update(status='success' if result.returncode == 0 else 'failed', text=result.stdout.strip(), stderr=result.stderr[-500:], cache_hit=False)
            if cached and row['status'] == 'success':
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.write_text(json.dumps(row, ensure_ascii=False))
        except (OSError, subprocess.TimeoutExpired) as exc:
            row.update(status='failed', reason=str(exc))
    return records


def prepare_reference(path, *, goal='', data_desc='', max_chars=None, cache_dir=None):
    if max_chars is None:
        import config as cfg
        max_chars = cfg.MOA_REFERENCE_MAX_CHARS
    source = Path(path).expanduser()
    audit = {'source_path': str(source), 'budget_chars': max_chars, 'budget_is_tokens': False, 'model_context_limit': 'unknown', 'blocks': [], 'images': []}
    try:
        content = source.read_text(encoding='utf-8', errors='replace')
    except OSError as exc:
        audit.update(status='unreadable', reason=str(exc))
        return '', audit
    audit.update(source_hash=_hash(source), input_chars=len(content), status='ok')
    blocks = _blocks(content)
    section, bibliography, admin = '', False, False
    for index, block in enumerate(blocks):
        title = _title(block['text'])
        if block['kind'] == 'heading':
            section = title
            bibliography = bool(re.fullmatch(r'References|Bibliography|参考文献|引用文献', title, re.I))
            admin = bool(re.search(r'CRediT|Acknowledg|competing interest|author contribution|致谢|利益冲突', title, re.I))
        action, reason = 'included', 'conservative source block'
        if bibliography and block['kind'] != 'caption':
            action, reason = 'omitted_bibliography', 'explicit bibliography section'
        elif (admin or re.search(r'E.mail addresses:|Corresponding authors at:|^<sup>[a-d]</sup>.*(?:University|Laboratory)', block['text'], re.I)) and not re.search(r'https?://.*(?:github|zenodo)|supplement|data availability|code availability', block['text'], re.I):
            action, reason = 'omitted_administrative', 'explicit administrative material'
        priority = _priority(block['text'], section, block['kind'], goal+' '+data_desc)
        block.update(block_id=f'b{index+1}', section=section, action=action, reason=reason, priority=priority)
    images = _ocr(source, blocks, cache_dir)
    audit['images'] = images
    # OCR text is ordinary source evidence and participates in the same budget.
    for index, row in enumerate(images):
        if row.get('status') == 'success' and row.get('text'):
            blocks.append({'block_id': f'ocr{index+1}', 'kind': 'ocr', 'section': row['caption'], 'line_start': None, 'line_end': None, 'text': f"OCR来源: {row['image_path']}\n方法: tesseract {row['version']} / eng\n{row['text']}", 'action': 'included', 'reason': 'local OCR, text only; image structure not interpreted', 'priority': 0})
    identities = []
    for block in blocks:
        if block['action'] == 'included' and block['kind'] != 'ocr':
            identities.extend(re.findall(r'10\.\d{4,9}/[\w.\-]+', block['text']))
    header = f"本地参考资料: {source}\n来源SHA256: {audit['source_hash']}\n"
    if identities:
        header += '正文DOI标识: ' + ' '.join(dict.fromkeys(identities)) + '\n'
    remaining = max(0, max_chars-len(header))
    chosen = {}
    for block in sorted(blocks, key=lambda item: (item['priority'], 0 if item['kind'] == 'caption' else 1)):
        if block['action'] != 'included':
            continue
        locator = f"[来源 {source.name}:{block['block_id']} lines:{block['line_start']}-{block['line_end']}]\n\n"
        rendered = locator + block['text'] + '\n\n'
        if len(rendered) <= remaining:
            chosen[block['block_id']] = rendered
            remaining -= len(rendered)
        else:
            block.update(action='truncated_budget', reason='whole block exceeds remaining reference character budget')
    body = header + ''.join(chosen[block['block_id']] for block in blocks if block['block_id'] in chosen)
    audit['blocks'] = [{k:v for k,v in block.items() if k != 'text'} for block in blocks]
    audit['output_chars'] = len(body)
    return body, audit


def prepare_references(references, *, goal='', data_desc='', max_chars=None, cache_dir=None):
    if max_chars is None:
        import config as cfg
        max_chars = cfg.MOA_REFERENCE_MAX_CHARS
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars <= 0:
        raise ValueError('reference budget must be a positive integer')
    text = (references or '').strip()
    paths = list(dict.fromkeys(Path(match.rstrip('.。),）')) for match in re.findall(r'(/[^\s,;，；]+)', text) if Path(match.rstrip('.。),）')).suffix.lower() in {'.md','.markdown','.txt'}))
    if not paths:
        return text, []
    # Allocate fairly; unused short-document shares can be used by longer files.
    sizes = []
    for path in paths:
        try:
            sizes.append(path.stat().st_size + 8000)
        except OSError:
            sizes.append(1000)
    shares = [min(size, max_chars//len(paths)) for size in sizes]
    spare = max_chars-sum(shares)
    for index in sorted(range(len(paths)), key=lambda i: sizes[i], reverse=True):
        extra = min(spare, max(0, sizes[index]-shares[index]))
        shares[index] += extra
        spare -= extra
    prepared, audits = [], []
    for path, share in zip(paths, shares):
        body, audit = prepare_reference(path, goal=goal, data_desc=data_desc, max_chars=share, cache_dir=cache_dir)
        prepared.append(body)
        audits.append(audit)
    return text+'\n\n'+'\n\n'.join(prepared), audits
