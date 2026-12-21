import importlib.util
import pytest


@pytest.mark.parametrize("target", ["D0.3", "all"])
@pytest.mark.parametrize("missing", ["steps", "contracts"])
def test_g3_missing_suite(tmp_path, monkeypatch, target, missing, capsys):
    other = "steps" if missing == "contracts" else "contracts"
    folder = tmp_path / "tests" / other / "d0_3"
    folder.mkdir(parents=True)
    (folder / "test_present.py").touch()
    monkeypatch.setenv("GITHUB_HEAD_REF", "codex/d0.3")
    spec = importlib.util.spec_from_file_location("check", "/checker/check.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    monkeypatch.setattr(check, "APP", tmp_path)
    monkeypatch.setattr(check, "base_commit", lambda _: "a" * 40)
    monkeypatch.setattr(check, "check_sensitive", lambda: [])
    monkeypatch.setattr(check, "changes", lambda _: [])
    monkeypatch.setattr(check, "run_pytest", lambda _: pytest.fail("missing suite"))
    assert check.main([target]) == 1
    assert f"tests/{missing}/d0_3" in capsys.readouterr().out
