"""DQ3 전용 호스트 실행기. Docker 제어는 시험 컨테이너 밖에 둔다."""

import subprocess
import json
import os
import signal
from time import monotonic

SUITE = "tests/hardening/d/restore"


def exercise(root, out, project):
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        return run_drill(root, out, project)
    finally:
        signal.signal(signal.SIGTERM, previous)


def run_drill(root, out, project):
    compose = [
        "docker",
        "compose",
        "--env-file",
        os.devnull,
        "-p",
        project,
        "-f",
        str(root / SUITE / "compose.yaml"),
    ]

    def run(*args, **kwargs):
        return subprocess.run(compose + list(args), check=True, **kwargs)

    def probe(stage, host):
        cid = run("ps", "-q", host, capture_output=True).stdout.decode().strip()
        info = json.loads(subprocess.check_output(["docker", "inspect", cid]))[0]
        (volume,) = [
            m["Name"]
            for m in info["Mounts"]
            if m["Destination"] == "/var/lib/postgresql/data"
        ]
        if volume != project + ("_source" if host == "a" else "_target"):
            raise RuntimeError("훈련 볼륨 불일치")
        run(
            *api, "python", "-m", "tests.hardening.d.restore.drill", stage, host, volume
        )

    api = [
        "run",
        "--rm",
        "--no-deps",
        "-e",
        f"DRILL_ID={project}",
        "-v",
        f"{out}:/out",
        "api",
    ]
    try:
        print(f"DQ3 project {project}", flush=True)
        run("build", "api")
        if subprocess.run(
            ["docker", "image", "inspect", "postgres:16"], capture_output=True
        ).returncode:
            run("pull", "a")
        run("up", "-d", "--pull", "never", "--wait", "a", "b")
        probe("a", "a")
        probe("b", "b")
        probe("base", "a")
        probe("isolated", "b")
        start = monotonic()
        backup = run(
            "exec",
            "-T",
            "a",
            "pg_dump",
            "-U",
            "postgres",
            "-Fc",
            "edupulse_d0",
            stdout=subprocess.PIPE,
        ).stdout
        times = {"backup": monotonic() - start}
        start = monotonic()
        run("restart", "a")
        run("up", "-d", "--wait", "--pull", "never", "a")
        times["restart"] = monotonic() - start
        probe("restart", "a")
        run("stop", "a")
        create = ["exec", "-T", "b", "createdb", "-U", "postgres", "-T"]
        restore = [
            "exec",
            "-T",
            "b",
            "pg_restore",
            "-U",
            "postgres",
            "--exit-on-error",
            "--single-transaction",
            "-d",
        ]
        start = monotonic()
        run(*create, "template0", "restored")
        run(*restore, "restored", input=backup)
        probe("restore", "b")
        elapsed = monotonic() - start
        times["restore"] = (
            elapsed - json.loads((out / "restore.json").read_text())["replay_seconds"]
        )
        (out / "times.json").write_text(
            json.dumps(dict(run=project, stage="times", **times))
        )
        run(*create, "restored", "scratch")
        probe("drift", "b")
        run(*create, "template0", "damaged")
        bad = subprocess.run(
            compose + restore + ["damaged"], input=backup[:4], capture_output=True
        )
        if bad.returncode != 1 or b"pg_restore: error:" not in bad.stderr:
            raise RuntimeError("손상 백업 거절 확인 실패")
        (out / "damaged.json").write_text(
            json.dumps(dict(run=project, stage="damaged", rejected=True))
        )
        code = subprocess.run(
            compose
            + api
            + [
                "python",
                "-m",
                "pytest",
                SUITE,
                "-q",
                "-p",
                "no:cacheprovider",
                "--import-mode=importlib",
                "-W",
                "error",
                "-W",
                "ignore:The anyio.abc.BlockingPortal alias:DeprecationWarning",
                "--junitxml=/out/result.xml",
            ]
        ).returncode
    finally:
        run("down", "-v", "--rmi", "local", "--remove-orphans")
        for kind in ("container", "volume", "network"):
            remaining = subprocess.check_output(
                [
                    "docker",
                    kind,
                    "ls",
                    "-q",
                    *(["-a"] if kind == "container" else []),
                    "--filter",
                    f"label=com.docker.compose.project={project}",
                ]
            )
            if remaining.strip():
                raise RuntimeError(f"{project} {kind} 정리 실패")
    if code == 0:
        print("DQ3 seconds", {name: round(t, 3) for name, t in times.items()})
    return code
