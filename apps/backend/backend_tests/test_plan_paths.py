"""A chat page can change a plan without breaking its JSON: ``__init__.py`` comes back as ``init.py``. The guard
compares every path the plan names with the repository and with the plan itself."""

from __future__ import annotations

from app.workforce.plan import PlanTask, check_paths

REPO = ["pkg/__init__.py", "pkg/core_utils.py", "README.md", "tests/test_core.py"]


def task(key: str, owns: list[str], reads: list[str] | None = None, description: str = "") -> PlanTask:
    return PlanTask(key, "T " + key, description, "coder", [], [], owns, reads or [])


def test_a_path_that_lost_its_underscores_is_refused_with_the_name_it_meant() -> None:
    problems = check_paths([task("t1", ["pkg/init.py"])], REPO)
    assert len(problems) == 1 and "'pkg/init.py'" in problems[0] and "'pkg/__init__.py'" in problems[0]


def test_init_py_is_refused_even_when_the_repository_is_empty() -> None:
    problems = check_paths([task("t1", ["app/init.py"])], [])
    assert problems and "'app/__init__.py'" in problems[0]


def test_a_read_path_with_dropped_underscores_is_refused() -> None:
    problems = check_paths([task("t1", ["pkg/x.py"], reads=["pkg/coreutils.py"])], REPO)
    assert len(problems) == 1 and "'pkg/core_utils.py'" in problems[0]


def test_a_damaged_name_inside_the_description_is_refused_too() -> None:
    problems = check_paths(
        [task("t1", ["pkg/x.py"], description="Import it from coreutils.py and update init.py")], REPO
    )
    assert any("coreutils.py" in p for p in problems) and any("init.py" in p for p in problems)


def test_a_file_read_must_exist_or_be_created_by_a_task() -> None:
    assert check_paths([task("t1", ["a.py"], reads=["ghost.py"])], REPO) == [
        "t1: reads 'ghost.py', which is not in the repository and no task creates it"
    ]
    assert check_paths([task("t1", ["a.py"]), task("t2", ["b.py"], reads=["a.py"])], REPO) == []


def test_a_correct_plan_and_new_files_are_accepted() -> None:
    plan = [
        task("t1", ["pkg/new_module.py", "pkg/__init__.py"], reads=["README.md"], description="Edit pkg/__init__.py")
    ]
    assert check_paths(plan, REPO) == []
    assert (
        check_paths([task("t1", ["calc.py", "test_calc.py"], description="Create calc.py and test_calc.py")], []) == []
    )
