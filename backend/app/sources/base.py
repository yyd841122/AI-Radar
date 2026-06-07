"""AI Hot Radar - Source Adapter 抽象基类

定义所有数据源 Adapter 的统一接口。
具体实现（Twitter、HN、RSS）必须继承此类并实现所有抽象方法。
"""

from abc import ABC, abstractmethod

from app.models.enums import SourceType
from app.sources.types import FetchRequest, FetchResult, SourceInfo, SourceItem


class SourceAdapter(ABC):
    """Source Adapter 抽象基类。

    生命周期：validate_config -> build_queries -> fetch -> normalize。
    所有方法均为 async，支持异步 HTTP 调用。
    """

    @property
    @abstractmethod
    def source_code(self) -> str:
        """返回稳定的 source code 字符串（如 'twitter', 'hackernews'）。"""

    @property
    @abstractmethod
    def source_type(self) -> SourceType:
        """返回该 Adapter 对应的 SourceType 枚举值。"""

    @abstractmethod
    async def validate_config(self, source: SourceInfo) -> None:
        """校验数据源配置（API Key、端点等）。

        Args:
            source: 数据源配置信息。

        Raises:
            SourceNotConfiguredError: 配置缺失。
            SourceAuthFailedError: 认证失败。
        """

    @abstractmethod
    async def build_queries(self, request: FetchRequest) -> list[str]:
        """将 SearchStrategy 转换为数据源特定的查询字符串。

        Args:
            request: 包含 search_strategy 的请求对象。

        Returns:
            数据源特定的查询字符串列表。
        """

    @abstractmethod
    async def fetch(self, request: FetchRequest) -> FetchResult:
        """从数据源抓取数据并返回标准化结果。

        这是扫描管线的主入口。内部调用 build_queries、HTTP 请求、normalize。

        Args:
            request: 完整的抓取请求。

        Returns:
            FetchResult: 包含标准化后的 SourceItem 列表。
        """

    @abstractmethod
    async def normalize(self, raw_item: dict) -> SourceItem:
        """将单条原始 API 响应标准化为 SourceItem。

        可由 fetch() 内部调用，也可独立用于测试。

        Args:
            raw_item: 原始 API 响应字典。

        Returns:
            标准化后的 SourceItem。
        """

    @abstractmethod
    async def health_check(self, source: SourceInfo) -> bool:
        """检查数据源是否可达和健康。

        Args:
            source: 数据源配置信息。

        Returns:
            True 表示健康，False 表示不可用。不抛异常。
        """
