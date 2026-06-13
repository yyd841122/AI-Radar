"""AI Hot Radar - Scheduler 单实例文件锁

跨平台排他文件锁，用于保证同一台服务器上仅一个进程实际启动 APScheduler。
不宣称为分布式锁：多服务器 / NFS 等网络文件系统下不保证可靠。
"""

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# 锁文件内写入的 OWNER 标记（仅作诊断，不参与判断 owner）
_OWNER_MARKER_PREFIX = "ai-radar-scheduler-owner:"


class SchedulerLock:
    """基于操作系统的排他文件锁。

    - Linux / macOS: 使用 fcntl.flock，进程退出 / FD 关闭自动释放。
    - Windows: 使用 msvcrt.locking 对 1 字节加锁，进程退出自动释放。
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._fd: int | None = None
        self._is_owner = False

    @property
    def path(self) -> Path:
        return self._path

    @property
    def is_owner(self) -> bool:
        """当前进程是否持有该锁。"""
        return self._is_owner and self._fd is not None

    def acquire(self) -> bool:
        """尝试获取锁（非阻塞）。

        Returns:
            True 表示本进程获得锁；False 表示锁被其他进程持有。
        """
        if self._is_owner:
            return True

        try:
            # 确保父目录存在
            if not self._path.parent.exists():
                self._path.parent.mkdir(parents=True, exist_ok=True)

            # 打开锁文件（不存在则创建；存在则追加）
            # Windows 下需要 O_BINARY 避免换行符转换
            flags = os.O_RDWR | os.O_CREAT
            if sys.platform == "win32":
                flags |= os.O_BINARY

            fd = os.open(str(self._path), flags, 0o644)
        except OSError as e:
            logger.error("Scheduler lock: failed to create/open file %s: %s", self._path, e)
            raise

        acquired = False
        try:
            if sys.platform == "win32":
                # Windows 顺序：先写 owner 标记（保证文件至少 1 字节），再加锁
                self._write_owner_marker(fd)
                acquired = self._acquire_windows(fd)
            else:
                # POSIX 顺序：先加锁，再写 owner 标记（flock 是 advisory，不会与 write 冲突）
                acquired = self._acquire_posix(fd)
        except Exception:
            # 锁系统调用失败：关闭 FD，向上抛
            try:
                os.close(fd)
            except OSError:
                pass
            raise

        if not acquired:
            # 锁被其他进程持有：关闭 FD，不持有
            try:
                os.close(fd)
            except OSError:
                pass
            return False

        self._fd = fd
        self._is_owner = True

        if sys.platform != "win32":
            # POSIX 路径：加锁成功后再写 owner 标记
            self._write_owner_marker(fd)
        return True

    def release(self) -> None:
        """释放锁。

        仅在当前进程持有锁时才真正释放；非 owner 调用是安全 no-op。
        """
        if not self._is_owner or self._fd is None:
            logger.debug("Scheduler lock: release skipped (not owner)")
            return

        fd = self._fd
        self._fd = None
        self._is_owner = False

        try:
            if sys.platform == "win32":
                self._release_windows(fd)
            else:
                self._release_posix(fd)
        except Exception as e:
            logger.warning("Scheduler lock: release syscall failed: %s", e)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass
        logger.info("Scheduler lock: released by owner pid=%s", os.getpid())

    def _acquire_posix(self, fd: int) -> bool:
        """POSIX 平台：fcntl.flock 非阻塞加锁。"""
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (BlockingIOError, OSError) as e:
            # EWOULDBLOCK / EAGAIN 表示锁被其他进程持有
            if e.errno in (11, 35, 10035):  # EAGAIN variants on Linux/macOS/Windows-MSYS
                return False
            # 其他错误视为异常
            raise

    def _release_posix(self, fd: int) -> None:
        """POSIX 平台：fcntl.flock 解锁。"""
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)

    def _acquire_windows(self, fd: int) -> bool:
        """Windows 平台：msvcrt.locking 对 1 字节加锁。

        前置条件：调用方已通过 _write_owner_marker 写入至少 1 字节。
        """
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError as e:
            # EACCES=13 / EKTLK=33 表示锁被其他进程持有
            if e.errno in (13, 33):
                return False
            raise

    def _release_windows(self, fd: int) -> None:
        """Windows 平台：msvcrt.locking 释放 1 字节锁。"""
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
        except OSError:
            pass
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

    def _write_owner_marker(self, fd: int) -> None:
        """向锁文件写入 owner 标记（仅诊断用；保证文件 ≥ 1 字节）。

        调用时序：Windows 路径上必须在 msvcrt.locking 之前调用，
        以保证文件至少含 1 字节供加锁；POSIX 路径上在加锁之后调用。
        """
        try:
            # 清空并写标记
            os.lseek(fd, 0, os.SEEK_SET)
            marker = f"{_OWNER_MARKER_PREFIX}{os.getpid()}\n".encode()
            os.write(fd, marker)
            os.fsync(fd)
        except OSError as e:
            # 写 marker 失败不影响锁本身
            logger.debug("Scheduler lock: owner marker write failed: %s", e)

    def __enter__(self) -> "SchedulerLock":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()

    def __del__(self) -> None:
        # 防止异常路径遗漏释放
        if self._is_owner:
            try:
                self.release()
            except Exception:  # noqa: BLE001
                pass
