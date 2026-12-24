"""维护 C 侧生物学解释使用的 KEGG 本地表。

本机到 rest.kegg.jp 经常超时。请在能访问 KEGG 的机器上下载，放到
``knowledge/incoming/``，再在项目根执行::

    python -m web_frontend.backend.agent_c.knowledge.build_kegg_tables --from-downloads web_frontend/backend/agent_c/knowledge/incoming

``incoming/`` 里的文件名：

- ``br08901.keg``：通路官方分类。`<https://www.genome.jp/kegg-bin/download_htext?htext=br08901.keg>`_
- ``compound_pathway.tsv``：化合物与参考通路的对应。`<https://rest.kegg.jp/link/pathway/compound>`_
- ``compound_list.tsv``：化合物全库名称。`<https://rest.kegg.jp/list/compound>`_
- ``pathway_list.tsv``：通路名称，可选。`<https://rest.kegg.jp/list/pathway>`_

默认只读取显式提供的本地文件，不会联网。需要联网时必须显式添加 ``--online``。
也可以继续用 ``--compound-list``、``--pathway-list``、``--compound-pathway``、``--brite`` 分别指定。
``--batched`` 只补通路表和卡片里出现的化合物名称，不是全库。

名称表 kegg_pathway_names.tsv 和 kegg_compound_names.tsv 写入 src/tools/shared/pathway_resources/。
分类表 kegg_pathway_class.tsv 和关联表 compound_pathway.tsv 保留在本目录。
KEGG 数据仅供学术使用，遵守 KEGG 许可。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
INCOMING = HERE / "incoming"
KEGG_REST = "https://rest.kegg.jp"
DEFAULT_BATCH_DIR = HERE / ".cache" / "kegg_compound_batches"
BATCH_SIZE = 100
_TAG_RE = re.compile(r"<[^>]+>")
_MAP_RE = re.compile(r"(\d{5})")
_TOP_CATEGORY = {
    "metabolism": "metabolism",
    "genetic information processing": "genetic_information",
    "environmental information processing": "environmental_information",
    "cellular processes": "cellular_processes",
    "organismal systems": "organismal_or_cellular",
    "human diseases": "human_disease",
    "drug development": "drug",
}


def _fetch(path: str, timeout: float = 600.0, attempts: int = 3) -> str:
    last: Exception | None = None
    for _ in range(attempts):
        url = f"{KEGG_REST}/{path}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - retry only explicit HTTPS requests
            last = exc
    raise RuntimeError(f"KEGG REST 不可达: {path}: {last}")


def _write(name: str, body: str, source: str) -> Path:
    # The name dictionaries are shared with CLI rendering. Keep this script standalone.
    shared = HERE.parents[3] / "src/tools/shared/pathway_resources"
    out = (shared if name in {"kegg_pathway_names.tsv", "kegg_compound_names.tsv"} else HERE) / name
    stamp = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    source_text = str(source).strip()
    if source_text.startswith("copy of "):
        source_text = source_text[8:].strip()
    if source_text.startswith("/"):
        source_text = f"local_file:{Path(source_text).name}"
    lines = [f"# source: {source_text}", f"# date: {stamp}"]
    lines += [ln for ln in body.splitlines() if ln.strip() and not ln.startswith("#")]
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_suffix(out.suffix + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(out)
    return out


def _valid_compound_id(value: str) -> bool:
    return re.fullmatch(r"C\d{5}", value) is not None


def _valid_pathway_id(value: str) -> bool:
    return re.fullmatch(r"map\d{5}", value) is not None


def _count_rows(body: str) -> int:
    return sum(1 for line in body.splitlines() if line.strip() and not line.startswith("#"))


def _plain(text: str) -> str:
    return _TAG_RE.sub("", text).strip()


def category_for_sections(top: str, second: str) -> str:
    """Map a BRITE top section (and its child, for Metabolism) onto the report categories."""
    key = _plain(top).casefold()
    if key == "metabolism" and _plain(second).casefold().startswith("global and overview"):
        return "global_map"
    return _TOP_CATEGORY.get(key, "unknown")


def _keg_level(line: str) -> tuple[str, str] | None:
    """BRITE htext uses ``A<b>Section</b>`` or ``B  Subsection``; skip ordinary text."""
    if len(line) < 2 or line[0] not in "ABCD" or line[1].isalnum():
        return None
    return line[0], _plain(line[1:])


def _maps_from_keg(text: str) -> list[tuple[str, str, str]]:
    top = second = ""
    rows: list[tuple[str, str, str]] = []
    for raw in text.splitlines():
        parsed = _keg_level(raw.strip())
        if parsed is None:
            continue
        level, rest = parsed
        if level == "A":
            top, second = rest, ""
        elif level == "B":
            second = rest
        elif level == "C":
            found = _MAP_RE.search(rest)
            if not found or not top:
                continue
            map_id = f"map{found.group(1)}"
            section = f"{top} / {second}".strip().strip("/")
            rows.append((map_id, category_for_sections(top, second), section.strip()))
    return rows


def _maps_from_json(node: object, top: str = "", second: str = "") -> list[tuple[str, str, str]]:
    if not isinstance(node, dict):
        return []
    name = _plain(str(node.get("name") or ""))
    children = node.get("children") or []
    if name.casefold() in _TOP_CATEGORY:
        rows: list[tuple[str, str, str]] = []
        for child in children:
            rows.extend(_maps_from_json(child, name, ""))
        return rows
    found = _MAP_RE.match(name)
    if found and top:
        map_id = f"map{found.group(1)}"
        section = f"{top} / {second}".strip().strip("/")
        return [(map_id, category_for_sections(top, second), section.strip())]
    rows = []
    for child in children:
        rows.extend(_maps_from_json(child, top, name if top and not second else second))
    return rows


def parse_pathway_brite(text: str) -> list[tuple[str, str, str]]:
    """Return ``(map_id, category, section)`` from a BRITE htext or JSON download."""
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(stripped)
        nodes = data if isinstance(data, list) else [data]
        rows: list[tuple[str, str, str]] = []
        for node in nodes:
            rows.extend(_maps_from_json(node))
        return rows
    return _maps_from_keg(text)


def _wanted_compounds(compound_pathway_body: str) -> list[str]:
    ids = {ln.split("\t")[0].replace("cpd:", "").strip()
           for ln in compound_pathway_body.splitlines() if ln.startswith("cpd:")}
    for card_file in sorted((HERE / "cards").glob("*.json")):
        for card in json.loads(card_file.read_text(encoding="utf-8")).get("cards") or []:
            ids.update(card.get("kegg_ids") or [])
    return sorted(i for i in ids if _valid_compound_id(i))


def _batch_path(batch_dir: Path, batch: list[str]) -> Path:
    return batch_dir / f"batch_{hashlib.sha1('+'.join(batch).encode()).hexdigest()[:12]}.tsv"


def _cached_names(batch_dir: Path) -> tuple[dict[str, str], set[str]]:
    """(id → KEGG list 行, 已请求过的 id)；``# requested:`` 行记录 KEGG 没有返回的编号。"""
    lines: dict[str, str] = {}
    requested: set[str] = set()
    for path in sorted(batch_dir.glob("batch_*.tsv")):
        for ln in path.read_text(encoding="utf-8").splitlines():
            if ln.startswith("# requested:"):
                requested.update(ln.split(":", 1)[1].split())
            elif "\t" in ln:
                lines.setdefault(ln.split("\t")[0].replace("cpd:", ""), ln)
    return lines, requested | set(lines)


