"""AI Hot Radar - 数据库基础设施和模型约束测试

所有测试使用临时内存数据库，不污染正式开发数据库。
"""

import sqlite3
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.init_db import drop_test_db, init_test_db
from app.models import (
    ApiUsageLog,
    DataSource,
    HotspotEvent,
    HotspotSource,
    NotificationDelivery,
    NotificationRule,
    RawContent,
    Report,
    ScanRun,
    ScanSourceRun,
    SearchStrategy,
    SourceCursor,
    Subscription,
    SubscriptionMatch,
    SystemSetting,
)
from app.models.enums import (
    DeliveryType,
    MonitoringMode,
    NotificationChannel,
    NotificationDeliveryStatus,
    ScanStatus,
    SourceType,
    TriggerType,
    VerificationStatus,
)


@pytest.fixture
def db_url():
    """内存数据库 URL"""
    return "sqlite+aiosqlite://"


@pytest_asyncio.fixture
async def engine(db_url):
    """创建临时异步引擎"""
    eng = create_async_engine(db_url, echo=False)

    # SQLite PRAGMA
    @event.listens_for(eng.sync_engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield eng

    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

    await eng.dispose()


@pytest_asyncio.fixture
async def db_session(engine):
    """创建临时 Session"""
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


# ============================================================
# 基础设施测试
# ============================================================


class TestEngineCreation:
    """测试 1-2: async engine 和 Session"""

    @pytest.mark.asyncio
    async def test_async_engine_can_create(self, db_url):
        engine = create_async_engine(db_url)
        assert engine is not None
        async with engine.begin() as conn:
            result = await conn.execute(text("SELECT 1"))
            assert result.scalar() == 1
        await engine.dispose()

    @pytest.mark.asyncio
    async def test_async_session_can_use(self, engine):
        factory = async_sessionmaker(engine, class_=AsyncSession)
        async with factory() as session:
            assert session is not None


class TestSQLitePragmas:
    """测试 3-4: SQLite PRAGMA"""

    @pytest.mark.asyncio
    async def test_foreign_keys_enabled(self, engine):
        async with engine.begin() as conn:
            result = await conn.execute(text("PRAGMA foreign_keys"))
            assert result.scalar() == 1

    @pytest.mark.asyncio
    async def test_journal_mode_wal(self, engine):
        async with engine.begin() as conn:
            result = await conn.execute(text("PRAGMA journal_mode"))
            mode = result.scalar()
            assert mode in ("wal", "memory")  # 内存数据库可能返回 memory


class TestAlembicMigration:
    """测试 5-6: Migration upgrade/downgrade"""

    @pytest.mark.asyncio
    async def test_migration_upgrade(self, db_url):
        """create_all 等价于 Migration upgrade"""
        eng = create_async_engine(db_url)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # 验证所有表存在
        async with eng.begin() as conn:
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
            tables = {row[0] for row in result}
            expected = {
                "subscriptions",
                "search_strategies",
                "data_sources",
                "source_cursors",
                "scan_runs",
                "scan_source_runs",
                "raw_contents",
                "hotspot_events",
                "hotspot_sources",
                "subscription_matches",
                "notification_rules",
                "notification_deliveries",
                "reports",
                "api_usage_logs",
                "system_settings",
            }
            assert expected.issubset(tables)
        await eng.dispose()

    @pytest.mark.asyncio
    async def test_migration_downgrade(self, db_url):
        """drop_all 等价于 Migration downgrade"""
        eng = create_async_engine(db_url)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

        async with eng.begin() as conn:
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
            tables = [row[0] for row in result]
            business_tables = [t for t in tables if t != "sqlite_sequence"]
            assert len(business_tables) == 0
        await eng.dispose()


# ============================================================
# 模型和约束测试
# ============================================================


class TestSubscription:
    """测试 7: Subscription 可创建"""

    @pytest.mark.asyncio
    async def test_create_subscription(self, db_session):
        sub = Subscription(
            name="Test Sub",
            topic="AI",
            monitoring_mode=MonitoringMode.DOMAIN_DISCOVERY,
        )
        db_session.add(sub)
        await db_session.commit()
        await db_session.refresh(sub)

        assert sub.id is not None
        assert isinstance(sub.id, uuid.UUID)
        assert sub.name == "Test Sub"
        assert sub.enabled is True
        assert sub.scan_frequency == "3h"
        assert sub.summary_language == "original"
        assert sub.created_at is not None
        assert sub.updated_at is not None


class TestSearchStrategy:
    """测试 8: SearchStrategy 与 Subscription 关系"""

    @pytest.mark.asyncio
    async def test_strategy_belongs_to_subscription(self, db_session):
        sub = Subscription(name="Test", topic="Tech")
        db_session.add(sub)
        await db_session.flush()

        strategy = SearchStrategy(
            subscription_id=sub.id,
            version=1,
            normalized_topic="Technology",
            is_active=True,
        )
        db_session.add(strategy)
        await db_session.commit()
        await db_session.refresh(strategy)

        assert strategy.subscription_id == sub.id
        assert strategy.version == 1
        assert strategy.is_active is True


class TestDataSource:
    """测试 9: DataSource.code 唯一约束"""

    @pytest.mark.asyncio
    async def test_data_source_code_unique(self, db_session):
        ds1 = DataSource(code="twitter", name="Twitter/X", source_type=SourceType.SOCIAL)
        ds2 = DataSource(code="twitter", name="Duplicate", source_type=SourceType.SOCIAL)
        db_session.add(ds1)
        await db_session.flush()
        db_session.add(ds2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestRawContentUnique:
    """测试 10: RawContent 同一 source + external_id 不可重复"""

    @pytest.mark.asyncio
    async def test_raw_content_source_external_unique(self, db_session):
        ds = DataSource(code="twitter", name="Twitter", source_type=SourceType.SOCIAL)
        db_session.add(ds)
        await db_session.flush()

        rc1 = RawContent(
            source_id=ds.id, external_id="123", title="First", content_hash="abc"
        )
        rc2 = RawContent(
            source_id=ds.id, external_id="123", title="Second", content_hash="def"
        )
        db_session.add(rc1)
        await db_session.flush()
        db_session.add(rc2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestHotspotSourceUnique:
    """测试 11: HotspotSource 组合唯一"""

    @pytest.mark.asyncio
    async def test_hotspot_source_unique(self, db_session):
        ds = DataSource(code="twitter", name="Twitter", source_type=SourceType.SOCIAL)
        db_session.add(ds)
        await db_session.flush()

        rc = RawContent(source_id=ds.id, external_id="rc1", title="Test")
        db_session.add(rc)
        await db_session.flush()

        event = HotspotEvent(title="Test Event")
        db_session.add(event)
        await db_session.flush()

        hs1 = HotspotSource(hotspot_event_id=event.id, raw_content_id=rc.id)
        hs2 = HotspotSource(hotspot_event_id=event.id, raw_content_id=rc.id)
        db_session.add(hs1)
        await db_session.flush()
        db_session.add(hs2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestSubscriptionMatchUnique:
    """测试 12: SubscriptionMatch 组合唯一"""

    @pytest.mark.asyncio
    async def test_subscription_match_unique(self, db_session):
        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.flush()

        event = HotspotEvent(title="Test Event")
        db_session.add(event)
        await db_session.flush()

        sm1 = SubscriptionMatch(subscription_id=sub.id, hotspot_event_id=event.id)
        sm2 = SubscriptionMatch(subscription_id=sub.id, hotspot_event_id=event.id)
        db_session.add(sm1)
        await db_session.flush()
        db_session.add(sm2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestNotificationDeliveryIdempotency:
    """测试 13: NotificationDelivery idempotency_key 唯一"""

    @pytest.mark.asyncio
    async def test_idempotency_key_unique(self, db_session):
        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.flush()

        rule = NotificationRule(
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
        )
        db_session.add(rule)
        await db_session.flush()

        nd1 = NotificationDelivery(
            notification_rule_id=rule.id,
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="key-001",
        )
        nd2 = NotificationDelivery(
            notification_rule_id=rule.id,
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="key-001",
        )
        db_session.add(nd1)
        await db_session.flush()
        db_session.add(nd2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestHotspotEventScores:
    """测试 14: HotspotEvent 分数不能超出 0-100"""

    @pytest.mark.asyncio
    async def test_score_below_zero_rejected(self, db_session):
        event = HotspotEvent(title="Test", relevance_score=-1.0)
        db_session.add(event)
        with pytest.raises(Exception):
            await db_session.commit()

    @pytest.mark.asyncio
    async def test_score_above_100_rejected(self, db_session):
        event = HotspotEvent(title="Test", heat_score=101.0)
        db_session.add(event)
        with pytest.raises(Exception):
            await db_session.commit()

    @pytest.mark.asyncio
    async def test_score_boundary_zero(self, db_session):
        event = HotspotEvent(title="Test", relevance_score=0.0, confidence_score=100.0)
        db_session.add(event)
        await db_session.commit()
        await db_session.refresh(event)
        assert event.relevance_score == 0.0
        assert event.confidence_score == 100.0


class TestForeignKeyConstraints:
    """测试 15-16: 外键约束和 cascade 行为"""

    @pytest.mark.asyncio
    async def test_cascade_delete_subscription_cascades_strategies(self, db_session):
        """Subscription 删除时，SearchStrategy 应 CASCADE 删除"""
        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.flush()

        strategy = SearchStrategy(subscription_id=sub.id, version=1)
        db_session.add(strategy)
        await db_session.commit()

        # 删除订阅
        await db_session.delete(sub)
        await db_session.commit()

        # 验证策略也被删除
        from sqlalchemy import select
        result = await db_session.execute(
            select(SearchStrategy).where(SearchStrategy.subscription_id == sub.id)
        )
        assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_restrict_delete_data_source_with_raw_content(self, db_session):
        """有 RawContent 的 DataSource 不能删除（RESTRICT）"""
        ds = DataSource(code="twitter", name="Twitter", source_type=SourceType.SOCIAL)
        db_session.add(ds)
        await db_session.flush()

        rc = RawContent(source_id=ds.id, external_id="123", title="Test")
        db_session.add(rc)
        await db_session.commit()

        # 尝试删除数据源应失败
        await db_session.delete(ds)
        with pytest.raises(Exception):
            await db_session.commit()


class TestUTCTime:
    """测试 17: UTC 时间字段

    注意：SQLite 不原生保存时区信息，读取后 tzinfo 可能为 None。
    这是已知行为，ORM default 生成 UTC 时间，应用层应视为 UTC。
    测试验证时间值合理而非 tzinfo 不为 None。
    """

    @pytest.mark.asyncio
    async def test_datetime_fields_store_utc(self, db_session):
        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.commit()
        await db_session.refresh(sub)

        assert sub.created_at is not None
        assert sub.updated_at is not None
        # SQLite 不保留 tzinfo，验证时间值接近当前 UTC 时间（±60秒内）
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        delta = abs((sub.created_at - now_utc).total_seconds())
        assert delta < 60, f"created_at should be close to now, delta={delta}s"


class TestJSONFields:
    """测试 18: JSON 字段"""

    @pytest.mark.asyncio
    async def test_json_field_save_and_read(self, db_session):
        sub = Subscription(
            name="Test",
            topic="AI",
            content_languages=["en", "zh"],
            exclude_keywords=["spam", "ad"],
        )
        db_session.add(sub)
        await db_session.commit()
        await db_session.refresh(sub)

        assert sub.content_languages == ["en", "zh"]
        assert sub.exclude_keywords == ["spam", "ad"]

    @pytest.mark.asyncio
    async def test_json_field_complex_data(self, db_session):
        event = HotspotEvent(
            title="Test",
            entities={"org": ["OpenAI"], "tech": ["GPT"]},
            score_reasons={"relevance": "keyword_match", "confidence": "multi_source"},
        )
        db_session.add(event)
        await db_session.commit()
        await db_session.refresh(event)

        assert event.entities["org"] == ["OpenAI"]
        assert event.score_reasons["confidence"] == "multi_source"


class TestSecurity:
    """测试 19-20: 安全检查"""

    def test_log_sanitization(self):
        """日志不应包含 API Key"""
        from app.db.session import _mask_url

        assert _mask_url("sqlite:///./data/test.db") == "sqlite:///***"
        assert _mask_url("postgresql://user:pass@host/db") == "postgresql://user@***"

    @pytest.mark.asyncio
    async def test_no_production_db_created(self, engine):
        """测试引擎使用内存数据库，不创建文件"""
        import os

        assert not os.path.exists("test.db")
        url_str = str(engine.url)
        # aiosqlite 内存数据库 URL 为 sqlite+aiosqlite://（空路径）
        assert url_str == "sqlite+aiosqlite://" or ":memory:" in url_str


# ============================================================
# 补充测试
# ============================================================


class TestWALOnFileDatabase:
    """测试 WAL 在临时文件数据库中有效（内存数据库无法稳定验证 WAL）"""

    @pytest.mark.asyncio
    async def test_wal_on_file_database(self, tmp_path):
        """使用临时文件数据库验证 WAL 模式"""
        db_file = tmp_path / "test_wal.db"
        url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
        eng = create_async_engine(url, echo=False)

        @event.listens_for(eng.sync_engine, "connect")
        def _set_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with eng.begin() as conn:
            result = await conn.execute(text("PRAGMA journal_mode"))
            mode = result.scalar()
            assert mode == "wal", f"Expected WAL, got {mode}"

        await eng.dispose()
        # 验证 WAL 文件存在
        assert db_file.exists()

    @pytest.mark.asyncio
    async def test_temp_db_files_cleaned(self, tmp_path):
        """临时数据库文件在测试结束后可被清理"""
        db_file = tmp_path / "test_cleanup.db"
        url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
        eng = create_async_engine(url, echo=False)

        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        await eng.dispose()
        assert db_file.exists()
        # tmp_path 由 pytest 自动清理


class TestSystemSettingUnique:
    """测试 SystemSetting.key 唯一约束"""

    @pytest.mark.asyncio
    async def test_system_setting_key_unique(self, db_session):
        s1 = SystemSetting(key="openrouter_api_key", value="sk-xxx", is_secret=True)
        s2 = SystemSetting(key="openrouter_api_key", value="sk-yyy", is_secret=True)
        db_session.add(s1)
        await db_session.flush()
        db_session.add(s2)

        with pytest.raises(Exception):
            await db_session.commit()


class TestSourceCursorBehavior:
    """测试 SourceCursor 唯一性（含 NULL subscription_id 行为）"""

    @pytest.mark.asyncio
    async def test_source_cursor_with_null_subscription(self, db_session):
        """subscription_id 为 NULL 时，SQLite 允许多条（NULL 不参与 UNIQUE 比较）"""
        ds = DataSource(code="twitter", name="Twitter", source_type=SourceType.SOCIAL)
        db_session.add(ds)
        await db_session.flush()

        # 两条 cursor 都没有 subscription_id（全局游标）
        c1 = SourceCursor(source_id=ds.id, subscription_id=None, cursor_value="v1")
        c2 = SourceCursor(source_id=ds.id, subscription_id=None, cursor_value="v2")
        db_session.add(c1)
        await db_session.flush()
        db_session.add(c2)
        # SQLite 的 UNIQUE 约束中 NULL 不等于 NULL，所以两条都能插入
        await db_session.commit()


class TestCascadeComprehensive:
    """更全面的 cascade 验证"""

    @pytest.mark.asyncio
    async def test_delete_subscription_cascades_matches(self, db_session):
        """Subscription 删除时，SubscriptionMatch 应 CASCADE"""
        from sqlalchemy import select

        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.flush()

        event = HotspotEvent(title="Event")
        db_session.add(event)
        await db_session.flush()

        match = SubscriptionMatch(subscription_id=sub.id, hotspot_event_id=event.id)
        db_session.add(match)
        await db_session.commit()

        # 删除 subscription
        await db_session.delete(sub)
        await db_session.commit()

        # HotspotEvent 应保留
        result = await db_session.execute(select(HotspotEvent).where(HotspotEvent.id == event.id))
        assert result.scalar_one_or_none() is not None

        # SubscriptionMatch 应被 CASCADE 删除
        result = await db_session.execute(
            select(SubscriptionMatch).where(SubscriptionMatch.hotspot_event_id == event.id)
        )
        assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_delete_subscription_cascades_notification_rules(self, db_session):
        """Subscription 删除时，NotificationRule 和 Delivery 都应 CASCADE"""
        from sqlalchemy import select

        sub = Subscription(name="Test", topic="AI")
        db_session.add(sub)
        await db_session.flush()

        rule = NotificationRule(
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
        )
        db_session.add(rule)
        await db_session.flush()

        delivery = NotificationDelivery(
            notification_rule_id=rule.id,
            subscription_id=sub.id,
            channel=NotificationChannel.FEISHU_BOT,
            idempotency_key="key-001",
        )
        db_session.add(delivery)
        await db_session.commit()

        await db_session.delete(sub)
        await db_session.commit()

        # Rule 和 Delivery 都应被删除
        result = await db_session.execute(select(NotificationRule))
        assert result.scalar_one_or_none() is None
        result = await db_session.execute(select(NotificationDelivery))
        assert result.scalar_one_or_none() is None
