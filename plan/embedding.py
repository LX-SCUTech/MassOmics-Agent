"""离线轻量 embedding：字符 n-gram 哈希向量。
无需联网/下载模型，秒级运行，适合作为 Chroma 的 embedding_function。

原理：文本小写化 → 提取字符 n-gram(2/3/4) 与单词 → 哈希映射到固定维度向量 → L2 归一化。
对英文/中文代谢组学方法学术语有合理的词形与子词匹配能力。
"""
import hashlib
import re

DIM = 512

STOP = {"the", "and", "for", "with", "this", "that", "from", "are", "was", "were",
        "using", "use", "used", "data", "analysis", "is", "in", "of", "a", "an",
        "to", "we", "be", "as", "on", "by", "confirmn"}


def _buckets(s: str, salt: int, dim: int):
    h = hashlib.md5((s + "|" + str(salt)).encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big") % dim


def _iter_grams(text: str):
    clean = re.sub(r"\s+", " ", text.lower())
    for n in (2, 3, 4):
        for i in range(len(clean) - n + 1):
            yield clean[i:i + n]


def embed(text: str) -> list:
    vec = [0.0] * DIM
    if not text:
        return vec
    weight = 1.0
    for g in _iter_grams(text):
        vec[_buckets(g, 0, DIM)] += weight
    for tok in re.findall(r"[a-z0-9]+", text.lower()):
        if tok in STOP or len(tok) < 3:
            continue
        vec[_buckets(tok, 1, DIM)] += 2.0
    norm = sum(v * v for v in vec) ** 0.5
    return [v / norm for v in vec] if norm else vec


class NGramEmbedding:
    """Chroma embedding_function 兼容：__call__(inp: str|list[str]) -> list[list[float]]"""

    @staticmethod
    def name() -> str:
        return "ngram-hash-embedding"

    @staticmethod
    def is_legacy():
        return False

    @staticmethod
    def default_space():
        return "l2"

    @staticmethod
    def supported_spaces():
        return ["l2"]

    @staticmethod
    def get_config():
        return {"dimension": DIM}

    @classmethod
    def build_from_config(cls, config):
        if config != cls.get_config():
            raise ValueError("Incompatible n-gram embedding configuration")
        return cls()

    def __call__(self, input):
        return [embed(input)] if isinstance(input, str) else [embed(doc) for doc in input]

    embed_query = embed_documents = __call__