def _fetch_batched(ids: list[str], batch_dir: Path, workers: int = 6) -> str:
    """名称按化合物缓存在 batch_dir；重跑或增删化合物时只抓还没请求过的编号。"""
    batch_dir.mkdir(parents=True, exist_ok=True)
    _, done = _cached_names(batch_dir)
    missing = [i for i in ids if i not in done]
    batches = [missing[i:i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]

    def run(batch: list[str]) -> str:
        try:
            body = _fetch("list/" + "+".join(batch), timeout=300.0, attempts=2)
        except RuntimeError as exc:
            return str(exc)
        _batch_path(batch_dir, batch).write_text(f"# requested: {' '.join(batch)}\n{body}", encoding="utf-8")
        return ""

    with ThreadPoolExecutor(max_workers=workers) as pool:
        errors = [e for e in pool.map(run, batches) if e]
    if errors:
        raise RuntimeError(f"{len(errors)}/{len(batches)} 批失败，重跑同一命令可续传：{errors[0]}")
    lines, _ = _cached_names(batch_dir)
    return "\n".join(lines[i] for i in ids if i in lines)


def _normalize_link(body: str) -> str:
    """Keep reference-map links only. Organism codes (hsa00010) and ko00010 become map00010."""
    lines: list[str] = []
    for ln in body.splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) < 2:
            continue
        cpd = parts[0].strip()
        path = parts[1].strip()
        if path.startswith("path:"):
            path = path[5:]
        found = re.match(r"(?:map|ko|[a-z]{2,4})(\d{5})$", path)
        if not found:
            continue
        cpd_id = cpd.removeprefix("cpd:")
        if not _valid_compound_id(cpd_id):
            continue
        if not _valid_pathway_id(f"map{found.group(1)}"):
            continue
        if not cpd.startswith("cpd:"):
            cpd = f"cpd:{cpd}"
        lines.append(f"{cpd}\tpath:map{found.group(1)}")
    return "\n".join(dict.fromkeys(lines))


