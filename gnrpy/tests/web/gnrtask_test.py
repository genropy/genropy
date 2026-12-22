import asyncio
import json
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from multidict import MultiDict

sys.path.append(os.path.join(os.path.dirname(__file__), "..", ".."))

from webcommon import BaseGnrTest

from gnr.web import gnrtask_new as gnrtask

ROME = ZoneInfo("Europe/Rome")


def freeze_clocks(monkeypatch, instant_utc, zone=ROME):
    """Pin every clock the scheduler could read to the same instant: the local
    one, carrying the zone offset, and the UTC one.

    Only the clock is replaced, the wall clock fields are computed by the real
    conversion. A schedule entered as local wall clock time must match the
    local reading, whichever clock the implementation happens to read.
    """
    local_instant = instant_utc.astimezone(zone)

    class FrozenDatetime:
        @staticmethod
        def now(tz=None):
            return instant_utc.astimezone(tz) if tz else instant_utc

    monkeypatch.setattr(gnrtask, "localnow", lambda: local_instant, raising=False)
    monkeypatch.setattr(gnrtask, "datetime", FrozenDatetime)
    return local_instant


class _AsyncFixtureWrapper:
    def __init__(self, wrapped, loop):
        self._wrapped = wrapped
        self._loop = loop

    def run(self, coro):
        return self._loop.run_until_complete(coro)

    def __getattr__(self, item):
        return getattr(self._wrapped, item)

    def __setattr__(self, key, value):
        if key in {"_wrapped", "_loop"} or key.startswith("_"):
            super().__setattr__(key, value)
        else:
            setattr(self._wrapped, key, value)

    def __delattr__(self, key):
        if key.startswith("_"):
            super().__delattr__(key)
        else:
            delattr(self._wrapped, key)


@pytest.fixture
def scheduler(monkeypatch, tmp_path):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    class DummyQueryResult:
        def fetch(self):
            return []

        def output(self, data_format):
            return {}

    class DummyTable:
        def __init__(self, name):
            self.name = name
            self.inserted = []

        def insert(self, record):
            data = dict(record)
            data.setdefault("id", "exec-id")
            self.inserted.append(data)
            return data

        def query(self, *_, **__):
            return DummyQueryResult()

        @property
        def db(self):
            return self

        def commit(self):
            pass

        def record(self, task_id):
            return DummyQueryResult()

        def update(self, data_dict, task_record):
            return []

    class DummyDB:
        def __init__(self):
            self.dbname = "dummydb"

        def table(self, name):
            return DummyTable(name)

    class DummyApp:
        def __init__(self, *_, **__):
            self.db = DummyDB()

    monkeypatch.setattr(gnrtask, "GnrApp", DummyApp)

    class DummySite:
        def __init__(self, *_, **__):
            self.dummyPage = types.SimpleNamespace()
            self.currentPage = None

    monkeypatch.setattr(gnrtask, "GnrWsgiSite", DummySite)

    scheduler = gnrtask.GnrTaskScheduler("gnrtest", host=None, port=None)
    scheduler.dump_file_name = str(tmp_path / "queue_dump.json")
    wrapper = _AsyncFixtureWrapper(scheduler, loop)

    yield wrapper

    asyncio.set_event_loop(None)
    loop.close()


@pytest.fixture
def worker(monkeypatch):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    class DummyTable:
        pass

    class DummyDB:
        def table(self, name):
            return DummyTable()

    class DummyApp:
        def __init__(self, *_, **__):
            self.db = DummyDB()

    monkeypatch.setattr(gnrtask, "GnrApp", DummyApp)

    class DummySite:
        def __init__(self, *_, **__):
            self.dummyPage = types.SimpleNamespace()
            self.currentPage = None

    monkeypatch.setattr(gnrtask, "GnrWsgiSite", DummySite)

    worker = gnrtask.GnrTaskWorker("gnrtest", queue_name="custom", processes=2)
    wrapper = _AsyncFixtureWrapper(worker, loop)

    yield wrapper

    asyncio.set_event_loop(None)
    loop.close()



