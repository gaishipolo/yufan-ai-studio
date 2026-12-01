"""`.env` 读-改-写锁的基本行为。"""

from __future__ import annotations

import threading
import time

from infra.env_lock import env_write_lock


def test_锁可以反复获取与释放() -> None:
    with env_write_lock():
        pass
    with env_write_lock():
        pass


def test_两个线程不会同时进入临界区() -> None:
    order: list[str] = []
    ready = threading.Barrier(2)

    def worker(name: str) -> None:
        ready.wait()
        with env_write_lock():
            order.append(f"{name}-in")
            time.sleep(0.05)
            order.append(f"{name}-out")

    threads = [
        threading.Thread(target=worker, args=("a",)),
        threading.Thread(target=worker, args=("b",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    # 两段临界区不能交错：只可能是 a 全进 b 后，或反过来。
    assert order in (
        ["a-in", "a-out", "b-in", "b-out"],
        ["b-in", "b-out", "a-in", "a-out"],
    )

def test_运维页配置写入不再碰_env文件() -> None:
    """运维页改读写数据库后，`.env` 写锁不该再出现在它身上。

    留这条断言是因为「退回去写文件」不会有任何用例变红：页面上一切正常，
    只是改动又只对处理该请求的那个副本生效、密钥又回到明文躺在 `.env` 里。
    """
    from modules.model_driver import runtime_config

    assert not hasattr(runtime_config, "env_write_lock")
    assert not hasattr(runtime_config, "_ENV_PATH")
    assert not hasattr(runtime_config, "atomic_write_text")
