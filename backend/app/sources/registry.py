"""AI Hot Radar - Source Adapter 注册表

基于稳定 source code 的 Adapter 注册机制。
支持装饰器注册、按码查找、重复注册拒绝。
"""

import logging

from app.sources.base import SourceAdapter
from app.sources.exceptions import SourceNotConfiguredError

logger = logging.getLogger(__name__)

_registry: dict[str, type[SourceAdapter]] = {}


def register_adapter(adapter_cls: type[SourceAdapter]) -> type[SourceAdapter]:
    """注册一个 Adapter 类。可用作类装饰器。

    Args:
        adapter_cls: SourceAdapter 的具体子类。

    Returns:
        原始类（允许装饰器用法）。

    Raises:
        ValueError: source_code 已被注册。
    """
    # 实例化临时对象获取 source_code
    # 注意：这里假设构造函数不需要参数
    code = adapter_cls().source_code
    if code in _registry:
        existing = _registry[code].__name__
        raise ValueError(f"Source '{code}' already registered by {existing}, cannot register {adapter_cls.__name__}")
    _registry[code] = adapter_cls
    logger.debug("Registered source adapter: %s -> %s", code, adapter_cls.__name__)
    return adapter_cls


def get_adapter(source_code: str) -> SourceAdapter:
    """按 source code 获取 Adapter 实例。

    Args:
        source_code: 稳定的数据源标识符。

    Returns:
        新的 Adapter 实例（无状态）。

    Raises:
        SourceNotConfiguredError: source_code 未注册。
    """
    cls = _registry.get(source_code)
    if cls is None:
        raise SourceNotConfiguredError(source_code)
    return cls()


def list_registered() -> list[str]:
    """返回已注册的 source code 列表（排序）。"""
    return sorted(_registry.keys())


def clear_registry() -> None:
    """清空注册表。仅用于测试。"""
    _registry.clear()