class TestGnrTaskBasics(BaseGnrTest):
    def test_task_is_due_run_asap_returns_wildcard(self):
        task = gnrtask.GnrTask(
            name="t1",
            action="run",
            db="test",
            table_name="tbl",
            schedule={"run_asap": True},
        )
        result = task.is_due(timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc))
        assert result == "*"

    def test_task_is_due_frequency_respects_last_schedule(self):
        now = datetime(2024, 1, 1, 0, 30, tzinfo=timezone.utc)
        task = gnrtask.GnrTask(
            name="freq",
            action="run",
            db="test",
            table_name="tbl",
            schedule={"frequency": 10},
        )

        past_enough = now - timedelta(minutes=15)
        not_enough = now - timedelta(minutes=5)

        assert task.is_due(timestamp=now, last_scheduled_ts=past_enough) == "*"
        assert task.is_due(timestamp=now, last_scheduled_ts=not_enough) is False

    @pytest.mark.parametrize("offset", [timedelta(hours=5, minutes=30), timedelta(hours=-4)])
    def test_frequency_preserves_last_schedule_instant(self, offset):
        task = gnrtask.GnrTask(
            name="freq", action="run", db="test", table_name="tbl", schedule={"frequency": 10}
        )
        now = datetime(2024, 1, 1, 0, 5, tzinfo=timezone.utc)
        last = (now - timedelta(minutes=10)).astimezone(timezone(offset))

        assert task.is_due(timestamp=now, last_scheduled_ts=last) == "*"
        assert task.is_due(timestamp=now - timedelta(seconds=1), last_scheduled_ts=last) is False

    def test_frequency_treats_naive_last_schedule_as_utc(self):
        task = gnrtask.GnrTask(
            name="freq", action="run", db="test", table_name="tbl", schedule={"frequency": 10}
        )
        now = datetime(2024, 1, 1, 1, 10, tzinfo=ROME)
        assert task.is_due(timestamp=now, last_scheduled_ts=datetime(2024, 1, 1)) == "*"

    def test_task_is_due_frequency_counts_whole_days(self):
        """A frequency above a day was never reached, and one below it was
        missed in the first hours after each day boundary (#1571)."""
        now = datetime(2024, 1, 3, 0, 30, tzinfo=timezone.utc)
        task = gnrtask.GnrTask(
            name="freq",
            action="run",
            db="test",
            table_name="tbl",
            schedule={"frequency": 2880},
        )
        assert task.is_due(timestamp=now, last_scheduled_ts=now - timedelta(days=2, minutes=1)) == "*"
        assert task.is_due(timestamp=now, last_scheduled_ts=now - timedelta(days=1)) is False
        task.schedule = {"frequency": 10}
        assert task.is_due(timestamp=now, last_scheduled_ts=now - timedelta(days=1, minutes=1)) == "*"
        assert task.is_due(timestamp=now, last_scheduled_ts=now + timedelta(minutes=1)) is False
        task.schedule = {"frequency": 360}
        assert task.is_due(timestamp=now, last_scheduled_ts=now - timedelta(days=3, minutes=51)) == "*"

    def test_task_is_due_matches_calendar_schedule(self):
        ts = datetime(2024, 4, 1, 12, 15, tzinfo=timezone.utc)
        task = gnrtask.GnrTask(
            name="calendar",
            action="run",
            db="test",
            table_name="tbl",
            schedule={"month": "4", "day": "1", "hour": "12", "minute": "15"},
        )

        result = task.is_due(timestamp=ts)
        assert result == "2024-4-1-12-15"

    def test_task_is_due_does_not_run_before_configured_minute(self):
        ts = datetime(2024, 4, 1, 12, 5, tzinfo=timezone.utc)
        task = gnrtask.GnrTask(
            name="calendar",
            action="run",
            db="test",
            table_name="tbl",
            schedule={"month": "4", "day": "1", "hour": "12", "minute": "15"},
        )

        assert task.is_due(timestamp=ts) is False

    def _wallclock_task(self, **schedule):
        return gnrtask.GnrTask(
            name="wallclock",
            action="run",
            db="test",
            table_name="tbl",
            schedule=schedule,
        )

    def test_task_is_due_defaults_to_local_wall_clock(self, monkeypatch):
        """The schedule columns hold local wall clock time as entered by the
        user: with no explicit timestamp, is_due must compare them against the
        local now, not against UTC (issue #975)."""
        # 07:00 UTC is 09:00 in Rome (summer time)
        freeze_clocks(monkeypatch, datetime(2024, 6, 15, 7, 0, tzinfo=timezone.utc))
        task = self._wallclock_task(month="6", day="15", hour="9", minute="0")

        assert task.is_due() == "2024-6-15-9-0"

    def test_task_is_due_not_before_local_schedule(self, monkeypatch):
        # 05:00 UTC is 07:00 in Rome: a task set for 09:00 must not run yet
        freeze_clocks(monkeypatch, datetime(2024, 6, 15, 5, 0, tzinfo=timezone.utc))
        task = self._wallclock_task(month="6", day="15", hour="9", minute="0")

        assert task.is_due() is False

    def test_task_is_due_local_wall_clock_crosses_midnight(self, monkeypatch):
        # 22:30 UTC of the 15th is already 00:30 of the 16th in Rome: the whole
        # calendar key, not just the hour, has to follow the local wall clock
        freeze_clocks(monkeypatch, datetime(2024, 6, 15, 22, 30, tzinfo=timezone.utc))
        task = self._wallclock_task(month="6", day="16", hour="0", minute="30")

        assert task.is_due() == "2024-6-16-0-30"


