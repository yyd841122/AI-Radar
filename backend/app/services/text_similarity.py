"""AI Hot Radar - 文本标准化与相似度工具

提供确定性文本比对能力，不依赖 ML / Embedding / LLM。
用于事件合并规则的标题和关键词匹配。
"""

import re
import unicodedata

# ============================================================
# 阈值集中配置
# ============================================================


class MergeConfig:
    """事件合并阈值集中配置，单点修改生效。"""

    # 合并时间窗口（小时）
    TIME_WINDOW_HOURS: int = 72

    # 标题相似度 Jaccard 阈值（0-1）
    TITLE_SIMILARITY_THRESHOLD: float = 0.60

    # 关键词重叠 Jaccard 阈值（0-1）
    KEYWORD_OVERLAP_THRESHOLD: float = 0.45

    # 短标题最小 token 数：低于此值必须精确匹配
    MIN_TITLE_TOKENS_FOR_FUZZY: int = 5

    # 关键词提取的最小 token 数
    MIN_KEYWORD_TOKENS: int = 3


# ============================================================
# 标题标准化
# ============================================================

# 标题末尾常见来源后缀
_SOURCE_SUFFIX_RE = re.compile(
    r"\s*[-–—|/:]\s*(twitter|x\.com|hacker news|reddit|medium|youtube|github|dev\.to|substack)$",
    re.IGNORECASE,
)

# 多余标点/空白
_NORMALIZE_WS_RE = re.compile(r"\s+")
_NORMALIZE_PUNCT_RE = re.compile(r"[^\w\s]")


def _basic_clean(text: str) -> str:
    """基础清洗：NFKC 标准化、小写、去首尾空白。"""
    text = unicodedata.normalize("NFKC", text)
    text = text.lower().strip()
    return text


def normalize_title(title: str | None) -> str | None:
    """标准化标题，供精确比较使用。

    处理：
    - Unicode NFKC 标准化
    - 小写
    - 去除首尾空白
    - 去除常见来源后缀（如 " - Twitter"）
    - 折叠多余空白
    """
    if title is None:
        return None
    text = _basic_clean(title)
    if not text:
        return None
    # 去除尾部来源后缀
    text = _SOURCE_SUFFIX_RE.sub("", text)
    # 折叠空白
    text = _NORMALIZE_WS_RE.sub(" ", text).strip()
    return text or None


def tokenize_title(title: str | None) -> list[str]:
    """将标准化后的标题切分为 token 列表，用于相似度计算。

    返回小写 token 列表，已移除纯标点 token。
    """
    if not title:
        return []
    normalized = normalize_title(title)
    if not normalized:
        return []
    # 按标点和空白切分
    tokens = _NORMALIZE_PUNCT_RE.sub(" ", normalized).split()
    # 过滤纯数字或过短 token
    tokens = [t for t in tokens if len(t) > 1 or t.isalpha()]
    return tokens


# ============================================================
# 标题相似度
# ============================================================


def title_similarity(title_a: str | None, title_b: str | None) -> float:
    """计算两个标题的 Jaccard 相似度（基于 word bigram）。

    返回值 0.0-1.0。
    对于短标题（token 数 < MIN_TITLE_TOKENS_FOR_FUZZY），只做精确比较。
    """
    tokens_a = tokenize_title(title_a)
    tokens_b = tokenize_title(title_b)

    if not tokens_a or not tokens_b:
        return 0.0

    # 短标题保护：必须完全相同
    if len(tokens_a) < MergeConfig.MIN_TITLE_TOKENS_FOR_FUZZY or len(tokens_b) < MergeConfig.MIN_TITLE_TOKENS_FOR_FUZZY:
        return 1.0 if tokens_a == tokens_b else 0.0

    # Bigram Jaccard
    bigrams_a = set(zip(tokens_a, tokens_a[1:]))
    bigrams_b = set(zip(tokens_b, tokens_b[1:]))

    if not bigrams_a and not bigrams_b:
        return 0.0
    if not bigrams_a or not bigrams_b:
        return 0.0

    intersection = len(bigrams_a & bigrams_b)
    union = len(bigrams_a | bigrams_b)

    return intersection / union if union > 0 else 0.0


# ============================================================
# 关键词提取与重叠
# ============================================================

# 简单英文停用词表
_STOP_WORDS: set[str] = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "but",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "with",
    "by",
    "from",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "will",
    "would",
    "could",
    "should",
    "may",
    "might",
    "can",
    "shall",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "he",
    "she",
    "they",
    "we",
    "you",
    "i",
    "me",
    "my",
    "our",
    "your",
    "his",
    "her",
    "their",
    "not",
    "no",
    "so",
    "if",
    "then",
    "than",
    "too",
    "very",
    "just",
    "about",
    "also",
    "into",
    "up",
    "out",
    "over",
    "under",
    "after",
    "before",
    "between",
    "as",
    "all",
    "more",
    "some",
    "one",
    "two",
    "new",
    "first",
    "last",
    "other",
    "now",
    "when",
    "where",
    "why",
    "how",
    "which",
    "who",
    "what",
    "said",
    "says",
    "get",
    "got",
    "make",
    "made",
    "like",
    "back",
    "still",
    "well",
    "much",
    "many",
    "most",
    "only",
    "even",
    "already",
    "yet",
    "since",
    "while",
    "though",
    "although",
}


def extract_keywords(title: str | None, content: str | None) -> set[str]:
    """从标题和内容中提取关键词集合。

    策略：
    - 标题 token 优先
    - 内容仅取前 200 字符
    - 过滤停用词和过短 token
    - 至少返回 MIN_KEYWORD_TOKENS 个 token
    """
    source = ""
    if title:
        source += " " + title
    if content:
        source += " " + content[:200]

    if not source.strip():
        return set()

    text = _basic_clean(source)
    tokens = _NORMALIZE_PUNCT_RE.sub(" ", text).split()
    tokens = [t for t in tokens if len(t) > 1 and t not in _STOP_WORDS]

    result = set(tokens)
    if len(result) < MergeConfig.MIN_KEYWORD_TOKENS and title:
        # 标题 token 始终保留（即使很短）
        extra = _NORMALIZE_PUNCT_RE.sub(" ", _basic_clean(title)).split()
        result.update(t for t in extra if len(t) > 1)

    return result


def keyword_overlap(kw_a: set[str], kw_b: set[str]) -> float:
    """计算两个关键词集合的 Jaccard 重叠度。"""
    if not kw_a or not kw_b:
        return 0.0
    intersection = len(kw_a & kw_b)
    union = len(kw_a | kw_b)
    return intersection / union if union > 0 else 0.0
