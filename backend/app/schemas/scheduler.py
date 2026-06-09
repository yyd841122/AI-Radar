"""AI Hot Radar - Scheduler API Schemas"""


class SchedulerStatusResponse:
    """调度器状态响应。"""

    def __init__(
        self,
        running: bool,
        job_count: int,
        jobs: list[dict],
    ):
        self.running = running
        self.job_count = job_count
        self.jobs = jobs


class SubscriptionScheduleResponse:
    """订阅调度状态响应。"""

    def __init__(
        self,
        job_id: str | None,
        subscription_id: str,
        registered: bool,
        next_run_time: str | None,
        frequency: str,
    ):
        self.job_id = job_id
        self.subscription_id = subscription_id
        self.registered = registered
        self.next_run_time = next_run_time
        self.frequency = frequency
