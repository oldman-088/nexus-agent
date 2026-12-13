"""Is this machine ready for the first run with a real model? (docs/FIRST_REAL_RUN_AR.md)

    .venv/bin/python3 scripts/first_run_check.py

Nothing is sent to any model provider: it reads the trial database (read only), asks the local Docker daemon, and
starts one container with no network. The API key is decrypted in memory to prove it is usable and is never printed.
It exits 0 only when nothing failed.
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.db.models import Agent, AgentVersion, Credential, Organization, ProviderConnection, Team, TeamMember
from app.sandbox.docker import DOCKERFILE, image_tag
from app.workforce.context import DEFAULT_LIMITS
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

TRIAL_STATE = Path("~/.nexus-trial/backend").expanduser()
REAL_STATE = Path("~/.nexus/backend").expanduser()
WORKER_STEPS = 8
RECOMMENDED_MODEL = "claude-sonnet-5-5"


@dataclass
class Result:
    status: str  # PASS | FAIL | WARN
    what: str
    detail: str = ""


Docker = Callable[[list[str]], tuple[int, str]]


def docker_cli(args: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=90, check=False)  # noqa: S603, S607
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return p.returncode, (p.stdout if p.returncode == 0 else p.stderr).strip()


def check_docker(docker: Docker) -> list[Result]:
    code, out = docker(["version", "--format", "{{.Server.Version}}"])
    if code != 0:
        return [Result("FAIL", "Docker يعمل", "الخدمة لا تجيب. شغّلها: sudo systemctl start docker")]
    out_list = [Result("PASS", "Docker يعمل", out)]
    tag = image_tag()
    build = f"docker build -t {tag} -f {DOCKERFILE} {DOCKERFILE.parent}"
    if docker(["image", "inspect", tag, "--format", "ok"])[0] != 0:
        return [*out_list, Result("FAIL", "صورة الفحص مبنية", f"ابنِها: {build}")]
    code, version = docker(["run", "--rm", "--network", "none", tag, "python3", "-m", "pytest", "--version"])
    if code != 0:
        return [*out_list, Result("FAIL", "pytest داخل صورة الفحص", f"أعد البناء: {build}")]
    return [*out_list, Result("PASS", "صورة الفحص مبنية وفيها pytest", f"{tag} ({version.splitlines()[0]})")]


def _usable(state_dir: Path, ciphertext: str) -> bool:
    key_file = state_dir / "secret.key"
    if not key_file.is_file():  # never create one here: SecretBox would
        return False
    try:
        return bool(Fernet(key_file.read_bytes().strip()).decrypt(ciphertext.encode()).strip())
    except (InvalidToken, ValueError):
        return False


def _connection_of(s: Session, agent: Agent) -> str | None:
    spec: dict[str, Any] = (
        s.execute(
            select(AgentVersion.spec).where(
                AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
            )
        ).scalar_one_or_none()
        or {}
    )
    return spec.get("connection_id")


def check_database(state_dir: Path, worker_steps: int) -> list[Result]:
    if state_dir.resolve() == REAL_STATE.resolve():
        return [Result("FAIL", "مجلد تجربة منفصل", f"{state_dir} هو مجلد بياناتك الحقيقية. استعمل {TRIAL_STATE}")]
    db = state_dir / "nexus.db"
    if not db.is_file():
        return [Result("FAIL", "قاعدة بيانات التجربة", f"لا توجد {db}. شغّل: sh scripts/start_trial_backend.sh")]
    engine = create_engine(f"sqlite:///file:{db.resolve()}?mode=ro&uri=true")
    try:
        with Session(engine) as s:
            return [Result("PASS", "مجلد تجربة منفصل", str(state_dir)), *_check_rows(s, state_dir, worker_steps)]
    finally:
        engine.dispose()


def _check_rows(s: Session, state_dir: Path, worker_steps: int) -> list[Result]:
    org = s.execute(select(Organization).order_by(Organization.created_at)).scalars().first()
    if org is None:
        return [Result("FAIL", "حساب المالك", "افتح http://127.0.0.1:5173 وأنشئ الحساب")]
    settings: dict[str, Any] = org.settings or {}
    out: list[Result] = []

    if settings.get("emergency_stop"):
        out.append(Result("FAIL", "الإيقاف الطارئ", "مفعّل. ألغِه من الواجهة"))
    if not settings.get("api_connections_enabled"):
        out.append(Result("FAIL", "اتصالات API مسموحة", "الإعدادات ← اتصالات API"))

    keyed: dict[str, ProviderConnection] = {}
    for conn in s.execute(
        select(ProviderConnection).where(ProviderConnection.organization_id == org.id, ProviderConnection.kind == "api")
    ).scalars():
        cred = s.get(Credential, conn.credential_id) if conn.credential_id else None
        if conn.enabled and cred is not None and _usable(state_dir, cred.ciphertext):
            keyed[conn.id] = conn
    if not keyed:
        out.append(Result("FAIL", "المفتاح موجود", "أضف اتصال Claude من صفحة الاتصالات (المفتاح يُكتب هناك فقط)"))
        return out
    for conn in keyed.values():
        model = str((conn.config or {}).get("model", ""))
        out.append(Result("PASS", "المفتاح موجود ويُفك تشفيره", f"الاتصال «{conn.name}»، النموذج {model}"))
        if model != RECOMMENDED_MODEL:
            out.append(Result("WARN", "النموذج", f"الموصى به للتجربة الأولى {RECOMMENDED_MODEL}"))

    agents = {
        a.id: a
        for a in s.execute(select(Agent).where(Agent.organization_id == org.id, Agent.deleted_at.is_(None))).scalars()
        if a.enabled
    }
    on_key = {a_id for a_id, a in agents.items() if _connection_of(s, a) in keyed}
    ready = 0
    for team in s.execute(select(Team).where(Team.organization_id == org.id, Team.kind == "permanent")).scalars():
        members = list(s.execute(select(TeamMember).where(TeamMember.team_id == team.id)).scalars())
        roles = {m.role for m in members}
        if "manager" not in roles:
            continue  # nothing can be delegated to it
        problems = []
        if "reviewer" not in roles:
            problems.append("لا مراجع")
        if not roles - {"manager", "reviewer", "leader"}:
            problems.append("لا عامل")
        if other := [m for m in members if m.agent_id not in on_key]:
            problems.append(f"{len(other)} من أعضائه ليسوا على اتصال المفتاح أو معطلون")
        steps = int({**DEFAULT_LIMITS, **(team.limits or {})}["worker_steps"])
        if steps != worker_steps:
            problems.append(f"worker_steps = {steps} والمطلوب {worker_steps}")
        if problems:
            out.append(Result("FAIL", f"الفريق «{team.name}»", "؛ ".join(problems)))
        else:
            ready += 1
            out.append(Result("PASS", f"الفريق «{team.name}»", f"{len(members)} أعضاء، worker_steps = {steps}"))
    if not ready:
        out.append(Result("FAIL", "فريق جاهز", "أنشئ «فريق سريع» ثم عدّل worker_steps في إعدادات الفريق"))
    if stray := len(set(agents) - on_key):
        out.append(Result("WARN", "وكلاء بغير المفتاح", f"{stray}. قد يختارهم التشكيل التلقائي: عطّلهم"))

    checks = list((settings.get("quality") or {}).get("required_checks") or [])
    if any("pytest" in c for c in checks):
        out.append(Result("PASS", "الفحوص الإلزامية", " | ".join(checks)))
    else:
        out.append(Result("FAIL", "الفحوص الإلزامية", "الإعدادات ← بوابات الجودة: python3 -m pytest -q"))
    return out


def check_backend(port: int) -> Result:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return Result("PASS", "الخلفية تعمل", f"127.0.0.1:{port}")
    except OSError:
        return Result("FAIL", "الخلفية تعمل", "شغّل: sh scripts/start_trial_backend.sh")


def main(argv: list[str] | None = None, docker: Docker = docker_cli) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--state-dir", type=Path, default=TRIAL_STATE)
    ap.add_argument("--worker-steps", type=int, default=WORKER_STEPS)
    ap.add_argument("--port", type=int, default=4318)
    args = ap.parse_args(argv)
    results = [
        *check_docker(docker),
        *check_database(args.state_dir.expanduser(), args.worker_steps),
        check_backend(args.port),
    ]
    for r in results:
        print(f"[{r.status}] {r.what}" + (f" — {r.detail}" if r.detail else ""))
    failed = sum(r.status == "FAIL" for r in results)
    print()
    print("لم يُرسل أي طلب إلى المزود. لا يمكن لهذا الأمر التحقق من حد الإنفاق: راجعه في لوحة المزود.")
    print("جاهز." if not failed else f"غير جاهز: {failed} بند فاشل.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
