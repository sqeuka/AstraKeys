from __future__ import annotations

import pytest

from astrakeys_platform.single_instance import (
    ERROR_ALREADY_EXISTS,
    MUTEX_NAME,
    WindowsSingleInstanceGuard,
)


class FakeKernel32:
    def __init__(self, *, handle=101, last_error=0):
        self.handle = handle
        self.last_error = last_error
        self.calls = []

    def CreateMutexW(self, security, initial_owner, name):
        self.calls.append(("create", security, initial_owner, name))
        return self.handle

    def GetLastError(self):
        return self.last_error

    def ReleaseMutex(self, handle):
        self.calls.append(("release", handle))
        return True

    def CloseHandle(self, handle):
        self.calls.append(("close", handle))
        return True


def test_single_instance_guard_is_a_noop_off_windows():
    guard = WindowsSingleInstanceGuard(platform_name="Linux")

    assert guard.enabled is False
    assert guard.acquired is True
    guard.close()


def test_single_instance_guard_acquires_and_releases_the_named_mutex():
    kernel32 = FakeKernel32()
    guard = WindowsSingleInstanceGuard(
        kernel32=kernel32,
        last_error=kernel32.GetLastError,
        platform_name="nt",
    )

    assert guard.enabled is True
    assert guard.acquired is True
    assert kernel32.calls == [
        ("create", None, True, MUTEX_NAME),
    ]

    guard.close()

    assert kernel32.calls[-2:] == [
        ("release", 101),
        ("close", 101),
    ]


def test_single_instance_guard_rejects_an_existing_instance_and_closes_its_handle():
    kernel32 = FakeKernel32(last_error=ERROR_ALREADY_EXISTS)
    guard = WindowsSingleInstanceGuard(
        kernel32=kernel32,
        last_error=kernel32.GetLastError,
        platform_name="nt",
    )

    assert guard.acquired is False
    assert kernel32.calls == [
        ("create", None, True, MUTEX_NAME),
        ("close", 101),
    ]
    guard.close()
    assert len(kernel32.calls) == 2


def test_single_instance_guard_fails_closed_when_windows_cannot_create_mutex():
    kernel32 = FakeKernel32(handle=None, last_error=5)

    with pytest.raises(OSError):
        WindowsSingleInstanceGuard(
            kernel32=kernel32,
            last_error=kernel32.GetLastError,
            platform_name="nt",
        )
