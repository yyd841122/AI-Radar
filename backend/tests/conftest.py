"""AI Hot Radar - Test Configuration

Sets up fail-closed network isolation for all tests.
This fixture runs automatically for every test to ensure no real
HTTP requests or SMTP connections are made during testing.
"""

import pytest


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch):
    """Block all real network calls in tests.

    This fixture runs automatically for every test to ensure no real
    HTTP requests or SMTP connections are made during testing.
    Tests that use MockTransport with explicit transport parameter
    are allowed to pass through.
    """
    import smtplib
    import httpx

    # Store original classes
    OriginalAsyncClient = httpx.AsyncClient
    OriginalSyncClient = httpx.Client

    # Block httpx real requests - allow MockTransport
    class SafeAsyncClient(httpx.AsyncClient):
        """AsyncClient that blocks real network unless transport is provided."""

        def __init__(self, *args, **kwargs):
            # Check if transport is provided (test mock)
            has_transport = "transport" in kwargs or (
                args and hasattr(args[0], "__class__")
                and "transport" in str(type(args[0]).__init__.__code__.co_varnames)
            )
            # If no transport, we need to block. But we can't call super() without a real transport.
            # Instead, store a flag and handle in request()
            self._has_mock_transport = has_transport
            if not has_transport:
                # Use a null transport to prevent real network calls
                kwargs["transport"] = httpx.MockTransport(lambda req: httpx.Response(200, text=""))
            super().__init__(*args, **kwargs)

        async def request(self, *args, **kwargs):
            # If we have a real transport (not our mock), block it
            if not self._has_mock_transport:
                raise RuntimeError(
                    "Real network access is forbidden in tests. "
                    "Use mock clients or MockTransport instead."
                )
            return await super().request(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", SafeAsyncClient)

    # Block smtplib.SMTP
    class BlockedSMTP:
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                "Real SMTP access is forbidden in tests. "
                "Use mock clients instead."
            )
        def __enter__(self):
            raise RuntimeError("Real SMTP access is forbidden in tests.")
        def __exit__(self, *args):
            pass

    monkeypatch.setattr(smtplib, "SMTP", BlockedSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", BlockedSMTP)

    # Block synchronous httpx.Client - allow if transport provided
    class SafeSyncClient(httpx.Client):
        """SyncClient that blocks real network unless transport is provided."""

        def __init__(self, *args, **kwargs):
            has_transport = "transport" in kwargs
            self._has_mock_transport = has_transport
            if not has_transport:
                kwargs["transport"] = httpx.MockTransport(lambda req: httpx.Response(200, text=""))
            super().__init__(*args, **kwargs)

        def request(self, *args, **kwargs):
            if not self._has_mock_transport:
                raise RuntimeError(
                    "Real network access is forbidden in tests. "
                    "Use mock clients or MockTransport instead."
                )
            return super().request(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", SafeSyncClient)