class TestGnrTaskScheduler(BaseGnrTest):
    def test_dump_queue_to_disk_preserves_items(self, scheduler):
        item = {"queue_name": "general", "payload": {"task": 1}}

        async def runner():
            await scheduler.queues["general"].put(item)
            await scheduler.dump_queue_to_disk()

        scheduler.run(runner())

        assert scheduler.queues["general"].qsize() == 1
        dump_path = scheduler.dump_file_name
        with open(dump_path) as handle:
            assert json.load(handle) == [item]

    def test_load_queue_from_disk_restores_items(self, scheduler):
        item = {"queue_name": "custom", "payload": {"task": 2}}
        with open(scheduler.dump_file_name, "w") as handle:
            json.dump([item], handle)

        async def runner():
            await scheduler.load_queue_from_disk()
            restored_item = await asyncio.wait_for(scheduler.queues["custom"].get(), timeout=1)
            return restored_item, scheduler.queues["custom"].empty()

        restored, empty = scheduler.run(runner())

        assert scheduler.queues["custom"].qsize() == 0
        assert restored == item
        assert empty
        assert not os.path.exists(scheduler.dump_file_name)

    def test_worker_alive_tracks_workers(self, scheduler, monkeypatch):
        base_time = datetime(2024, 1, 1, tzinfo=timezone.utc)

        class DummyDateTime:
            def __init__(self):
                self.calls = 0

            def now(self, tz=None):
                self.calls += 1
                return base_time + timedelta(seconds=self.calls)

        monkeypatch.setattr(gnrtask, "datetime", DummyDateTime())

        scheduler.worker_alive("worker-1", "general")
        first_seen = scheduler.workers["worker-1"]["lastseen"]
        assert scheduler.workers["worker-1"]["queue_name"] == "general"
        assert scheduler.workers["worker-1"]["worked_tasks"] == 0

        scheduler.worker_alive("worker-1", "general")
        second_seen = scheduler.workers["worker-1"]["lastseen"]
        assert second_seen > first_seen

    def test_empty_queue_replaces_queue_instance(self, scheduler):
        async def runner():
            await scheduler.queues["custom"].put({"value": 1})
            await scheduler.empty_queue("custom")

        original_queue = scheduler.queues["custom"]
        scheduler.run(runner())
        new_queue = scheduler.queues["custom"]

        assert new_queue is not original_queue
        assert new_queue.qsize() == 0

    def test_put_task_in_queue_enqueues_and_records_execution(self, scheduler):
        task = gnrtask.GnrTask(
            name="qtask",
            action="run",
            db="test",
            table_name="tbl",
            schedule={},
            task_id="task1",
        )
        scheduler.tasks["task1"] = [task, None]

        async def runner():
            await scheduler.put_task_in_queue("task1", task)

        scheduler.run(runner())

        assert scheduler.tasks["task1"][1].tzinfo is timezone.utc
        assert scheduler.exectbl.inserted, "Execution table should record insert"
        exec_record = scheduler.exectbl.inserted[-1]
        assert exec_record["task_id"] == "task1"
        assert scheduler.queues["general"].qsize() == 1
        queued = scheduler.queues["general"].get_nowait()
        assert queued["payload"]["name"] == "qtask"
        assert queued["run_id"] == exec_record["id"]

    def test_load_configuration_populates_tasks(self, scheduler, monkeypatch):
        records = [
            {
                "id": "task1",
                "task_name": "Loaded Task",
                "table_name": "tbl",
                "command": "do_stuff",
                "saved_query_code": "code1",
                "parameters": {"foo": "bar"},
                "last_scheduled_ts": None,
                "run_asap": None,
                "month": None,
                "day": None,
                "hour": None,
                "minute": None,
                "frequency": 5,
            }
        ]

        class CustomQueryResult:
            def fetch(self_inner):
                return records

        class CustomTaskTable:
            def query(self_inner, *_, **__):
                return CustomQueryResult()

        scheduler.tasktbl = CustomTaskTable()

        scheduler.run(scheduler.load_configuration())

        assert "task1" in scheduler.tasks
        loaded_task, last_ts = scheduler.tasks["task1"]
        assert isinstance(loaded_task, gnrtask.GnrTask)
        assert loaded_task.name == "Loaded Task"
        assert loaded_task.schedule["frequency"] == 5
        assert last_ts is None

    def test_retry_monitor_requeues_and_increments_retry(self, scheduler, monkeypatch):
        task = {"queue_name": "general", "task_id": "task1", "run_id": "run1"}
        sent_time = datetime(2024, 1, 1, tzinfo=timezone.utc)
        scheduler.pending_ack["run1"] = (task, sent_time, 0, None)

        async def fake_sleep(_):
            raise asyncio.CancelledError

        monkeypatch.setattr(gnrtask.asyncio, "sleep", fake_sleep)

        with pytest.raises(asyncio.CancelledError):
            scheduler.run(scheduler.retry_monitor())

        assert scheduler.queues["general"].qsize() == 1
        requeued = scheduler.queues["general"].get_nowait()
        assert requeued["run_id"] == "run1"
        assert scheduler.pending_ack["run1"][2] == 1

    def test_retry_monitor_marks_failed_after_limit(self, scheduler, monkeypatch):
        task = {"queue_name": "general", "task_id": "task1", "run_id": "run-limit"}
        sent_time = datetime(2024, 1, 1, tzinfo=timezone.utc)
        scheduler.pending_ack["run-limit"] = (task, sent_time, gnrtask.RETRY_LIMIT, None)

        async def fake_sleep(_):
            raise asyncio.CancelledError

        monkeypatch.setattr(gnrtask.asyncio, "sleep", fake_sleep)

        with pytest.raises(asyncio.CancelledError):
            scheduler.run(scheduler.retry_monitor())

        assert "run-limit" not in scheduler.pending_ack
        assert scheduler.failed_tasks[-1]["run_id"] == "run-limit"

    def _run_retry_monitor_once(self, scheduler, monkeypatch):
        async def fake_sleep(_):
            raise asyncio.CancelledError

        monkeypatch.setattr(gnrtask.asyncio, "sleep", fake_sleep)
        with pytest.raises(asyncio.CancelledError):
            scheduler.run(scheduler.retry_monitor())

    def _alive_worker(self, scheduler, now, inflight=None):
        scheduler.workers["workerA"] = {"lastseen": now, "worked_tasks": 1, "queue_name": "general"}
        if inflight is not None:
            scheduler.workers["workerA"]["inflight"] = inflight

    def test_retry_monitor_requeues_run_missing_from_inflight_report(self, scheduler, monkeypatch):
        now = datetime.now(timezone.utc)
        sent_time = now - timedelta(seconds=gnrtask.ACK_TIMEOUT * 10)
        task = {"queue_name": "general", "task_id": "task1", "run_id": "lost"}
        scheduler.pending_ack["lost"] = (task, sent_time, 0, "workerA")
        self._alive_worker(scheduler, now, inflight=(set(), now))

        self._run_retry_monitor_once(scheduler, monkeypatch)

        assert scheduler.queues["general"].get_nowait()["run_id"] == "lost"
        assert scheduler.pending_ack["lost"][2] == 1

    def test_retry_monitor_keeps_run_listed_as_inflight(self, scheduler, monkeypatch):
        now = datetime.now(timezone.utc)
        sent_time = now - timedelta(hours=2)
        task = {"queue_name": "general", "task_id": "task1", "run_id": "long"}
        scheduler.pending_ack["long"] = (task, sent_time, 0, "workerA")
        self._alive_worker(scheduler, now, inflight=({"long"}, now))

        self._run_retry_monitor_once(scheduler, monkeypatch)

        assert scheduler.queues["general"].empty()
        assert scheduler.pending_ack["long"] == (task, sent_time, 0, "workerA")

    def test_retry_monitor_waits_for_a_report_after_the_grace(self, scheduler, monkeypatch):
        now = datetime.now(timezone.utc)
        reported = now - timedelta(seconds=1)
        task = {"queue_name": "general", "task_id": "task1", "run_id": "fresh"}
        scheduler.pending_ack["fresh"] = (task, now - timedelta(seconds=2), 0, "workerA")
        task_late = {"queue_name": "general", "task_id": "task2", "run_id": "late"}
        scheduler.pending_ack["late"] = (task_late, now, 0, "workerA")
        self._alive_worker(scheduler, now, inflight=(set(), reported))

        self._run_retry_monitor_once(scheduler, monkeypatch)

        assert scheduler.queues["general"].empty()
        assert scheduler.pending_ack["fresh"][2] == 0
        assert scheduler.pending_ack["late"][2] == 0

    def test_retry_monitor_keeps_run_of_worker_without_inflight_report(self, scheduler, monkeypatch):
        now = datetime.now(timezone.utc)
        sent_time = now - timedelta(hours=2)
        task = {"queue_name": "general", "task_id": "task1", "run_id": "legacy"}
        scheduler.pending_ack["legacy"] = (task, sent_time, 0, "workerA")
        self._alive_worker(scheduler, now)

        self._run_retry_monitor_once(scheduler, monkeypatch)

        assert scheduler.queues["general"].empty()
        assert scheduler.pending_ack["legacy"][2] == 0

    def test_api_worker_alive_stores_inflight_only_with_marker(self, scheduler):
        def alive(**query):
            request = types.SimpleNamespace(query=MultiDict(query))
            return scheduler.run(scheduler.api_worker_alive(request))

        alive(worker_id="legacy", queue_name="general", run_id="r0")
        assert "inflight" not in scheduler.workers["legacy"]

        request = types.SimpleNamespace(query=MultiDict([("worker_id", "workerA"), ("queue_name", "general"),
                                                         ("inflight", "1"), ("run_id", "r1"), ("run_id", "r2")]))
        scheduler.run(scheduler.api_worker_alive(request))
        inflight, reported = scheduler.workers["workerA"]["inflight"]
        assert inflight == {"r1", "r2"}
        assert reported >= scheduler.workers["workerA"]["lastseen"]

        alive(worker_id="workerA", queue_name="general", inflight="1")
        assert scheduler.workers["workerA"]["inflight"][0] == set()

    def test_next_task_returns_task_and_tracks_worker(self, scheduler):
        item = {"run_id": "runX", "task_id": "taskX", "queue_name": "general"}

        async def runner():
            await scheduler.queues["general"].put(item)
            request = types.SimpleNamespace(query={"worker_id": "workerA", "queue_name": "general"})
            response = await scheduler.next_task(request)
            return response

        response = scheduler.run(runner())
        assert scheduler.workers["workerA"]["worked_tasks"] == 1
        assert "runX" in scheduler.pending_ack
        payload = json.loads(response.text)
        assert payload["run_id"] == "runX"

    def test_next_task_on_empty_queue_returns_204_and_leaves_no_waiter(self, scheduler, monkeypatch):
        monkeypatch.setattr(gnrtask, "NEXT_TASK_TIMEOUT", 0.05)
        request = types.SimpleNamespace(query={"worker_id": "workerA", "queue_name": "general"})

        async def runner():
            loop = asyncio.get_running_loop()
            started = loop.time()
            response = await scheduler.next_task(request)
            return response, loop.time() - started

        response, elapsed = scheduler.run(runner())
        assert response.status == 204
        assert elapsed < 1
        assert not scheduler.queues["general"]._getters
        assert scheduler.pending_ack == {}
        assert scheduler.workers["workerA"]["worked_tasks"] == 0

    def test_next_task_after_timeout_delivers_later_task(self, scheduler, monkeypatch):
        monkeypatch.setattr(gnrtask, "NEXT_TASK_TIMEOUT", 0.05)
        item = {"run_id": "runY", "task_id": "taskY", "queue_name": "general"}
        request = types.SimpleNamespace(query={"worker_id": "workerA", "queue_name": "general"})

        async def runner():
            first = await scheduler.next_task(request)
            await scheduler.queues["general"].put(item)
            second = await scheduler.next_task(request)
            return first, second

        first, second = scheduler.run(runner())
        assert first.status == 204
        assert json.loads(second.text)["run_id"] == "runY"
        assert scheduler.pending_ack["runY"][3] == "workerA"
        assert scheduler.workers["workerA"]["worked_tasks"] == 1
        assert scheduler.queues["general"].empty()

    def test_next_task_without_worker_id_returns_none(self, scheduler):
        request = types.SimpleNamespace(query={})

        async def runner():
            return await scheduler.next_task(request)

        response = scheduler.run(runner())
        assert response is None

    def test_acknowledge_known_task(self, scheduler, monkeypatch):
        called = {}

        async def fake_complete(task_id, run_id):
            called["task_id"] = task_id

        scheduler.pending_ack["run1"] = ({"task_id": "task1"}, datetime.now(timezone.utc), 0, None)
        monkeypatch.setattr(scheduler, "complete_task", fake_complete)

        class DummyRequest:
            async def json(self):
                return {"run_id": "run1"}

        response = scheduler.run(scheduler.acknowledge(DummyRequest()))
        assert json.loads(response.text) == {"status": "acknowledged"}
        assert "run1" not in scheduler.pending_ack
        assert called["task_id"] == "task1"

    def test_acknowledge_unknown_task(self, scheduler):
        class DummyRequest:
            async def json(self):
                return {"run_id": "unknown"}

        response = scheduler.run(scheduler.acknowledge(DummyRequest()))
        assert response.status == 400
        assert json.loads(response.text)["status"] == "unknown task"

    def test_schedule_single_execution_creates_manual_task(self, scheduler, monkeypatch):
        task_def = {
            "task_name": "manual",
            "action": "run",
            "table": "tbl",
            "parameters": {"x": 1},
            "worker_code": "custom",
            "domain": "domain",
        }

        original_cls = gnrtask.GnrTask

        class PatchedGnrTask(original_cls):
            def __init__(self, *args, **kwargs):
                if "table" in kwargs:
                    kwargs["table_name"] = kwargs.pop("table")
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(gnrtask, "GnrTask", PatchedGnrTask)

        async def runner():
            return await scheduler.schedule_single_execution(task_def)

        result = scheduler.run(runner())
        assert result == "ok"
        assert scheduler.tasks[None][0].name == "manual"
        assert scheduler.queues["custom"].qsize() == 1

    def test_start_service_initializes_scheduler(self, scheduler, monkeypatch):
        calls = []

        async def fake_load_config(triggered=False):
            calls.append(("load_config", triggered))

        async def fake_load_queue():
            calls.append(("load_queue", None))

        async def fake_schedule_loop():
            return "schedule-loop"

        async def fake_retry_monitor():
            return "retry-monitor"

        created_task_names = []

        def fake_create_task(coro):
            created_task_names.append(coro.cr_code.co_name)
            coro.close()
            return types.SimpleNamespace(cancel=lambda: None)

        monkeypatch.setattr(scheduler, "load_configuration", fake_load_config)
        monkeypatch.setattr(scheduler, "load_queue_from_disk", fake_load_queue)
        monkeypatch.setattr(scheduler, "schedule_loop", fake_schedule_loop)
        monkeypatch.setattr(scheduler, "retry_monitor", fake_retry_monitor)
        monkeypatch.setattr(gnrtask.asyncio, "create_task", fake_create_task)

        scheduler.run(scheduler.start_service())

        assert ("load_config", False) in calls
        assert ("load_queue", None) in calls
        assert len(created_task_names) == 2
        assert set(created_task_names) == {"fake_schedule_loop", "fake_retry_monitor"}

    def test_shutdown_scheduler_dumps_queue(self, scheduler, monkeypatch):
        calls = []

        async def fake_dump():
            calls.append("dumped")

        monkeypatch.setattr(scheduler, "dump_queue_to_disk", fake_dump)
        scheduler.run(scheduler.shutdown_scheduler())
        assert calls == ["dumped"]


