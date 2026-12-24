"""Agent C 镜像谱证据复核所需的候选峰对和一对一配对。"""

import bisect


def _match_candidates(
    peaks_a: list[tuple[float, float]],
    peaks_b: list[tuple[float, float]],
    mz_tol_da: float,
    weight_a: list[float] | None = None,
    weight_b: list[float] | None = None,
    shifts: list[float] | None = None,
) -> list[tuple[float, int, int]]:
    """收集全部容差窗口候选匹配（CS2/CS5）。

    对齐 GNPS find_match_peaks_efficient（spectrum_alignment.py:29-47）：对 a 侧
    每个峰，在按 m/z 升序排序的 b 侧峰列表上，用 stdlib bisect 找
    [mz - shift - tol - 1e-6, mz - shift + tol + 1e-6] 窗口内全部候选
    （adj_tolerance = tol + 1e-6，规避浮点边界，CS5）；shifts 支持多位移并集
    （GNPS score_alignment 的零位移 + 位移匹配并集，:95-110）。
    候选权重 = weight_a[i] * weight_b[j]（GNPS alignment_to_match :69-77）；
    权重缺省取 1.0。
    返回 [(权重积, a 索引, b 索引), ...]，按权重积降序。
    """
    if mz_tol_da <= 0 or not peaks_a or not peaks_b:
        return []
    adj_tolerance = mz_tol_da + 1e-6  # CS5
    shift_list = shifts if shifts is not None else [0.0]
    order_b = sorted(range(len(peaks_b)), key=lambda j: peaks_b[j][0])
    b_mz = [peaks_b[j][0] for j in order_b]
    w_a = weight_a if weight_a is not None else [1.0] * len(peaks_a)
    w_b = weight_b if weight_b is not None else [1.0] * len(peaks_b)
    candidates: list[tuple[float, int, int]] = []
    for i, (mz_a, intensity_a) in enumerate(peaks_a):
        if mz_a <= 0 or intensity_a <= 0 or w_a[i] == 0.0:
            continue
        for shift in shift_list:
            lo = bisect.bisect_left(b_mz, mz_a - shift - adj_tolerance)
            hi = bisect.bisect_right(b_mz, mz_a - shift + adj_tolerance)
            for jj in range(lo, hi):
                j = order_b[jj]
                if peaks_b[j][1] <= 0 or w_b[j] == 0.0:
                    continue
                candidates.append((w_a[i] * w_b[j], i, j))
    candidates.sort(key=lambda t: t[0], reverse=True)
    return candidates


def _greedy_one_to_one(candidates: list[tuple[float, int, int]]) -> list[tuple[int, int]]:
    """按权重积降序贪心一对一选取匹配对（CS2/JS4）。

    对齐 GNPS score_alignment（:110-125）与 matchms score_best_matches
    （spectrum_similarity_functions.py:96-103）：每个峰至多匹配一次。
    返回匹配峰对 (a 索引, b 索引) 列表。
    """
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _weight, i, j in candidates:
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        pairs.append((i, j))
    return pairs
