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
        return None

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
