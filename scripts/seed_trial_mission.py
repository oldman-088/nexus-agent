"""Put the files of a small local repository into a mission that is waiting for plan approval.

    .venv/bin/python3 scripts/seed_trial_mission.py ../nexus-trial-repo

A mission starts from an empty repository (a README only): NEXUS has no import of existing code. This is the trial's
stand-in: run it after the plan appears and BEFORE approving it, so the workers start from your files. Only files git
tracks are copied, into the trial state folder, never the real one. Nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

from app.db.models import Mission
from app.software_team.gitrepo import GitError, Repo, safe_path
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

TRIAL_STATE = Path("~/.nexus-trial/backend").expanduser()
REAL_STATE = Path("~/.nexus/backend").expanduser()
MAX_FILE_BYTES = 100_000
MAX_FILES = 40


class SeedError(Exception):
    pass


def tracked_files(source: Path) -> dict[str, bytes]:
    p = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(source), "ls-files", "-z"],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if p.returncode != 0:
        raise SeedError(f"{source} ليس مستودع git")
    # NEXUS refuses any path under .git* (.gitignore, .github): such files stay behind
    names = [n for n in p.stdout.decode().split("\0") if n and not any(x.startswith(".git") for x in n.split("/"))]
    if not names or len(names) > MAX_FILES:
        raise SeedError(f"المستودع يجب أن يحوي من 1 إلى {MAX_FILES} ملفًا متتبعًا، وفيه {len(names)}")
    files: dict[str, bytes] = {}
    for name in names:
        path = source / safe_path(name)
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(source.resolve()):
            raise SeedError(f"{name}: ليس ملفًا عاديًا داخل المستودع")
        data = path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise SeedError(f"{name}: أكبر من {MAX_FILE_BYTES} بايت")
        files[name] = data
    return files


def waiting_mission(state_dir: Path, mission_id: str | None) -> Mission:
    db = state_dir / "nexus.db"
    if not db.is_file():
        raise SeedError(f"لا توجد قاعدة بيانات في {state_dir}")
    engine = create_engine(f"sqlite:///file:{db.resolve()}?mode=ro&uri=true")
    try:
        with Session(engine) as s:
            q = select(Mission).where(Mission.status == "awaiting_plan_approval")
            if mission_id:
                q = q.where(Mission.id == mission_id)
            found = list(s.execute(q).scalars())
    finally:
        engine.dispose()
    if len(found) != 1:
        raise SeedError(
            "لا توجد مهمة تنتظر اعتماد الخطة"
            if not found
            else "أكثر من مهمة تنتظر: حدد واحدة بـ --mission " + " ".join(m.id for m in found)
        )
    return found[0]


def _copy_in(source: Path, state_dir: Path, mission_id: str | None) -> tuple[str, Repo, list[str]]:
    if state_dir.resolve() == REAL_STATE.resolve():
        raise SeedError("هذا مجلد بياناتك الحقيقية، ولن يُكتب فيه")
    files = tracked_files(source)
    mission = waiting_mission(state_dir, mission_id)
    repo = Repo(state_dir / "repos" / mission.id)
    if not (repo.path / ".git").is_dir():
        raise SeedError("مستودع المهمة غير موجود")
    for name, data in files.items():
        target = repo.path / name
        if target.is_symlink() or not target.parent.resolve().is_relative_to(repo.path.resolve()):
            raise SeedError(f"{name}: المسار يخرج من مستودع المهمة")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return mission.id, repo, sorted(files)


async def seed(source: Path, state_dir: Path, mission_id: str | None = None) -> tuple[str, list[str]]:
    found, repo, names = await asyncio.to_thread(_copy_in, source, state_dir, mission_id)
    await repo.git(["add", "--", *names])
    if not (await repo.git(["status", "--porcelain"])).strip():
        raise SeedError("ملفات المستودع موجودة في المهمة من قبل")
    await repo.git(["commit", "-q", "-m", "Seed the trial files"])
    return found, names


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("source", type=Path)
    ap.add_argument("--mission")
    ap.add_argument("--state-dir", type=Path, default=TRIAL_STATE)
    args = ap.parse_args(argv)
    try:
        mission_id, names = asyncio.run(seed(args.source.expanduser(), args.state_dir.expanduser(), args.mission))
    except (SeedError, GitError) as exc:
        print(f"[FAIL] {exc}")
        return 1
    print(f"[PASS] نُسخ {len(names)} ملفًا إلى المهمة {mission_id}: {', '.join(names)}")
    print("اعتمد الخطة الآن من الواجهة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