class TestSchedulerClient(BaseGnrTest):
    def test_scheduler_client_routes_calls(self, monkeypatch):
        calls = []

        class DummyResponse:
            def __init__(self, data=None, ok=True, reason="OK"):
                self._data = data
                self.ok = ok
                self.reason = reason

            def json(self):
                return self._data

        def fake_get(url, params=None):
            calls.append((url, params))
            return DummyResponse(data={"status": "ok"})

        monkeypatch.setattr(gnrtask.requests, "get", fake_get)
        client = gnrtask.GnrTaskSchedulerClient(url="http://scheduler")

        client.stop_run("run1")
        client.execute("tbl", "act", {"a": 1}, user="usr", domain="dom", worker_code="w", attime="later")
        client.update_task({"id": 1})
        client.reload()
        status = client.status()
        client.empty_queue("general")
        client.gen_fake(3)

        assert status == {"status": "ok"}
        expected_uris = [
            "http://scheduler/stop_run",
            "http://scheduler/execute",
            "http://scheduler/update_task",
            "http://scheduler/reload",
            "http://scheduler/status",
            "http://scheduler/empty_queue",
            "http://scheduler/gen_fake",
        ]
        assert [uri for uri, _ in calls] == expected_uris
        execute_params = calls[1][1]
        assert execute_params["worker_code"] is None
        assert execute_params["attime"] is None

    def test_scheduler_client_raises_on_http_error(self, monkeypatch):
        class DummyResponse:
            ok = False
            reason = "boom"

        def fake_get(url, params=None):
            return DummyResponse()

        monkeypatch.setattr(gnrtask.requests, "get", fake_get)
        client = gnrtask.GnrTaskSchedulerClient(url="http://scheduler")

        with pytest.raises(Exception):
            client.empty_queue("general")


