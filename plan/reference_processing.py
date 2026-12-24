"""Read-only, source-located local reference preparation for CLI/Web planning."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from plan.corpus_records import dois_in_text
from plan.knowledge_service import (
    append_reference_passages, read_reference, read_skill_index, reference_input, reference_paths,
)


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
    if not candidates:
        return []
    executable = shutil.which('tesseract')
    version = ''
    if executable:
        probe = subprocess.run([executable, '--version'], capture_output=True, text=True, timeout=5)
        if probe.returncode or not probe.stdout.strip():
            raise ValueError("OCR version unavailable")
        version = probe.stdout.splitlines()[0]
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


def prepare_reference(path, *, goal='', data_desc='', max_chars=None, cache_dir=None,
                      run_dir=None, indexed=None):
    if max_chars is None:
        import config as cfg
        max_chars = cfg.MOA_REFERENCE_MAX_CHARS
    source = Path(path).expanduser()
    audit = {'source_path': str(source), 'budget_chars': max_chars, 'budget_is_tokens': False, 'model_context_limit': 'unknown', 'blocks': [], 'images': []}
    try:
        content, digest = read_reference(source)
        if indexed is not None and indexed.get(str(source.resolve())) != digest:
            raise ValueError("Source changed or absent from the run index")
    except (OSError, RuntimeError, ValueError) as exc:
        audit.update(status='unreadable', reason=str(exc))
        return '', audit
    audit.update(source_hash=digest, input_chars=len(content), status='ok')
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
    try:
        images = _ocr(source, blocks, cache_dir)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        images = [{'status': 'failed', 'reason': type(exc).__name__}]
    audit['images'] = images
    # OCR is planning context only and counts toward the same budget.
    for index, row in enumerate(images):
        if row.get('status') == 'success' and row.get('text'):
            blocks.append({'block_id': f'ocr{index+1}', 'kind': 'ocr', 'section': row['caption'], 'line_start': None, 'line_end': None, 'text': f"OCR来源: {row['image_path']}\n方法: tesseract {row['version']} / eng\n{row['text']}", 'action': 'included', 'reason': 'local OCR, text only; image structure not interpreted', 'priority': 0})
    identities = []
    for block in blocks:
        if block['action'] == 'included' and block['kind'] != 'ocr':
            identities.extend(dois_in_text(block['text']))
    header = f"本地参考资料: {source}\n来源SHA256: {audit['source_hash']}\n"
    if identities:
        header += '正文DOI标识: ' + ' '.join(dict.fromkeys(identities)) + '\n'
    if len(header) > max_chars:
        header = ''
    remaining = max_chars - len(header)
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
    selected = [block for block in blocks if block['block_id'] in chosen]
    if run_dir and selected:
        try:
            # OCR supports planning only. It has no verbatim source lines for C to cite.
            append_reference_passages(run_dir, source, digest, [b for b in selected if b['kind'] != 'ocr'])
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError) as exc:
            audit['ledger_error'] = type(exc).__name__
            selected = []
    body = header + ''.join(chosen[block['block_id']] for block in selected) if selected else ''
    audit['blocks'] = [{k:v for k,v in block.items() if k != 'text'} for block in blocks]
    audit['output_chars'] = len(body)
    return body, audit


def prepare_references(references, *, goal='', data_desc='', max_chars=None, cache_dir=None,
                       run_dir=None, warnings=None):
    if max_chars is None:
        import config as cfg
        max_chars = cfg.MOA_REFERENCE_MAX_CHARS
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars <= 0:
        raise ValueError('reference budget must be a positive integer')
    warnings = warnings if warnings is not None else []
    references = reference_input(references)
    text = references.notes.strip()
    all_paths = reference_paths(references)
    paths = [path for path in all_paths if path.suffix.lower() in {".md", ".markdown", ".txt", ".pdf"}]
    if len(text) > max_chars:
        warnings.append("参考说明超过长度限制，已截短")
    text = text[:max_chars]
    if not paths:
        return text, []
    indexed = None
    if run_dir:
        try:
            sources = read_skill_index(run_dir)['user_reference_sources']
            indexed = {row['path']: row['sha256'] for row in sources}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            warnings.append(f"文献索引不可用，跳过文件（{type(exc).__name__}）")
            return text, []
    prepared, audits = [text] if text else [], []
    remaining = max_chars - len(text)
    # Short documents release unused space. Reserve all separators inside the limit.
    for i, path in enumerate(paths):
        share = max(0, remaining // (len(paths) - i) - (2 if prepared else 0))
        try:
            body, audit = prepare_reference(path, goal=goal, data_desc=data_desc, max_chars=share,
                                            cache_dir=cache_dir, run_dir=run_dir, indexed=indexed)
        except Exception as exc:
            # This boundary handles only the current optional document.
            body, audit = '', dict(source_path=str(path), status='unreadable', reason=type(exc).__name__)
        audits.append(audit)
        if audit['status'] != 'ok':
            warnings.append(f"参考资料 {path.name} 读取失败，已跳过")
        elif not body and not audit.get('ledger_error'):
            warnings.append(f"参考资料 {path.name} 没有可用或符合长度限制的段落")
        if audit.get('ledger_error'):
            warnings.append(f"参考资料 {path.name} 登记失败（{audit['ledger_error']}），已跳过该文献")
        if any(row.get('status') != 'success' for row in audit.get('images', [])):
            warnings.append(f"参考资料 {path.name} 有图片未能识别，保留可用文字")
        if body:
            remaining -= len(body) + (2 if prepared else 0)
            prepared.append(body)
    return '\n\n'.join(prepared), audits
