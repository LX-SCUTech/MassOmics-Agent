"""Explicit metadata preview, validation and confirmation for Web sessions."""
from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from src.metadata_roles import METADATA_ROLE_COL_ALIASES, METADATA_SAMPLE_COL_ALIASES, resolve_metadata_roles
from web_frontend.backend.session_metadata import (
    collect_input_sample_ids, infer_group_label, metadata_candidates, metadata_source, normalize_sample_key,
)
from web_frontend.backend.session_storage import session_input_lock, session_upload_dir

USER_LOCKED_MARKER = 'metadata.user_locked'
REQUIRED_SAMPLE_COL = 'Sample'
DEFAULT_GROUP_COL = 'Group'


class MetadataEditorError(ValueError):
    pass


def _marker_path(upload: Path) -> Path:
    return upload / USER_LOCKED_MARKER


def is_user_locked(upload_dir: str | Path) -> bool:
    return _marker_path(Path(upload_dir)).is_file()


def _rows_from_frame(frame: pd.DataFrame) -> list[dict[str, str]]:
    return [{str(col): '' if pd.isna(value) else str(value).strip()
             for col, value in row.items()} for _, row in frame.iterrows()]


def _normalize_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    if not rows:
        raise MetadataEditorError('metadata 至少需要一行样本')
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise MetadataEditorError(f'第 {index} 行不是有效样本记录')
        values = {str(k).strip(): '' if v is None or (isinstance(v, float) and pd.isna(v))
                  else str(v).strip() for k, v in raw.items()}
        names = {k.casefold(): k for k in values}
        sample_col = next((names[a.casefold()] for a in METADATA_SAMPLE_COL_ALIASES
                           if a.casefold() in names), None)
        sample = values.get(sample_col, '')
        if not sample:
            raise MetadataEditorError(f'第 {index} 行缺少 Sample（样本名）')
        key = normalize_sample_key(sample)
        if key in seen:
            raise MetadataEditorError(f'样本名重复：{sample}')
        seen.add(key)
        group_col = names.get('group')
        row = {'Sample': sample, 'Group': values.get(group_col, '')}
        for col, value in values.items():
            if col not in {sample_col, group_col}:
                row[col] = value
        role_col = next((names[a.casefold()] for a in METADATA_ROLE_COL_ALIASES
                         if a.casefold() in names), None)
        try:
            roles, _, _ = resolve_metadata_roles(pd.DataFrame([row]))
        except ValueError as exc:
            raise MetadataEditorError(str(exc)) from exc
        row['SampleType'] = next(iter((roles or {}).values()), None) or (
            values[role_col].lower() if role_col else '')
        if 'is_qc' in row:
            row['is_qc'] = row['is_qc'].lower()
        normalized.append(row)
    return normalized


def _column_order(rows):
    columns = ['Sample', 'Group', 'SampleType']
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    return columns


def metadata_signature(rows) -> str:
    canonical = []
    normalized = _normalize_rows(rows)
    columns = _column_order(normalized)
    for row in normalized:
        canonical.append({**{key: row.get(key, '') for key in columns},
                          'Sample': normalize_sample_key(row['Sample'])})
    canonical.sort(key=lambda row: row['Sample'])
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def validate_metadata_rows(rows, samples: list[str] | None = None) -> dict:
    errors: list[str] = []
    try:
        normalized = _normalize_rows(rows)
    except MetadataEditorError as exc:
        return {'valid': False, 'errors': [str(exc)], 'missing_samples': [], 'extra_samples': [],
                'role_counts': {}, 'biological_groups': [], 'rows': []}
    actual = {normalize_sample_key(s): s for s in (samples or [])}
    provided = {normalize_sample_key(row['Sample']): row for row in normalized}
    missing = sorted(set(actual) - set(provided)) if samples is not None else []
    extra = sorted(set(provided) - set(actual)) if samples is not None else []
    if samples is not None and not samples:
        errors.append('尚未找到样本输入，请先导入 RAW/mzML 或已有特征表')
    if missing:
        errors.append('metadata 缺少输入样本：' + ', '.join(actual[k] for k in missing))
    if extra:
        errors.append('metadata 存在多余样本：' + ', '.join(provided[k]['Sample'] for k in extra))
    roles = {'sample': 0, 'qc': 0, 'blank': 0}
    groups = set()
    for row in normalized:
        sample, role = row['Sample'], row['SampleType']
        if not row['Group'] or row['Group'].casefold() in {'unknown', 'nan'}:
            errors.append(f'{sample}：请填写明确的 Group 分组')
        if role not in roles:
            errors.append(f'{sample}：SampleType 必须明确为 sample / qc / blank')
        else:
            roles[role] += 1
            if role == 'sample' and row['Group']:
                groups.add(row['Group'])
        flag = row.get('is_qc', '')
        if flag:
            truth = {'true', '1', 'yes', 't'}
            falsity = {'false', '0', 'no', 'f'}
            if flag not in truth | falsity or (flag in truth) != (role == 'qc'):
                errors.append(f'{sample}：is_qc 与 SampleType 不一致')
        key = normalize_sample_key(sample)
        if key in actual:
            row['Sample'] = actual[key]
    if not roles['sample']:
        errors.append('metadata 至少需要一个明确的生物样本（sample）')
    return {'valid': not errors, 'errors': errors,
            'missing_samples': [actual[k] for k in missing],
            'extra_samples': [provided[k]['Sample'] for k in extra],
            'role_counts': roles, 'biological_groups': sorted(groups), 'rows': normalized}