class TestGnrTaskWorker(BaseGnrTest):
    def test_worker_notify_alive_success(self, worker, monkeypatch):
        calls = []

        class DummyResponse:
            status_code = 200

        class DummySession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def get(self, url, params=None, timeout=None):
                calls.append((url, params, timeout))
                return DummyResponse()

        monkeypatch.setattr(gnrtask.requests, "Session", lambda: DummySession())
        worker._notify_alive([])

        assert len(calls) == 1
        url, params, timeout = calls[0]
        assert url.endswith("/alive")
        assert params["worker_id"] == worker.worker_id
        assert params["queue_name"] == worker.queue_name
        assert timeout == gnrtask.NOTIFY_ALIVE_INTERVAL * 2

    def test_worker_notify_alive_reports_inflight_runs(self, worker, monkeypatch):
        calls = []

        class DummyResponse:
            status_code = 200

        class DummySession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def get(self, url, params=None, timeout=None):
                calls.append(params)
                worker.stop_evt.set()
                return DummyResponse()

        monkeypatch.setattr(gnrtask.requests, "Session", lambda: DummySession())
        monkeypatch.setattr(gnrtask, "NOTIFY_ALIVE_INTERVAL", 0)
        worker.run(worker.worker_alive())
        worker.stop_evt.clear()
        worker.inflight.update({"r1", "r2"})
        worker.run(worker.worker_alive())

        assert calls[0]["inflight"] == 1
        assert calls[0]["run_id"] == []
        assert calls[1]["inflight"] == 1
        assert sorted(calls[1]["run_id"]) == ["r1", "r2"]

    def test_worker_poll_and_executor_track_inflight(self, worker, monkeypatch):
        task = {"run_id": "r1", "task_id": "t1", "queue_name": "custom"}
        seen = {}

        class DummyResponse:
            status = 200

            async def json(self):
                return task

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class DummySession:
            def __init__(self, *_, **__):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, *_, **__):
                worker.stop_evt.set()
                return DummyResponse()

        def fake_execute(sitename, executed):
            seen["inflight"] = set(worker.inflight)
            worker.stop_evt.set()

        monkeypatch.setattr(gnrtask.aiohttp, "ClientSession", DummySession)
        monkeypatch.setattr(gnrtask, "execute_task", fake_execute)

        async def runner():
            worker.loop = asyncio.get_running_loop()
            await worker.poll()
            polled = set(worker.inflight)
            worker.stop_evt.clear()
            await worker.executor("e1")
            return polled

        polled = worker.run(runner())

        assert polled == {"r1"}
        assert seen["inflight"] == {"r1"}
        assert worker.inflight == set()

    def test_worker_notify_alive_failure(self, worker, monkeypatch, caplog):
        caplog.set_level("ERROR")

        class BrokenSession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def get(self, url, params=None, timeout=None):
                raise RuntimeError("boom")

        monkeypatch.setattr(gnrtask.requests, "Session", lambda: BrokenSession())
        worker._notify_alive([])
        assert any("Notify alive error" in rec.message for rec in caplog.records)

    def test_worker_say_goodbye_success(self, worker, monkeypatch):
        class DummyResponse:
            def __init__(self, status):
                self.status = status

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class DummySession:
            def __init__(self, *_, **__):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, *_, **__):
                return DummyResponse(200)

        monkeypatch.setattr(gnrtask.aiohttp, "ClientSession", DummySession)
        assert worker.run(worker.say_goodbye()) is True

    def test_worker_say_goodbye_failure(self, worker, monkeypatch):
        class DummyResponse:
            def __init__(self, status):
                self.status = status

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class DummySession:
            def __init__(self, *_, **__):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, *_, **__):
                return DummyResponse(500)

        monkeypatch.setattr(gnrtask.aiohttp, "ClientSession", DummySession)
        assert worker.run(worker.say_goodbye()) is False

    def test_worker_say_goodbye_exception(self, worker, monkeypatch, caplog):
        caplog.set_level("ERROR")

        class DummySession:
            def __init__(self, *_, **__):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            def get(self, *_, **__):
                raise RuntimeError("boom")

        monkeypatch.setattr(gnrtask.aiohttp, "ClientSession", DummySession)
        assert worker.run(worker.say_goodbye()) is False
        assert any("Unable to leave scheduler" in rec.message for rec in caplog.records)

    def test_worker_shutdown_worker_stops_consumers(self, worker, monkeypatch):
        shutdown_called = {}

        class DummyPool:
            def shutdown(self, wait=True, cancel_futures=False):
                shutdown_called["args"] = (wait, cancel_futures)

        worker.process_pool = DummyPool()

        async def fake_say_goodbye():
            fake_say_goodbye.called = True
            return True

        fake_say_goodbye.called = False
        monkeypatch.setattr(worker, "say_goodbye", fake_say_goodbye)

        async def consumer():
            while True:
                item = await worker.tasks_q.get()
                worker.tasks_q.task_done()
                if item is None:
                    break


        async def runner():
            consumers = [asyncio.create_task(consumer()) for _ in range(worker.processes)]
            alive_task = asyncio.create_task(asyncio.sleep(60))
            await worker.shutdown_worker(consumers, alive_task)
            return consumers, alive_task

        consumers, alive_task = worker.run(runner())

        assert worker.stop_evt.is_set()
        assert worker.tasks_q.empty()
        assert fake_say_goodbye.called is True
        assert shutdown_called["args"] == (True, False)
        assert all(task.done() for task in consumers)
        assert alive_task.cancelled()


@pytest.mark.parametrize("worker_id,expected", [
    ("gnrworker-localhost-1234", ("localhost", "1234")),
    ("gnrworker-s-gnr-adm.example.com-1234", ("s-gnr-adm.example.com", "1234")),
    ("gnrworker-my-host-1234", ("my-host", "1234")),
    ("myworker", ("myworker", "")),
    ("my-custom-worker", ("my-custom-worker", "")),
    ("gnrworker-host-notapid", ("gnrworker-host-notapid", "")),
    ("gnrworker-1234", ("gnrworker-1234", "")),
])
def test_parse_worker_id(worker_id, expected):
    assert gnrtask.parse_worker_id(worker_id) == expected


def test_parse_worker_id_roundtrip():
    worker_id = gnrtask.build_worker_id("s-gnr-adm.example.com", 4321)
    assert worker_id == "gnrworker-s-gnr-adm.example.com-4321"
    assert gnrtask.parse_worker_id(worker_id) == ("s-gnr-adm.example.com", "4321")
