import pytest

from scripts.check_native_run import CHECKS, verify


def test_native_continuation_requires_success_only_for_external_run():
    native = dict(id=12, path=".github/workflows/native-runtime.yml", head_branch="main",
                  head_sha="abc", event="workflow_dispatch", conclusion=None)
    runs = [dict(native, id=i, path=path, event=event, conclusion="success")
            for i, (path, event) in enumerate(CHECKS)]
    verify("abc", "12", native, runs)
    with pytest.raises(ValueError, match="External"):
        verify("abc", "13", native, runs)
    verify("abc", "13", dict(native, conclusion="success"), runs)
    for changes in (dict(head_sha="old"), dict(head_branch="dev"), dict(path="other"), dict(event="push")):
        with pytest.raises(ValueError, match="mismatch"):
            verify("abc", "12", dict(native, **changes), runs)
    for invalid in (runs[:-1], runs + [dict(runs[0], id=99, conclusion="failure")],
                    [dict(runs[0], event="workflow_dispatch"), *runs[1:]]):
        with pytest.raises(ValueError, match="main check"):
            verify("abc", "12", native, invalid)
