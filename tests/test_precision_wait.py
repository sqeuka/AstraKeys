from __future__ import annotations

import ctypes

from astrakeys_platform.precision_wait import PrecisionWaiter


class FakeKernel32:
    def __init__(self):
        self.created = []
        self.waits = []
        self.closed = []

    def CreateWaitableTimerExW(self, name, timer_name, flags, access):
        self.created.append((name, timer_name, flags, access))
        return 123

    def SetWaitableTimer(self, handle, due_time, period, routine, argument, resume):
        value = ctypes.cast(
            due_time, ctypes.POINTER(ctypes.c_longlong)
        ).contents.value
        self.waits.append((handle, value, period, resume))
        return True

    def WaitForSingleObject(self, handle, timeout):
        self.waits.append((handle, timeout))
        return 0

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return True


def test_windows_waiter_uses_high_resolution_relative_timer():
    api = FakeKernel32()
    waiter = PrecisionWaiter(platform_name="Windows", kernel32=api)

    assert waiter.high_resolution_available
    waiter.wait(0.005)
    waiter.close()

    assert api.created[0][2] == 0x2
    assert api.waits[0][0] == 123
    assert api.waits[0][1] == -50_000
    assert api.closed == [123]
    assert not waiter.high_resolution_available


def test_non_windows_waiter_uses_monotonic_sleep_fallback(monkeypatch):
    sleeps = []
    monkeypatch.setattr(
        "astrakeys_platform.precision_wait.time.sleep",
        lambda seconds: sleeps.append(seconds),
    )

    waiter = PrecisionWaiter(platform_name="Linux")
    assert waiter.high_resolution_available is False
    waiter.wait(0.012)
    waiter.close()

    assert sleeps == [0.012]


class StandardTimerFallbackKernel32(FakeKernel32):
    def __init__(self):
        super().__init__()
        self.standard_created = []

    def CreateWaitableTimerExW(self, name, timer_name, flags, access):
        self.created.append((name, timer_name, flags, access))

    def CreateWaitableTimerW(self, name, manual_reset, timer_name):
        self.standard_created.append((name, manual_reset, timer_name))
        return 456


def test_windows_waiter_falls_back_to_standard_waitable_timer():
    api = StandardTimerFallbackKernel32()
    waiter = PrecisionWaiter(platform_name="Windows", kernel32=api)

    assert waiter.high_resolution_available is False
    assert waiter.waitable_timer_available is True
    waiter.wait(0.005)
    waiter.close()

    assert api.created[0][2] == 0x2
    assert api.standard_created == [(None, False, None)]
    assert api.waits[0][0] == 456
    assert api.closed == [456]


def test_wait_until_uses_short_slices_and_reaches_deadline(monkeypatch):
    clock = [0.0]
    waits = []

    def monotonic_now():
        current = clock[0]
        clock[0] += 0.0001
        return current

    class SimulatedWaiter(PrecisionWaiter):
        def wait(self, seconds):
            waits.append(seconds)
            clock[0] += seconds

    monkeypatch.setattr(
        "astrakeys_platform.precision_wait.time.perf_counter",
        monotonic_now,
    )
    waiter = SimulatedWaiter(platform_name="Linux")
    monkeypatch.setattr(
        "astrakeys_platform.precision_wait._native_spin_wait_ns",
        lambda _duration_ns: False,
    )

    assert waiter.wait_until(0.012)
    assert waits
    assert max(waits) <= 0.005
    assert clock[0] >= 0.012


def test_wait_until_checks_cancellation_between_short_waits(monkeypatch):
    clock = [0.0]
    waits = []
    cancel_checks = []

    def monotonic_now():
        current = clock[0]
        clock[0] += 0.0001
        return current

    class SimulatedWaiter(PrecisionWaiter):
        def wait(self, seconds):
            waits.append(seconds)
            clock[0] += seconds

    def cancelled():
        cancel_checks.append(True)
        return len(cancel_checks) >= 2

    monkeypatch.setattr(
        "astrakeys_platform.precision_wait.time.perf_counter",
        monotonic_now,
    )
    waiter = SimulatedWaiter(platform_name="Linux")
    monkeypatch.setattr(
        "astrakeys_platform.precision_wait._native_spin_wait_ns",
        lambda _duration_ns: False,
    )

    assert waiter.wait_until(1.0, cancel_fn=cancelled) is False
    assert waits == [0.005]
    assert len(cancel_checks) == 2


def test_wait_until_rejects_non_finite_deadlines():
    waiter = PrecisionWaiter(platform_name="Linux")

    assert waiter.wait_until(float("inf")) is False
    assert waiter.wait_until(float("nan")) is False

def test_wait_until_uses_native_spin_for_the_final_short_window(monkeypatch):
    clock = [0.0]
    waits = []

    def monotonic_now():
        return clock[0]

    def native_spin(duration_ns):
        waits.append(duration_ns)
        clock[0] += duration_ns / 1_000_000_000
        return True

    monkeypatch.setattr(
        "astrakeys_platform.precision_wait.time.perf_counter",
        monotonic_now,
    )
    monkeypatch.setattr(
        "astrakeys_platform.precision_wait._native_spin_wait_ns",
        native_spin,
    )

    waiter = PrecisionWaiter(platform_name="Linux")

    assert waiter.wait_until(0.0004) is True
    assert len(waits) == 1
    assert waits[0] == 400_000


def test_waiter_retains_native_handle_when_close_handle_fails_and_retries():
    class CloseFailsOnceKernel32(FakeKernel32):
        def __init__(self):
            super().__init__()
            self.close_calls = 0

        def CloseHandle(self, handle):
            self.close_calls += 1
            if self.close_calls == 1:
                return False
            self.closed.append(handle)
            return True

    api = CloseFailsOnceKernel32()
    waiter = PrecisionWaiter(platform_name="Windows", kernel32=api)

    assert waiter.waitable_timer_available is True
    assert waiter.close() is False
    assert waiter.waitable_timer_available is True
    assert waiter.close() is True
    assert waiter.waitable_timer_available is False
    assert api.close_calls == 2
    assert api.closed == [123]


def test_waiter_close_is_idempotent_after_success():
    api = FakeKernel32()
    waiter = PrecisionWaiter(platform_name="Windows", kernel32=api)

    assert waiter.close() is True
    assert waiter.close() is True
    assert api.closed == [123]

