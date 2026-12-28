from threading import Event

from astrakeys_app.application_runtime import ApplicationRuntime


class FakeKeyboardBackend:
    listener_available = True

    def __init__(self):
        self.listener_stopped = Event()

    def stop_listening(self):
        self.listener_stopped.set()
        return True


class FakeKeyStateBackend:
    available = True


class FakeRuntimeHost:
    def __init__(self):
        self.keyboard_backend = FakeKeyboardBackend()
        self.key_state_backend = FakeKeyStateBackend()
        self.song_started = Event()
        self.listener_started = Event()
        self.watchdog_started = Event()
        self.playing = True
        self.freeze_note = True
        self.stop_playback_calls = 0
        self.release_calls = 0
        self.pedal_states = []
        self.resource_close_calls = 0
        self.resources_closed = Event()

    def close_runtime_resources(self):
        self.resource_close_calls += 1
        self.resources_closed.set()

    def play_song(self, *, stop_event=None):
        self.song_started.set()
        stop_event.wait(2)

    def listen_keys(self):
        self.listener_started.set()
        self.keyboard_backend.listener_stopped.wait(2)

    def _pedal_watchdog(self, stop_event=None):
        self.watchdog_started.set()
        stop_event.wait(2)

    def _set_pedal_state(self, is_down):
        self.pedal_states.append(is_down)

    def stop_playback(self):
        self.stop_playback_calls += 1

    def release_all(self):
        self.release_calls += 1


def test_application_runtime_owns_worker_start_and_shutdown():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host, join_timeout=1)

    assert runtime.start() is True
    assert runtime.start() is False
    assert host.song_started.wait(1)
    assert host.listener_started.wait(1)
    assert host.watchdog_started.wait(1)

    runtime.stop()

    assert runtime.stop_event.is_set()
    assert host.keyboard_backend.listener_stopped.is_set()
    assert host.playing is False
    assert host.freeze_note is False
    assert host.stop_playback_calls == 1
    assert host.release_calls == 1
    assert host.pedal_states == [False]
    assert all(not worker.is_alive() for worker in runtime.workers.values())
    assert runtime.start() is False


def test_application_runtime_can_stop_before_starting_workers():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host)

    runtime.stop()
    runtime.stop()

    assert runtime.stop_event.is_set()
    assert host.release_calls == 2
    assert runtime.start() is False


def test_application_runtime_rejects_negative_join_timeout():
    host = FakeRuntimeHost()

    try:
        ApplicationRuntime(host, join_timeout=-0.1)
    except ValueError as exc:
        assert "join_timeout" in str(exc)
    else:
        raise AssertionError("negative join timeout should be rejected")



def test_application_runtime_manages_transient_tasks_and_prevents_duplicates():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host, join_timeout=1)
    started = Event()
    release = Event()

    def task():
        started.set()
        release.wait(2)

    first = runtime.start_task("timed-playback", task)

    assert first is not None
    assert started.wait(1)
    assert runtime.start_task("timed-playback", lambda: None) is first

    release.set()
    assert runtime.stop_task("timed-playback", timeout=1) is True
    assert not first.is_alive()
    assert runtime.workers["timed-playback"] is first


def test_application_runtime_rejects_empty_or_non_callable_tasks():
    runtime = ApplicationRuntime(FakeRuntimeHost())

    try:
        runtime.start_task(" ", lambda: None)
    except ValueError:
        pass
    else:
        raise AssertionError("empty task names must be rejected")

    try:
        runtime.start_task("invalid", None)
    except TypeError:
        pass
    else:
        raise AssertionError("non-callable task targets must be rejected")


def test_application_runtime_does_not_start_tasks_after_shutdown():
    runtime = ApplicationRuntime(FakeRuntimeHost())
    runtime.stop()

    assert runtime.start_task("timed-playback", lambda: None) is None



def test_runtime_stop_can_retry_join_after_worker_exceeds_first_timeout():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    release = Event()

    def uncooperative_task():
        started.set()
        release.wait(2)

    worker = runtime.start_task("slow-cleanup", uncooperative_task)

    assert worker is not None
    assert started.wait(1)

    runtime.stop()

    assert worker.is_alive()
    assert host.release_calls == 1

    release.set()
    runtime.stop()

    assert not worker.is_alive()
    assert host.release_calls == 2


def test_runtime_closes_host_resources_only_after_all_workers_exit():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    release = Event()

    def slow_worker():
        started.set()
        release.wait(2)

    worker = runtime.start_task("slow-cleanup", slow_worker)
    assert worker is not None
    assert started.wait(1)

    runtime.stop()

    assert worker.is_alive()
    assert host.resource_close_calls == 0

    release.set()
    runtime.stop()
    runtime.stop()

    assert not worker.is_alive()
    assert host.resource_close_calls == 1


def test_runtime_releases_late_worker_output_before_closing_devices():
    class LateOutputHost(FakeRuntimeHost):
        def __init__(self):
            super().__init__()
            self.late_output_active = False
            self.closed_with_active_output = None

        def release_all(self):
            self.release_calls += 1
            if self.late_output_active:
                self.late_output_active = False
            return True

        def close_runtime_resources(self):
            self.resource_close_calls += 1
            self.closed_with_active_output = self.late_output_active
            self.resources_closed.set()

    host = LateOutputHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    allow_late_output = Event()

    def worker():
        started.set()
        allow_late_output.wait(2)
        host.late_output_active = True

    task = runtime.start_task("late-output", worker)
    assert task is not None
    assert started.wait(1)

    runtime.stop()
    assert task.is_alive()
    assert host.release_calls == 1
    assert host.resource_close_calls == 0

    # Simulate the worker emitting one final note after the first release.
    allow_late_output.set()
    assert host.resources_closed.wait(1)
    task.join(1)

    assert not task.is_alive()
    assert host.release_calls == 2
    assert host.late_output_active is False
    assert host.closed_with_active_output is False
    assert host.resource_close_calls == 1
    assert runtime.shutdown_complete is True


