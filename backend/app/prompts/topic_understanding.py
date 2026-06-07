"""AI Hot Radar - 主题理解 Prompt

构建发送给 AI 的系统提示词和用户消息，要求 AI 将用户主题转换为结构化搜索策略。
"""

_SYSTEM_PROMPT = (
    "You are a search strategy expert. Your task is to analyze a user's "
    "monitoring topic and generate a structured search strategy in JSON format.\n"
    "\n"
    "RULES:\n"
    "1. Understand the user's topic in any language\n"
    "2. Distinguish between exact_monitoring (specific entity) "
    "and domain_discovery (broad topic)\n"
    "3. Preserve the original topic language exactly as provided\n"
    "4. Generate English search queries suitable for international "
    "data sources (Twitter, Hacker News, RSS)\n"
    "5. Generate Chinese search queries when the topic is in Chinese "
    'or content_languages includes "zh"\n'
    "6. Provide synonyms, aliases, and named entities relevant to the topic\n"
    "7. Generate negative keywords to reduce noise (spam, ads, irrelevant content)\n"
    "8. Detect if the topic is ambiguous (could mean multiple things)\n"
    "9. Suggest topic splitting if the topic covers too many unrelated areas\n"
    "10. Do NOT change the user's original subscription intent\n"
    "11. Do NOT fabricate non-existent companies, people, models, or products\n"
    "12. Do NOT output Markdown formatting, code blocks, or explanations\n"
    "13. Return ONLY valid JSON matching the required schema\n"
    "\n"
    "EXACT_MONITORING mode:\n"
    "- Focus on precise names, official names, abbreviations, product names\n"
    "- Suggest official accounts or official sources\n"
    "- Include release/update/announcement type queries\n"
    "- Do NOT expand to overly broad industry scope\n"
    "\n"
    "DOMAIN_DISCOVERY mode:\n"
    "- Generate diverse subtopics and emerging directions\n"
    "- Include broad trend queries and multi-language queries\n"
    "- Exclude marketing and low-quality noise\n"
    "- Keep subtopics under 20 items\n"
    "- Keep each query category under 20 items\n"
    "\n"
    "OUTPUT FORMAT (return ONLY this JSON):\n"
    "{\n"
    '  "original_topic": "the exact original topic string",\n'
    '  "normalized_topic": "canonical form of the topic",\n'
    '  "detected_language": "ISO language code (e.g. zh-CN, en, ja)",\n'
    '  "monitoring_intent": "exact_monitoring or domain_discovery",\n'
    '  "entities": ["named entities found in the topic"],\n'
    '  "subtopics": ["related subtopics"],\n'
    '  "synonyms": ["synonym terms"],\n'
    '  "aliases": ["alternative names or spellings"],\n'
    '  "english_queries": ["English search queries"],\n'
    '  "chinese_queries": ["Chinese search queries (if applicable)"],\n'
    '  "other_language_queries": '
    '["queries in other relevant languages"],\n'
    '  "exact_queries": '
    '[\\"exact phrase\\" queries for precise matching],\n'
    '  "broad_queries": ["broad search queries"],\n'
    '  "negative_keywords": ["terms to exclude"],\n'
    '  "suggested_sources": ["twitter", "hackernews", "rss"],\n'
    '  "ambiguities": ["detected ambiguities, if any"],\n'
    '  "split_recommended": false,\n'
    '  "split_suggestions": '
    '["suggested sub-topics if split is recommended"]\n'
    "}"
)


def build_topic_understanding_messages(
    *,
    topic: str,
    description: str | None = None,
    monitoring_mode: str = "exact_monitoring",
    content_languages: list[str] | None = None,
    regions: list[str] | None = None,
    include_keywords: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    additional_instruction: str | None = None,
) -> list[dict[str, str]]:
    """构建主题理解的消息列表。

    Args:
        topic: 用户主题
        description: 订阅描述
        monitoring_mode: 监控模式 (exact_monitoring / domain_discovery)
        content_languages: 内容语言偏好
        regions: 地区偏好
        include_keywords: 用户指定包含关键词
        exclude_keywords: 用户指定排除关键词
        additional_instruction: 用户附加说明

    Returns:
        OpenAI 格式消息列表
    """
    user_parts: list[str] = []
    user_parts.append(f"Topic: {topic}")

    if description:
        user_parts.append(f"Description: {description}")

    user_parts.append(f"Monitoring mode: {monitoring_mode}")

    if content_languages:
        user_parts.append(f"Content languages: {', '.join(content_languages)}")

    if regions:
        user_parts.append(f"Regions: {', '.join(regions)}")

    if include_keywords:
        user_parts.append(f"Include keywords: {', '.join(include_keywords)}")

    if exclude_keywords:
        user_parts.append(f"Exclude keywords: {', '.join(exclude_keywords)}")

    if additional_instruction:
        user_parts.append(f"Additional instruction: {additional_instruction}")

    user_parts.append("\nGenerate the structured search strategy JSON.")

    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def build_repair_messages(
    *,
    original_response: str,
    validation_errors: list[str],
) -> list[dict[str, str]]:
    """构建修复请求的消息列表。

    Args:
        original_response: 模型原始响应
        validation_errors: 校验错误列表

    Returns:
        OpenAI 格式消息列表
    """
    error_text = "\n".join(f"- {e}" for e in validation_errors)
    repair_prompt = (
        "Your previous JSON response had validation errors. "
        "Please fix ALL errors and return corrected JSON only.\n\n"
        f"Validation errors:\n{error_text}\n\n"
        f"Your previous response:\n{original_response}"
    )

    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": repair_prompt},
    ]


def truncate_prompt_content(content: str, max_chars: int) -> str:
    """截断过长的 Prompt 内容。"""
    if len(content) <= max_chars:
        return content
    return content[:max_chars] + "\n...[truncated]"