def _write_classes(rows: list[tuple[str, str, str]], source: str) -> int:
    if not rows:
        raise RuntimeError(
            "没有从分类文件里解析出通路编号。请下载 htext："
            " https://www.genome.jp/kegg-bin/download_htext?htext=br08901.keg"
        )
    body = "\n".join(f"{map_id}\t{category}\t{section}" for map_id, category, section in rows)
    _write("kegg_pathway_class.tsv", body, source)
    return len(rows)


def install_from_downloads(directory: Path) -> dict[str, int]:
    """Read whatever of the four KEGG downloads is present. No network."""
    directory = directory.resolve()
    counts: dict[str, int] = {}
    brite = _first_present(directory, ("br08901.keg", "br08901.txt", "br08901.json"))
    links = _first_present(directory, ("compound_pathway.tsv", "link_pathway_compound.txt"))
    names = _first_present(directory, ("compound_list.tsv", "compound_list.txt"))
    pathways = _first_present(directory, ("pathway_list.tsv", "pathway_list.txt"))
    if not any((brite, links, names, pathways)):
        raise RuntimeError(f"{directory} 里没有 br08901.keg、compound_pathway.tsv 或 compound_list.tsv")
    if brite is not None:
        rows = parse_pathway_brite(brite.read_text(encoding="utf-8"))
        if len(rows) < 100:
            raise RuntimeError(f"{brite.name} 只解析出 {len(rows)} 条通路，完整的 br08901 应有几百条。文件可能下错了。")
        counts["pathway_classes"] = _write_classes(rows, f"https://www.genome.jp/kegg-bin/download_htext?htext=br08901.keg (via {brite.name})")
    if pathways is not None:
        text = pathways.read_text(encoding="utf-8")
        counts["pathway_names"] = _count_rows(text)
        _write("kegg_pathway_names.tsv", text, f"{KEGG_REST}/list/pathway (via {pathways.name})")
    if links is not None:
        body = _normalize_link(links.read_text(encoding="utf-8"))
        n_links = len([ln for ln in body.splitlines() if ln.strip()])
        if n_links < 1000:
            raise RuntimeError(f"{links.name} 只有 {n_links} 条化合物–通路对应，拒绝覆盖现有知识表。")
        else:
            counts["compound_pathway"] = n_links
            _write("compound_pathway.tsv", body, f"{KEGG_REST}/link/pathway/compound (via {links.name})")
    if names is not None:
        text = names.read_text(encoding="utf-8")
        n = len([ln for ln in text.splitlines() if "\t" in ln and not ln.startswith("#")])
        if n < 15000:
            raise RuntimeError(f"化合物名称只有 {n} 行，拒绝覆盖现有的 kegg_compound_names.tsv。")
        else:
            counts["compound_names"] = n
            _write("kegg_compound_names.tsv", text, f"{KEGG_REST}/list/compound (via {names.name})")
    _print_membership(counts)
    return counts


def _first_present(directory: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        path = directory / name
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def _print_membership(counts: dict[str, int]) -> None:
    if counts:
        print("已更新 KEGG 表：" + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))


