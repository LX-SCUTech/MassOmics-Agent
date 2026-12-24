"""MGF 查询谱的流式读取。身份与基本有效性共用，强度处理由各算法决定。"""
import math
from dataclasses import dataclass


@dataclass
class Spectrum:
    headers: dict[str, str]
    precursor_mz: float
    peaks: list[tuple[float, float]]
    raw_block: str = ""

    @property
    def feature_id(self) -> str:
        return next((self.headers[key] for key in ("FEATURE_ID", "TITLE", "SCANS")
                     if self.headers.get(key)), "")


def read_spectra(path, *, require_id=True, unique_ids=False, keep_block=False):
    """逐块检查前体和有效峰。仅一张谱对应一个节点的算法需要唯一编号。"""
    headers = None
    count = 0
    seen = set()
    with open(path, encoding="utf-8-sig") as stream:
        for raw in stream:
            line = raw.strip()
            key = line.upper()
            if keep_block and headers is not None:
                block.append(raw)
            if key == "BEGIN IONS":
                if headers is not None:
                    raise ValueError("MGF 谱图块未结束")
                headers, peaks = {}, []
                if keep_block:
                    block = [raw]
            elif key == "END IONS":
                if headers is None or not peaks:
                    raise ValueError("MGF 谱图块缺少起始标记或有效碎片峰")
                try:
                    precursor = float(headers.get("PEPMASS", "").split()[0])
                except (IndexError, ValueError) as exc:
                    raise ValueError("MGF 前体质量无效") from exc
                if not math.isfinite(precursor) or precursor <= 0:
                    raise ValueError("MGF 前体质量无效")
                spectrum = Spectrum(headers, precursor, peaks, "".join(block) if keep_block else "")
                if require_id and not spectrum.feature_id:
                    raise ValueError(f"MGF 第 {count + 1} 张谱缺少 FEATURE_ID、TITLE 或 SCANS")
                if unique_ids:
                    if spectrum.feature_id in seen:
                        raise ValueError(f"MGF 谱图身份重复: {spectrum.feature_id!r}")
                    seen.add(spectrum.feature_id)
                count += 1
                yield spectrum
                headers = None
            elif headers is not None and line and not line.startswith(("#", ";", "!", "/")):
                name, separator, value = line.partition("=")
                if separator:
                    name = name.strip().upper()
                    if name in {"FEATURE_ID", "TITLE", "SCANS", "PEPMASS"} and name in headers:
                        raise ValueError(f"MGF 谱图字段重复: {name}")
                    headers[name] = value.strip()
                    continue
                try:
                    mass, intensity = map(float, line.split()[:2])
                except ValueError:
                    continue
                if math.isfinite(mass) and math.isfinite(intensity) and mass > 0 and intensity > 0:
                    peaks.append((mass, intensity))
    if headers is not None or not count:
        raise ValueError("MGF 未包含完整谱图")