def test_runtime_does_not_close_devices_after_a_later_release_retry_fails():
    class IntermittentReleaseHost(FakeRuntimeHost):
        def __init__(self):
            super().__init__()
            self.release_results = [True, False, False, True]
            self.late_output_active = False
            self.closed_with_active_output = None

        def release_all(self):
            self.release_calls += 1
            result = self.release_results.pop(0)
            if result:
                self.late_output_active = False
            return result

        def close_runtime_resources(self):
            self.resource_close_calls += 1
            self.closed_with_active_output = self.late_output_active
            self.resources_closed.set()

    host = IntermittentReleaseHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    release = Event()

    def late_worker():
        started.set()
        release.wait(2)
        host.late_output_active = True

    worker = runtime.start_task("intermittent-late-output", late_worker)
    assert worker is not None
    assert started.wait(1)

    # The first release succeeds while the worker is still running.
    runtime.stop()
    assert worker.is_alive()
    assert host.release_calls == 1
    assert host.resource_close_calls == 0

    # The final worker release fails, so the previously successful release
    # must not leave shutdown marked ready.
    release.set()
    worker.join(1)
    assert not worker.is_alive()
    assert host.release_calls == 2
    assert host.resource_close_calls == 0
    assert host.late_output_active is True
    assert runtime.shutdown_complete is False

    # A subsequent retry also fails. Devices still must not be closed.
    runtime.stop()
    assert host.release_calls == 3
    assert host.resource_close_calls == 0
    assert host.late_output_active is True
    assert runtime.shutdown_complete is False

    # Only the next confirmed release permits final resource cleanup.
    runtime.stop()
    assert host.release_calls == 4
    assert host.resource_close_calls == 1
    assert host.late_output_active is False
    assert host.closed_with_active_output is False
    assert runtime.shutdown_complete is True


def test_runtime_auto_closes_resources_when_overdue_worker_eventually_exits():
    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    release = Event()

    def slow_worker():
        started.set()
        release.wait(2)

    worker = runtime.start_task("slow-cleanup", slow_worker)
    assert worker is not None
    assert started.wait(1)

    runtime.stop()
    assert worker.is_alive()
    assert host.resource_close_calls == 0

    # No second stop() is required: the last worker owns deferred cleanup.
    release.set()
    assert host.resources_closed.wait(1)
    worker.join(1)

    assert not worker.is_alive()
    assert host.resource_close_calls == 1
    assert host.release_calls == 2


def test_runtime_retries_failed_output_release_before_closing_devices():
    class RetryReleaseHost(FakeRuntimeHost):
        def release_all(self):
            self.release_calls += 1
            return self.release_calls > 1

    host = RetryReleaseHost()
    runtime = ApplicationRuntime(host, join_timeout=0.1)

    runtime.stop()

    assert host.release_calls == 1
    assert host.resource_close_calls == 0
    assert runtime.shutdown_complete is False

    runtime.stop()

    assert host.release_calls == 2
    assert host.resource_close_calls == 1
    assert runtime.shutdown_complete is True


def test_runtime_serializes_concurrent_stop_attempts():
    from threading import Lock, Thread

    host = FakeRuntimeHost()
    runtime = ApplicationRuntime(host)
    original_release = host.release_all
    calls = []
    release_lock = Lock()

    def tracked_release():
        with release_lock:
            calls.append("release")
        return original_release()

    host.release_all = tracked_release
    threads = [Thread(target=runtime.stop) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(1)

    assert all(not thread.is_alive() for thread in threads)
    assert calls == ["release", "release", "release"]
    assert runtime.shutdown_complete is True


def test_runtime_retries_resource_close_when_device_close_fails_once():
    class CloseFailsOnceHost(FakeRuntimeHost):
        def __init__(self):
            super().__init__()
            self.close_results = [False, True]

        def close_runtime_resources(self):
            self.resource_close_calls += 1
            return self.close_results.pop(0)

    host = CloseFailsOnceHost()
    runtime = ApplicationRuntime(host, join_timeout=0.1)

    runtime.stop()

    assert host.release_calls == 1
    assert host.resource_close_calls == 1
    assert runtime.shutdown_complete is False

    runtime.stop()

    assert host.release_calls == 2
    assert host.resource_close_calls == 2
    assert runtime.shutdown_complete is True


def test_runtime_auto_retries_resource_close_when_last_worker_finishes():
    class CloseFailsOnceHost(FakeRuntimeHost):
        def __init__(self):
            super().__init__()
            self.close_results = [False, True]

        def close_runtime_resources(self):
            self.resource_close_calls += 1
            result = self.close_results.pop(0)
            if result:
                self.resources_closed.set()
            return result

    host = CloseFailsOnceHost()
    runtime = ApplicationRuntime(host, join_timeout=0.01)
    started = Event()
    release = Event()

    def slow_worker():
        started.set()
        release.wait(2)

    worker = runtime.start_task("slow-device-user", slow_worker)
    assert worker is not None
    assert started.wait(1)

    runtime.stop()
    assert worker.is_alive()
    assert host.resource_close_calls == 0

    release.set()
    worker.join(1)

    assert not worker.is_alive()
    assert host.resource_close_calls == 1
    assert runtime.shutdown_complete is False

    # A subsequent close retry rechecks the device instead of assuming that
    # the first best-effort resource close succeeded.
    runtime.stop()
    assert host.resource_close_calls == 2
    assert runtime.shutdown_complete is True

