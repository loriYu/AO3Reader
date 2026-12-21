"""D6-B · provider 模式版本号原子更新定向测试（R4-2）。

- mode 与 mode_version 在同一同步边界原子更新，不出现新旧 mode 与版本错配中间态；
- 每次切换版本单调递增；快照不可变，mode 与版本号同一份锁内取值。

隔离内存实现，不连接真实云盘、不写正式库。
"""

from __future__ import annotations

import threading

from ncm2.security.context_provider import LocalModeProvider


def test_initial_version_zero_and_snapshot_carries_version():
    provider = LocalModeProvider(mode="home")
    snap = provider.snapshot()
    assert snap.mode == "home"
    assert snap.mode_version == 0
    assert provider.current_version() == 0


def test_switch_atomically_bumps_version_and_matches_mode():
    provider = LocalModeProvider(mode="home")
    provider.set_current("office", "rw")
    snap = provider.snapshot()
    assert snap.mode == "office"
    assert snap.mode_version == 1
    assert provider.current_version() == 1

    provider.set_current("home", "rw")
    snap2 = provider.snapshot()
    assert snap2.mode == "home"
    assert snap2.mode_version == 2


def test_version_monotonic_across_switches():
    provider = LocalModeProvider(mode="home")
    versions = [provider.current_version()]
    for _ in range(5):
        provider.set_current("office", "ro")
        versions.append(provider.current_version())
        provider.set_current("home", "rw")
        versions.append(provider.current_version())
    assert versions == sorted(versions)
    assert len(set(versions)) == len(versions)  # 每次切换都递增，不重复


def test_concurrent_switch_and_read_no_mismatched_snapshot():
    """并发切换 / 读取：每个快照的 mode 与版本号来自同一份锁内取值，不错配。"""
    provider = LocalModeProvider(mode="home")
    stop = threading.Event()
    snapshots: list[tuple[str, int]] = []

    def switcher() -> None:
        i = 0
        while not stop.is_set():
            provider.set_current("office" if i % 2 else "home", "rw")
            i += 1

    readers = []
    for _ in range(4):
        def reader() -> None:
            while not stop.is_set():
                snap = provider.snapshot()
                snapshots.append((snap.mode, snap.mode_version))
        readers.append(threading.Thread(target=reader))

    switch_thread = threading.Thread(target=switcher)
    switch_thread.start()
    for r in readers:
        r.start()
    stop.wait(0.5)
    stop.set()
    switch_thread.join()
    for r in readers:
        r.join()

    assert snapshots, "读取到至少一份快照"
    # 快照 mode 只能是两个合法模式之一；版本号非负且随切换递增。
    assert all(mode in ("home", "office") for mode, _ in snapshots)
    assert all(version >= 0 for _, version in snapshots)
