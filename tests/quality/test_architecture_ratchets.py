"""架构门禁：约束已知热点、模块加载依赖与 worker 的职责方向。

复杂度使用现有 AST 近似计数，不等同于完整 McCabe 分析。热点降低后须
收紧基线，达到通用门槛后移除豁免；门禁通过不代表架构债务已全部清除。
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path
from textwrap import indent

import pytest


ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = ROOT / "src" / "kokoro_tts"
MAX_NEW_FUNCTION_COMPLEXITY = 15
pytestmark = pytest.mark.quality

# 第一方具名函数共用同一计数器。既有热点只降不升，其他函数不得超过通用门槛。
COMPLEXITY_BASELINE = {
    "kokoro_tts.routes.status_parts.models.model_capabilities": 16,
    "kokoro_tts.validation._looks_like_non_natural_text": 20,
    "kokoro_tts.workers.process_worker.EngineProcessClient.stream": 23,
    "kokoro_tts.zipvoice.engine.ZipVoiceEngine.synthesize_stream": 20,
}


class _DecisionCounter(ast.NodeVisitor):
    """Measure one function without charging it for nested definitions."""

    def __init__(self) -> None:
        self.score = 1

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return None

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return None

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return None

    def visit_If(self, node: ast.If) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self.score += 1
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.score += max(0, len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.score += 1 + len(node.ifs)
        self.generic_visit(node)

    def visit_Match(self, node: ast.Match) -> None:
        self.score += max(0, len(node.cases) - 1)
        self.generic_visit(node)


def _module_name(path: Path) -> str:
    relative = path.relative_to(PACKAGE_ROOT).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(["kokoro_tts", *parts])


def _walk_definitions(body: list[ast.AST], prefix: str = ""):
    """类/函数改变词法前缀，其他语法节点只展开，避免漏掉控制流内的定义。"""
    for node in body:
        if isinstance(node, ast.ClassDef):
            yield from _walk_definitions(node.body, f"{prefix}{node.name}.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = f"{prefix}{node.name}"
            yield name, node
            yield from _walk_definitions(node.body, f"{name}.<locals>.")
        else:
            yield from _walk_definitions(list(ast.iter_child_nodes(node)), prefix)


def _complexities() -> dict[str, int]:
    result: dict[str, int] = {}
    for path in PACKAGE_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        module = _module_name(path)
        for name, node in _walk_definitions(tree.body):
            counter = _DecisionCounter()
            for statement in node.body:
                counter.visit(statement)
            key = f"{module}.{name}"
            # 条件分支或访问器可共用名称，低分定义不能覆盖已经发现的高分定义。
            result[key] = max(result.get(key, 0), counter.score)
    return result


def _complexity_ratchet_deltas(
    current: dict[str, int], baseline: dict[str, int]
) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[int, int]]]:
    """Return (regressions, improvements) without silently moving a ceiling."""
    regressions: dict[str, tuple[int, int]] = {}
    improvements: dict[str, tuple[int, int]] = {}
    for name, score in current.items():
        ceiling = baseline.get(name, MAX_NEW_FUNCTION_COMPLEXITY)
        if score > ceiling:
            regressions[name] = (score, ceiling)
        elif name in baseline and score < ceiling:
            improvements[name] = (score, ceiling)
    return regressions, improvements


@pytest.mark.parametrize(
    ("current_score", "baseline_score", "expected"),
    [
        (36, 35, "regression"),
        (20, 35, "improvement"),
        (35, 35, "equal"),
    ],
)
def test_complexity_ratchet_requires_an_explicit_baseline_update(
    current_score: int, baseline_score: int, expected: str
) -> None:
    regressions, improvements = _complexity_ratchet_deltas(
        {"example.function": current_score}, {"example.function": baseline_score}
    )
    if expected == "regression":
        assert regressions == {"example.function": (36, 35)}
        assert not improvements
    elif expected == "improvement":
        assert improvements == {"example.function": (20, 35)}
        assert not regressions
    else:
        assert not regressions
        assert not improvements


@pytest.mark.parametrize(
    "suite",
    [
        "if flag:\n{definition}",
        "if flag:\n    pass\nelse:\n{definition}",
        "with context:\n{definition}",
        "async with context:\n{definition}",
        "for item in values:\n{definition}",
        "async for item in values:\n{definition}",
        "for item in values:\n    pass\nelse:\n{definition}",
        "while flag:\n{definition}",
        "while flag:\n    pass\nelse:\n{definition}",
        "try:\n{definition}\nexcept Exception:\n    pass",
        "try:\n    pass\nexcept Exception:\n{definition}",
        "try:\n    pass\nexcept Exception:\n    pass\nelse:\n{definition}",
        "try:\n    pass\nfinally:\n{definition}",
        "match flag:\n    case True:\n{definition}",
    ],
)
def test_definition_scan_finds_control_flow_functions_with_lexical_names(suite):
    """控制流不建立新词法作用域；异步和异常分支也不能漏扫。"""
    definition = "def target(value):\n    if value:\n        return 1\n    return 0"
    depth = 8 if suite.startswith("match ") else 4
    suite = suite.format(definition=indent(definition, " " * depth))
    tree = ast.parse("class Owner:\n    async def outer(self):\n" + indent(suite, " " * 8))
    found = dict(_walk_definitions(tree.body))
    assert set(found) == {"Owner.outer", "Owner.outer.<locals>.target"}
    expected_nodes = {
        id(node) for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert {id(node) for node in found.values()} == expected_nodes


def test_definition_scan_keeps_local_class_and_method_ownership():
    """局部类和方法名称不能误归到外层类或模块。"""
    tree = ast.parse(
        "if enabled:\n"
        "    class Owner:\n"
        "        def outer(self):\n"
        "            with context:\n"
        "                class Local:\n"
        "                    if enabled:\n"
        "                        def method(self):\n"
        "                            return 1\n"
    )
    assert set(name for name, _node in _walk_definitions(tree.body)) == {
        "Owner.outer", "Owner.outer.<locals>.Local.method",
    }


@pytest.mark.parametrize("complex_first", [True, False])
def test_complexity_scan_cannot_hide_a_redefinition_behind_a_simpler_branch(
    tmp_path, monkeypatch, complex_first,
):
    """两条分支共用名称时，任一高复杂度定义都必须触发门禁。"""
    complex_body = "".join(f"    if value == {index}:\n        value += 1\n" for index in range(15))
    complex_definition = "def choose(value):\n" + complex_body + "    return value\n"
    simple_definition = "def choose(value):\n    return value\n"
    first, second = (
        (complex_definition, simple_definition)
        if complex_first else (simple_definition, complex_definition)
    )
    (tmp_path / "example.py").write_text(
        "if enabled:\n" + indent(first, "    ") + "else:\n" + indent(second, "    "),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "PACKAGE_ROOT", tmp_path)
    current = _complexities()
    assert current == {"kokoro_tts.example.choose": 16}
    regressions, improvements = _complexity_ratchet_deltas(current, {})
    assert regressions == {"kokoro_tts.example.choose": (16, 15)}
    assert improvements == {}


def test_complexity_scan_measures_nested_work_without_charging_its_owner(tmp_path, monkeypatch):
    """局部函数独立计分，不能漏掉，也不能重复记到外层函数。"""
    body = "".join(f"    if value == {index}:\n        value += 1\n" for index in range(15))
    child = "def target(value):\n" + body + "    return value\n"
    (tmp_path / "example.py").write_text(
        "def owner():\n    with context:\n" + indent(child, "        ") + "    return 1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "PACKAGE_ROOT", tmp_path)
    current = _complexities()
    assert current == {
        "kokoro_tts.example.owner": 1,
        "kokoro_tts.example.owner.<locals>.target": 16,
    }
    assert _complexity_ratchet_deltas(current, {})[0] == {
        "kokoro_tts.example.owner.<locals>.target": (16, 15),
    }


def test_first_party_function_complexity_only_moves_down() -> None:
    current = _complexities()
    stale = sorted(set(COMPLEXITY_BASELINE) - set(current))
    assert not stale, f"Remove stale complexity baseline entries after splitting: {stale}"

    regressions, improvements = _complexity_ratchet_deltas(current, COMPLEXITY_BASELINE)
    assert not regressions, f"Complexity regression: {regressions}"
    assert not improvements, (
        "Complexity improved; tighten COMPLEXITY_BASELINE before merging: "
        f"{improvements}"
    )


class _ModuleImportCollector(ast.NodeVisitor):
    """Collect imports reachable at module load time, excluding definitions."""

    def __init__(self) -> None:
        self.nodes: list[ast.Import | ast.ImportFrom] = []

    def visit_Import(self, node: ast.Import) -> None:
        self.nodes.append(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.nodes.append(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return None

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return None

    def visit_If(self, node: ast.If) -> None:
        # TYPE_CHECKING imports are intentionally unavailable at runtime and
        # must not be reported as module-load cycles.
        is_type_checking = isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
        is_typing_attribute = (
            isinstance(node.test, ast.Attribute)
            and isinstance(node.test.value, ast.Name)
            and node.test.value.id == "typing"
            and node.test.attr == "TYPE_CHECKING"
        )
        if is_type_checking or is_typing_attribute:
            return None
        self.generic_visit(node)


def _resolve_from(current_module: str, is_package: bool, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    package = current_module if is_package else current_module.rpartition(".")[0]
    relative = "." * node.level + (node.module or "")
    return importlib.util.resolve_name(relative, package)


def _module_level_graph() -> dict[str, set[str]]:
    paths = list(PACKAGE_ROOT.rglob("*.py"))
    modules = {_module_name(path): path for path in paths}
    graph = {module: set() for module in modules}
    for module, path in modules.items():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        collector = _ModuleImportCollector()
        collector.visit(tree)
        for node in collector.nodes:
            if isinstance(node, ast.Import):
                candidates = [alias.name for alias in node.names]
            else:
                base = _resolve_from(module, path.name == "__init__.py", node)
                candidates = [base, *(f"{base}.{alias.name}" for alias in node.names)]
            for candidate in candidates:
                matches = [known for known in modules if candidate == known or candidate.startswith(f"{known}.")]
                if matches:
                    target = max(matches, key=len)
                    if target != module:
                        graph[module].add(target)
    return graph


def _strongly_connected_components(graph: dict[str, set[str]]) -> list[set[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    result: list[set[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in graph[node]:
            if target not in indices:
                visit(target)
                lowlinks[node] = min(lowlinks[node], lowlinks[target])
            elif target in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[target])
        if lowlinks[node] == indices[node]:
            component: set[str] = set()
            while True:
                target = stack.pop()
                on_stack.remove(target)
                component.add(target)
                if target == node:
                    break
            if len(component) > 1:
                result.append(component)

    for node in graph:
        if node not in indices:
            visit(node)
    return result


def test_first_party_modules_have_no_module_load_cycles() -> None:
    assert not _strongly_connected_components(_module_level_graph())


def test_worker_infrastructure_has_no_concrete_engine_imports() -> None:
    concrete_targets = {
        "kokoro_tts.engine",
        "kokoro_tts.moss_engine",
        "kokoro_tts.zipvoice.engine",
    }
    references: dict[str, set[str]] = {}
    workers_root = PACKAGE_ROOT / "workers"
    for path in workers_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        module = _module_name(path)
        targets: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                targets.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = _resolve_from(module, path.name == "__init__.py", node)
                targets.add(base)
                targets.update(f"{base}.{alias.name}" for alias in node.names)
        matched = {target for target in targets if target in concrete_targets}
        if matched:
            references[path.relative_to(PACKAGE_ROOT).as_posix()] = matched

    assert references == {}, "WorkerSpec factories belong to concrete product owners"
