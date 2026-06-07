"""AI Hot Radar - SearchStrategy Service

业务逻辑：Prompt 构建、Mock 模式、结构化校验、版本管理、usage 协调。
"""

import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.openrouter import get_openrouter_client
from app.core.config import get_settings
from app.core.exceptions import (
    ActiveSearchStrategyNotFoundError,
    AIInvalidStructuredOutputError,
    AIOutputTooLargeError,
    SearchStrategyNotFoundError,
    SubscriptionNotFoundError,
)
from app.prompts.topic_understanding import (
    build_topic_understanding_messages,
    truncate_prompt_content,
)
from app.repositories.search_strategy import SearchStrategyRepository
from app.repositories.subscription import SubscriptionRepository
from app.schemas.search_strategy import (
    MAX_ADDITIONAL_INSTRUCTION_LENGTH,
    SearchStrategyGenerated,
    SearchStrategyListResponse,
    SearchStrategyRead,
    SearchStrategyUpdate,
)

logger = logging.getLogger(__name__)

# JSON 输出最大字符数
_MAX_OUTPUT_CHARS = 50000
# 每类查询最大数量
_MAX_QUERIES_PER_CATEGORY = 20
# 子主题最大数量
_MAX_SUBTOPICS = 20


class SearchStrategyService:
    """SearchStrategy 业务逻辑层"""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = SearchStrategyRepository(session)
        self.sub_repo = SubscriptionRepository(session)

    # --- 生成 ---

    async def generate(
        self,
        subscription_id: uuid.UUID,
        *,
        model_role: str = "fast",
        force_regenerate: bool = False,
        additional_instruction: str | None = None,
    ) -> tuple[SearchStrategyRead, bool]:
        """为订阅生成搜索策略。

        Returns:
            (strategy_read, generated) - generated=False 表示返回了已有策略
        """
        # 1. 查询 Subscription
        sub = await self.sub_repo.get_by_id(subscription_id)
        if sub is None:
            raise SubscriptionNotFoundError(str(subscription_id))

        # 2. 检查已有 active 策略
        if not force_regenerate:
            existing = await self.repo.get_active_for_subscription(subscription_id)
            if existing is not None:
                return SearchStrategyRead.model_validate(existing), False

        # 3. 限制附加说明长度
        safe_instruction = None
        if additional_instruction:
            safe_instruction = additional_instruction[:MAX_ADDITIONAL_INSTRUCTION_LENGTH]

        # 4. 构建 Prompt
        messages = build_topic_understanding_messages(
            topic=sub.topic,
            description=sub.description,
            monitoring_mode=sub.monitoring_mode.value if sub.monitoring_mode else "exact_monitoring",
            content_languages=sub.content_languages,
            regions=sub.regions,
            include_keywords=sub.include_keywords,
            exclude_keywords=sub.exclude_keywords,
            additional_instruction=safe_instruction,
        )

        # 5. 截断过长的 Prompt
        settings = get_settings()
        for i, msg in enumerate(messages):
            messages[i]["content"] = truncate_prompt_content(msg["content"], settings.AI_MAX_PROMPT_CHARS)

        # 6. 调用 AI
        client = get_openrouter_client()
        try:
            response = await client.chat_completion(
                messages=messages,
                model_role=model_role,
            )
        except Exception as e:
            # 记录失败 usage
            await self._log_usage(
                subscription_id=subscription_id,
                model=model_role,
                success=False,
                error_code=getattr(e, "code", "unknown"),
                client=client,
            )
            raise

        # 7. 校验结构化输出
        parsed = self._parse_and_validate(response.content)

        # 8. 规范化
        parsed = self._normalize_strategy(parsed)

        # 9. 版本管理 + 保存
        strategy = await self._create_new_version(
            subscription_id=subscription_id,
            parsed=parsed,
            model=response.model,
        )

        # 10. 记录成功 usage
        await self._log_usage(
            subscription_id=subscription_id,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            success=True,
            client=client,
        )

        return SearchStrategyRead.model_validate(strategy), True

    # --- 查询 ---

    async def get_active(self, subscription_id: uuid.UUID) -> SearchStrategyRead:
        """获取订阅的 active 策略"""
        # 先确认订阅存在
        sub = await self.sub_repo.get_by_id(subscription_id)
        if sub is None:
            raise SubscriptionNotFoundError(str(subscription_id))

        strategy = await self.repo.get_active_for_subscription(subscription_id)
        if strategy is None:
            raise ActiveSearchStrategyNotFoundError(str(subscription_id))
        return SearchStrategyRead.model_validate(strategy)

    async def get_by_id(self, strategy_id: uuid.UUID) -> SearchStrategyRead:
        """获取指定策略"""
        strategy = await self.repo.get_by_id(strategy_id)
        if strategy is None:
            raise SearchStrategyNotFoundError(str(strategy_id))
        return SearchStrategyRead.model_validate(strategy)

    async def list_by_subscription(
        self,
        subscription_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> SearchStrategyListResponse:
        """列出订阅的策略历史"""
        # 先确认订阅存在
        sub = await self.sub_repo.get_by_id(subscription_id)
        if sub is None:
            raise SubscriptionNotFoundError(str(subscription_id))

        items, total = await self.repo.list_by_subscription(
            subscription_id,
            page=page,
            page_size=page_size,
        )
        total_pages = SearchStrategyRepository.calc_total_pages(total, page_size)
        return SearchStrategyListResponse(
            items=[SearchStrategyRead.model_validate(item) for item in items],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    # --- 编辑 ---

    async def update_strategy(
        self,
        strategy_id: uuid.UUID,
        schema: SearchStrategyUpdate,
    ) -> SearchStrategyRead:
        """基于现有策略创建 user_edit 新版本"""
        existing = await self.repo.get_by_id(strategy_id)
        if existing is None:
            raise SearchStrategyNotFoundError(str(strategy_id))

        # 合并更新
        update_data = schema.model_dump(exclude_unset=True)
        base_data = {
            "subscription_id": existing.subscription_id,
            "version": existing.version,
            "detected_language": existing.detected_language,
            "normalized_topic": existing.normalized_topic,
            "monitoring_intent": existing.monitoring_intent,
            "entities": existing.entities,
            "subtopics": existing.subtopics,
            "synonyms": existing.synonyms,
            "aliases": existing.aliases,
            "english_queries": existing.english_queries,
            "chinese_queries": existing.chinese_queries,
            "other_language_queries": existing.other_language_queries,
            "exact_queries": existing.exact_queries,
            "broad_queries": existing.broad_queries,
            "negative_keywords": existing.negative_keywords,
            "suggested_sources": existing.suggested_sources,
            "ambiguities": existing.ambiguities,
            "split_recommended": existing.split_recommended,
            "split_suggestions": existing.split_suggestions,
        }

        # 用用户提供的字段覆盖
        for key, value in update_data.items():
            base_data[key] = value

        # 创建新版本
        strategy = await self._create_new_version(
            subscription_id=existing.subscription_id,
            parsed=base_data,
            model="user_edit",
        )

        return SearchStrategyRead.model_validate(strategy)

    # --- 激活 ---

    async def activate(self, strategy_id: uuid.UUID) -> SearchStrategyRead:
        """激活指定策略（幂等）"""
        strategy = await self.repo.get_by_id(strategy_id)
        if strategy is None:
            raise SearchStrategyNotFoundError(str(strategy_id))

        if strategy.is_active:
            return SearchStrategyRead.model_validate(strategy)

        # 停用同订阅其他策略 + 激活目标
        await self.repo.deactivate_all_for_subscription(strategy.subscription_id)
        await self.repo.activate_strategy(strategy_id)
        await self.session.flush()

        # 重新加载
        await self.session.refresh(strategy)
        return SearchStrategyRead.model_validate(strategy)

    # --- 内部方法 ---

    async def _create_new_version(
        self,
        subscription_id: uuid.UUID,
        parsed: dict[str, Any],
        model: str,
    ) -> Any:
        """创建新版本策略，停用旧 active。"""
        # 获取新版本号
        max_version = await self.repo.get_max_version(subscription_id)
        new_version = max_version + 1

        # 停用旧策略
        await self.repo.deactivate_all_for_subscription(subscription_id)

        # 创建新策略
        data = {
            "subscription_id": subscription_id,
            "version": new_version,
            "detected_language": parsed.get("detected_language"),
            "normalized_topic": parsed.get("normalized_topic"),
            "monitoring_intent": parsed.get("monitoring_intent"),
            "entities": parsed.get("entities"),
            "subtopics": parsed.get("subtopics"),
            "synonyms": parsed.get("synonyms"),
            "aliases": parsed.get("aliases"),
            "english_queries": parsed.get("english_queries"),
            "chinese_queries": parsed.get("chinese_queries"),
            "other_language_queries": parsed.get("other_language_queries"),
            "exact_queries": parsed.get("exact_queries"),
            "broad_queries": parsed.get("broad_queries"),
            "negative_keywords": parsed.get("negative_keywords"),
            "suggested_sources": parsed.get("suggested_sources"),
            "ambiguities": parsed.get("ambiguities"),
            "split_recommended": parsed.get("split_recommended", False),
            "split_suggestions": parsed.get("split_suggestions"),
            "is_active": True,
            "generated_by_model": model,
            "generated_at": datetime.now(UTC),
        }

        return await self.repo.create(data)

    def _parse_and_validate(self, raw_content: str) -> dict[str, Any]:
        """解析和校验 AI 输出。"""
        # 检查输出大小
        if len(raw_content) > _MAX_OUTPUT_CHARS:
            raise AIOutputTooLargeError()

        # 提取 JSON（处理 Markdown 代码块包裹）
        content = self._extract_json(raw_content)

        if content is None:
            raise AIInvalidStructuredOutputError("AI response is not valid JSON")

        # Pydantic 校验
        try:
            parsed = SearchStrategyGenerated.model_validate_json(content)
        except Exception as e:
            # 尝试一次修复
            raise AIInvalidStructuredOutputError(f"AI output validation failed: {e}")

        return parsed.model_dump()

    def _parse_with_repair(self, raw_content: str) -> dict[str, Any]:
        """解析 AI 输出（带修复尝试）。"""
        try:
            return self._parse_and_validate(raw_content)
        except AIInvalidStructuredOutputError:
            raise

    @staticmethod
    def _extract_json(text: str) -> str | None:
        """从文本中提取 JSON，处理 Markdown 代码块。"""
        text = text.strip()

        # 尝试直接解析
        if text.startswith("{"):
            try:
                json.loads(text)
                return text
            except json.JSONDecodeError:
                pass

        # 处理 Markdown 代码块
        pattern = r"```(?:json)?\s*\n?(.*?)\n?\s*```"
        match = re.search(pattern, text, re.DOTALL)
        if match:
            candidate = match.group(1).strip()
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                pass

        # 尝试找到第一个 { 到最后一个 }
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            candidate = text[start : end + 1]
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                pass

        return None

    @staticmethod
    def _normalize_strategy(parsed: dict[str, Any]) -> dict[str, Any]:
        """规范化策略数据。"""
        # 限制子主题数量
        subtopics = parsed.get("subtopics")
        if subtopics and isinstance(subtopics, list):
            parsed["subtopics"] = subtopics[:_MAX_SUBTOPICS]

        # 限制每类查询数量
        query_fields = [
            "english_queries",
            "chinese_queries",
            "other_language_queries",
            "exact_queries",
            "broad_queries",
        ]
        for field in query_fields:
            val = parsed.get(field)
            if val and isinstance(val, list):
                parsed[field] = val[:_MAX_QUERIES_PER_CATEGORY]

        # 确保 split_suggestions 有值时 split_recommended 为 True
        split_suggestions = parsed.get("split_suggestions")
        if split_suggestions and len(split_suggestions) > 0:
            parsed["split_recommended"] = True

        return parsed

    async def _log_usage(
        self,
        *,
        subscription_id: uuid.UUID,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        success: bool = True,
        error_code: str | None = None,
        client: Any = None,
    ) -> None:
        """记录 API 用量。"""
        is_mock = client is not None and client.__class__.__name__ == "MockOpenRouterClient"
        provider = "mock" if is_mock else "openrouter"
        if is_mock:
            provider = "mock"

        await self.repo.log_api_usage(
            {
                "provider": provider,
                "operation": "topic_understanding",
                "model": model,
                "subscription_id": subscription_id,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "estimated_cost": 0.0,
                "currency": "USD",
                "success": success,
                "error_code": error_code,
                "occurred_at": datetime.now(UTC),
            }
        )