def _confirmation(upload: Path) -> dict:
    try:
        value = json.loads(_marker_path(upload).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _preview(rows, samples, *, source='manual', source_path=None):
    validation = validate_metadata_rows(rows, samples)
    shown = validation['rows'] or rows
    return {'rows': shown, 'columns': _column_order(shown), 'source': source,
            'source_path': source_path, 'confirmed': False, 'user_locked': False,
            'validation': {key: value for key, value in validation.items() if key != 'rows'},
            'groups': sorted({str(r.get('Group', '')) for r in shown if r.get('Group')})}


def preview_metadata_csv(content: bytes, samples: list[str], *, source='upload', source_path=None) -> dict:
    try:
        frame = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False, encoding='utf-8-sig')
    except Exception as exc:
        raise MetadataEditorError(f'无法读取 metadata CSV：{exc}') from exc
    return _preview(_rows_from_frame(frame), samples, source=source, source_path=source_path)


def resolve_metadata_source(value: str) -> Path:
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise MetadataEditorError('metadata 请使用服务器绝对路径')
    if path.is_dir():
        candidates = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() == '.csv')
        if len(candidates) != 1:
            detail = ', '.join(p.name for p in candidates) or '无 CSV 文件'
            raise MetadataEditorError(f'目录内必须恰有一个 CSV，请选择具体文件：{detail}')
        path = candidates[0]
    if path.suffix.lower() != '.csv' or not path.is_file():
        raise MetadataEditorError(f'metadata 必须是存在的 CSV 文件：{path}')
    return path.resolve(strict=True)


def verify_saved_metadata(path: Path):
    rows = _rows_from_frame(pd.read_csv(path, dtype=str, keep_default_na=False))
    if _confirmation(path.parent).get("signature") != metadata_signature(rows):
        raise MetadataEditorError("已确认的分组表发生变化，请核对后重新确认")


def get_metadata_editor_state(*, project_root: Path, storage_slug: str, paths=None, selection=None) -> dict:
    upload = session_upload_dir(project_root, storage_slug)
    samples = collect_input_sample_ids(upload, paths=paths)
    candidates = metadata_candidates(upload)
    target = upload / 'metadata.csv'
    rows = []
    error = None
    if _marker_path(upload).is_symlink():
        raise MetadataEditorError('样本表不属于当前会话，请重新导入')
    try:
        meta = metadata_source(upload, candidates, selection)
    except ValueError as exc:
        meta = None
        error = str(exc)
    if meta:
        try:
            rows = _rows_from_frame(pd.read_csv(meta, dtype=str, keep_default_na=False))
            if not rows:
                error = '样本表中没有样本记录，请重新选择'
        except Exception as exc:
            error = f'无法读取当前 metadata：{exc}'
    rows_from_file = bool(rows)
    if not rows and not error:
        rows = [{'Sample': name, 'Group': infer_group_label(name), 'SampleType': ''} for name in samples]
    confirmation = _confirmation(upload) if meta == target else {}
    selected = meta.relative_to(upload.resolve()).as_posix() if meta else None
    state = _preview(rows, samples, source=confirmation.get('source', 'session' if meta else 'inferred_preview'),
                     source_path=confirmation.get('source_path') or selected)
    if error:
        state['validation']['valid'] = False
        state['validation']['errors'].insert(0, error)
    confirmed = bool(meta == target and rows_from_file and state['validation']['valid']
                     and confirmation.get('signature') == metadata_signature(state['rows']))
    state.update(path=str(meta or target), exists=bool(meta), suggested_samples=samples,
                 candidates=list(candidates), selected=selected,
                 confirmed=confirmed, user_locked=is_user_locked(upload),
                 status='confirmed' if confirmed else 'needs_review')
    if confirmed:
        state['signature'] = confirmation['signature']
    return state


