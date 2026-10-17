import sys
import inspect
import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def pytest_configure(config):
    """注册 asyncio marker，避免未安装 pytest-asyncio 时出现 UnknownMarkWarning。"""
    config.addinivalue_line("markers", "asyncio: 异步测试标记（兼容无 pytest-asyncio 环境）")


def pytest_pyfunc_call(pyfuncitem):
    """在未安装 pytest-asyncio 时，兜底执行 async 测试函数。"""
    test_func = pyfuncitem.obj
    if not inspect.iscoroutinefunction(test_func):
        return None
    funcargs = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
    asyncio.run(test_func(**funcargs))
    return True


@pytest.fixture
def git_snapshot_root():
    """只有源码检出才检查 Git 历史；归档中的行为合同照常执行。"""
    if not (ROOT / ".git").exists():
        pytest.skip("历史快照检查需要本仓库 Git 元数据；源码归档不包含 .git")
    if shutil.which("git") is None:
        pytest.skip("历史快照检查需要 Git 可执行文件")
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=ROOT,
        capture_output=True, text=True, check=False,
    )
    # 元数据存在但损坏、指向其他仓库时应失败，不能当成归档跳过。
    assert result.returncode == 0, result.stderr
    assert Path(result.stdout.strip()).resolve() == ROOT.resolve()
    return ROOT