def build(
    compound_pathway: Path | None = None,
    *,
    compound_list: Path | None = None,
    pathway_list: Path | None = None,
    batched: bool = False,
    batch_dir: Path = DEFAULT_BATCH_DIR,
    online: bool = False,
) -> dict[str, int]:
    """从本地下载文件构建表；联网下载必须显式设置 ``online=True``。"""
    counts: dict[str, int] = {}
    if pathway_list and pathway_list.is_file():
        pathways, p_src = pathway_list.read_text(encoding="utf-8"), f"{KEGG_REST}/list/pathway (via {pathway_list.name})"
    elif online:
        pathways, p_src = _fetch("list/pathway"), f"{KEGG_REST}/list/pathway"
    else:
        raise FileNotFoundError("缺少 pathway_list。请提供本地文件，或显式指定 --online。")
    counts["pathway_names"] = len([ln for ln in pathways.splitlines() if ln.strip() and not ln.startswith("#")])
    _write("kegg_pathway_names.tsv", pathways, p_src)

    src = compound_pathway
    if src is not None and src.is_file():
        body, cp_src = src.read_text(encoding="utf-8"), f"copy of {src}"
    elif online:
        body, cp_src = _fetch("link/pathway/compound"), f"{KEGG_REST}/link/pathway/compound"
    else:
        raise FileNotFoundError("缺少 compound_pathway。请提供本地文件，或显式指定 --online。")
    normalized = _normalize_link(body)
    if not normalized:
        raise ValueError("compound_pathway 没有有效的 cpd:Cxxxxx 到 path:mapxxxxx 记录")
    body = normalized
    _write("compound_pathway.tsv", body, cp_src)
    counts["compound_pathway"] = len([ln for ln in body.splitlines() if ln.startswith("cpd:")])

    if compound_list and compound_list.is_file():
        compounds, c_src = compound_list.read_text(encoding="utf-8"), f"{KEGG_REST}/list/compound (via {compound_list.name})"
    elif batched:
        ids = _wanted_compounds(body)
        compounds = _fetch_batched(ids, batch_dir)
        c_src = (f"{KEGG_REST}/list/<ids> in batches of {BATCH_SIZE}; "
                 f"{len(ids)} compounds from compound_pathway.tsv and knowledge cards")
    elif online:
        compounds, c_src = _fetch("list/compound"), f"{KEGG_REST}/list/compound"
    else:
        raise FileNotFoundError("缺少 compound_list。请提供本地文件、使用 --batched，或显式指定 --online。")
    counts["compound_names"] = len([ln for ln in compounds.splitlines() if "\t" in ln])
    if counts["compound_names"] == 0:
        raise ValueError("compound_list 没有有效名称记录")
    _write("kegg_compound_names.tsv", compounds, c_src)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-downloads", type=Path, default=None,
                        help="含 br08901.keg、compound_pathway.tsv、compound_list.tsv 的目录，不访问网络")
    parser.add_argument("--brite", type=Path, default=None, help="br08901 的 htext 或 JSON")
    parser.add_argument("--compound-pathway", type=Path, default=None)
    parser.add_argument("--compound-list", type=Path, default=None)
    parser.add_argument("--pathway-list", type=Path, default=None)
    parser.add_argument("--batched", action="store_true")
    parser.add_argument("--batch-dir", type=Path, default=DEFAULT_BATCH_DIR)
    parser.add_argument("--online", action="store_true", help="显式允许从 KEGG HTTPS 下载缺少的本地文件")
    args = parser.parse_args()
    if args.from_downloads:
        print(install_from_downloads(args.from_downloads))
        return
    if args.brite:
        rows = parse_pathway_brite(args.brite.read_text(encoding="utf-8"))
        print("pathway_classes", _write_classes(rows, f"via {args.brite.name}"))
    local = any((args.brite, args.compound_pathway, args.compound_list, args.pathway_list, args.batched))
    if args.brite and not any((args.compound_pathway, args.compound_list, args.pathway_list, args.batched)):
        return
    if not local:
        raise SystemExit(
            "本机访问 KEGG 不稳定，请先把下载文件放到 knowledge/incoming/，再加 --from-downloads。\n"
            "链接和文件名见本模块开头的说明。"
        )
    print(build(args.compound_pathway, compound_list=args.compound_list, pathway_list=args.pathway_list,
                batched=args.batched, batch_dir=args.batch_dir, online=args.online))


if __name__ == "__main__":
    main()