def require_confirmed_metadata(*, project_root: Path, storage_slug: str, paths=None) -> dict:
    state = get_metadata_editor_state(project_root=project_root, storage_slug=storage_slug, paths=paths)
    if not state['confirmed']:
        details = state['validation']['errors']
        raise MetadataEditorError('请先导入、核对并确认样本分组与角色。' + ('；'.join(details) if details else '当前分组尚未确认或已发生变化'))
    return state


def conversion_only(document: dict) -> bool:
    from src.tool_catalog import CATALOG_ENTRIES

    converters = {name for item in CATALOG_ENTRIES if item["module"] == "00_data_conversion"
                  for name in (item["keyword"], *item["mcp_tools"])}
    tools = {tool for step in document["steps"] for tool in step["tools"]}
    return bool(tools) and tools <= converters


def analysis_metadata_state(project_root, folder, slug, *, document=None, signature=None, paths=None):
    """Use the same grouping requirements before Web and command-line execution."""
    if document is not None and conversion_only(document):
        return None
    with session_input_lock(folder):
        if not signature and not is_user_locked(folder) and not any(
                p.is_file() and p.suffix.lower() in {".raw", ".mzml", ".mzxml"}
                for base in (folder, folder / "raw") if base.is_dir() for p in base.iterdir()):
            return None
        state = require_confirmed_metadata(project_root=project_root, storage_slug=slug, paths=paths)
        if document is not None and state["signature"] != signature:
            from web_frontend.backend.plan_lock import ReviewedPlanError
            raise ReviewedPlanError("计划未绑定当前分组，请在网页核对分组后重新生成并确认计划")
        return state


def _atomic_write(path: Path, content: bytes):
    fd, temporary = tempfile.mkstemp(prefix='.metadata-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_metadata_rows(*, project_root: Path, storage_slug: str, rows: list[dict[str, Any]],
                       paths=None, source='manual', source_path=None) -> dict:
    upload = session_upload_dir(project_root, storage_slug)
    with session_input_lock(upload):
        samples = collect_input_sample_ids(upload, paths=paths)
        validation = validate_metadata_rows(rows, samples)
        if not validation['valid']:
            raise MetadataEditorError('；'.join(validation['errors']))
        normalized = validation.pop('rows')
        signature = metadata_signature(normalized)
        meta, marker = upload / 'metadata.csv', _marker_path(upload)
        if meta.is_symlink() or marker.is_symlink():
            raise MetadataEditorError("分组表或确认记录指向其他位置，请重新导入")
        old_meta = meta.read_bytes() if meta.is_file() else None
        old_marker = marker.read_bytes() if marker.is_file() else None
        if old_meta is not None and old_marker is None:
            backup = upload / ('.metadata-original-' + hashlib.sha256(old_meta).hexdigest() + '.csv')
            if backup.is_symlink():
                raise MetadataEditorError("分组原件的保存位置异常，请核对当前会话")
            if not backup.exists():
                _atomic_write(backup, old_meta)
            elif backup.read_bytes() != old_meta:
                raise MetadataEditorError("分组原件备份内容不一致，请核对当前会话")
        previous = _confirmation(upload).get('signature')
        frame = pd.DataFrame(normalized, columns=_column_order(normalized))
        confirmation = {'source': source, 'source_path': source_path, 'signature': signature}
        try:
            _atomic_write(meta, frame.to_csv(index=False).encode('utf-8'))
            _atomic_write(marker, (json.dumps(confirmation, ensure_ascii=False) + '\n').encode())
        except BaseException:
            if old_meta is None:
                if meta.exists():
                    meta.unlink()
            else:
                _atomic_write(meta, old_meta)
            if old_marker is not None:
                _atomic_write(marker, old_marker)
            elif marker.exists():
                marker.unlink()
            raise
        state = get_metadata_editor_state(project_root=project_root, storage_slug=storage_slug, paths=paths)
        state.update(changed=previous != signature, n_samples=len(normalized), validation=validation)
        return state


def infer_metadata_from_inputs(*, project_root: Path, storage_slug: str, paths=None, preserve_user_locked=True) -> dict:
    upload = session_upload_dir(project_root, storage_slug)
    if preserve_user_locked and is_user_locked(upload):
        state = get_metadata_editor_state(project_root=project_root, storage_slug=storage_slug, paths=paths)
        state['warning'] = '已有人工确认表，已保留原值；样本变化请手动核对'
        return state
    samples = collect_input_sample_ids(upload, paths=paths)
    if not samples:
        raise MetadataEditorError('未找到可推断的样本，请先导入 mzML/raw 文件')
    return _preview([{'Sample': s, 'Group': infer_group_label(s), 'SampleType': ''} for s in samples],
                    samples, source='inferred_preview')
