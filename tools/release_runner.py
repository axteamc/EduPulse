"""D1.2 전용 호스트 실행기. ZIP을 새 폴더에 풀어 README와 배포 절차의 명령을 실행한다."""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request

import release

SUITE = "tests/steps/d1_2"
SERVICES = ("api", "db", "web", "worker")
# 실행하는 PC의 설정이 새 환경에 섞이지 않게 뺀다.
FOREIGN = re.compile(
    r"COMPOSE_|LLM_|D0_|DATABASE_URL|WEB_PORT|ADMIN_ORGS|SMOKE_|\w+_IMAGE$"
)


class CommandFailed(RuntimeError):
    """문서에 적힌 명령이 실패했다. 시험 실패로 다룬다."""


def blocks(path):
    """`<!-- release:이름 -->` 바로 뒤의 sh 코드 블록을 그대로 꺼낸다."""
    text = path.read_text(encoding="utf-8")
    pattern = r"<!-- release:(\w+) -->\n+```sh\n(.*?)```"
    return dict(re.findall(pattern, text, re.DOTALL))


def exercise(root, out, project):
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    # 로그인 점검은 이 프로세스의 환경을 읽는다. 시드 계정만 쓰게 한다.
    for name in ("SMOKE_EMAIL", "SMOKE_PASSWORD"):
        os.environ.pop(name, None)
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        return Drill(root, out, project).run()
    finally:
        signal.signal(signal.SIGTERM, previous)


class Drill:
    def __init__(self, root, out, project):
        self.root, self.out, self.project = root, out, project
        self.site = out / "site"
        self.stages = {}
        self.env = {k: v for k, v in os.environ.items() if not FOREIGN.match(k)}
        # 포트 0은 빈 포트를 고른다. 문서의 명령은 그대로 두고 환경 변수로만 준다.
        self.env |= dict(COMPOSE_PROJECT_NAME=project, D0_PORT="0", WEB_PORT="0")

    def sh(self, script, *, check=True):
        print(f"$ {script.strip()}", flush=True)
        done = subprocess.run(
            ["sh", "-ec", script],
            cwd=self.site,
            env=self.env,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        print(done.stdout, end="", flush=True)
        if check and done.returncode:
            raise CommandFailed(f"문서 명령 실패({done.returncode})")
        return done

    def docker(self, *args):
        return subprocess.check_output(
            ["docker", *args], cwd=self.site, env=self.env, encoding="utf-8"
        ).strip()

    def observe(self, stage):
        text = self.docker(
            *("compose", "run", "--rm", "--no-deps", "-T"),
            *("-v", f"{self.site / 'tests'}:/app/tests:ro"),
            *("api", "python", "-m", "tests.steps.d1_2.observe", stage),
        )
        return json.loads(text.splitlines()[-1])

    def containers(self):
        label = f"label=com.docker.compose.project={self.project}"
        ids = self.docker("ps", "-aq", "--filter", label).split()
        infos = json.loads(self.docker("inspect", *ids)) if ids else []
        named = {
            i["Config"]["Labels"]["com.docker.compose.service"]: i
            for i in infos
            if i["Config"]["Labels"].get("com.docker.compose.oneoff") != "True"
        }
        return dict(sorted(named.items()))

    def web(self):
        port = self.containers()["web"]["NetworkSettings"]["Ports"]["80/tcp"]
        return "http://127.0.0.1:" + port[0]["HostPort"]

    def volume(self):
        name = self.project + "_data"
        return (
            name + " " + self.docker("volume", "inspect", "-f", "{{.CreatedAt}}", name)
        )

    def installed(self):
        found = self.containers()
        return {
            "login": release.smoke(self.web()),
            "running": [k for k, v in found.items() if v["State"]["Running"]],
            "started": found["db"]["State"]["StartedAt"],
            "volume": self.volume(),
            "tables": self.observe("tables"),
        }

    def run(self):
        before = release.git(self.root, "status", "--porcelain")
        archive = self.out / "release.zip"
        release.build(self.root, archive, trial=True)
        release.unpack(archive, self.site)
        self.stages["package"] = {
            "tracked_unchanged": before
            == release.git(self.root, "status", "--porcelain"),
            "findings": release.inspect(archive),
        }
        try:
            print(f"D1.2 project {self.project}", flush=True)
            self.install()
            self.rollback()
            code = self.judge()
        finally:
            self.clean()
        return code

    def install(self):
        """README만으로 설치, 시연, 재기동, 제거, 재설치한다."""
        readme = blocks(self.site / "README.md")
        label = f"label=com.docker.compose.project={self.project}"
        self.stages["clean"] = {
            "env": (self.site / ".env").exists(),
            "images": len(
                self.docker("image", "ls", "-q", self.project + "-*").split()
            ),
            "volumes": len(
                self.docker("volume", "ls", "-q", "--filter", label).split()
            ),
        }
        self.sh(readme["setup"])
        self.sh(readme["install"])
        self.stages["install"] = self.installed()
        shown = self.sh(readme["demo"]).stdout
        copied = self.site / "edupulse-sample.csv"
        self.stages["demo"] = self.installed() | {
            "scenes": [x for x in shown.splitlines() if re.match(r"[가-힣 ]+: ", x)],
            "sample_copied": copied.is_file()
            and copied.read_bytes().count(b"DEMO-") == 36,
            "ledger": self.observe("ledger"),
        }
        self.stages["seed"] = self.seed(readme["seed"])
        self.sh(readme["restart"])
        self.stages["restart"] = self.installed()
        self.sh(readme["remove"])
        self.sh(readme["install"])
        self.stages["reinstall"] = self.installed()

    def seed(self, script):
        """새 시드 시연의 자료를 꺼낸다. 적재는 사람이 화면에서 한다."""
        before = self.observe("tables")
        self.sh(script)
        folder = self.site / "edupulse-seed"
        # WindowsPath는 대소문자를 구분하지 않으므로 출력할 상대 경로로 정렬한다.
        names = sorted(
            p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()
        )
        events = {
            kind: (folder / kind / "O1/events.csv").read_bytes().count(b"\n") - 1
            for kind in ("normal", "problem")
        }
        # 패키지 내용 검사는 ZIP에서 푼 파일만 봐야 한다.
        shutil.rmtree(folder)
        return {
            "files": names,
            "events": events,
            "tables_unchanged": self.observe("tables") == before,
        }

    def settings(self, **changes):
        """보관할 배포 설정. 이미지는 이 설치본에서 고정한 꼬리표를 쓴다."""
        values = {
            f"{name.upper()}_IMAGE": f"{self.project}-{name}:kept"
            for name in ("api", "worker", "web")
        }
        values |= {"D0_MODE": "local", "DATABASE_URL": ""} | changes
        text = "".join(f"{k}={v}\n" for k, v in values.items())
        (self.site / ".env.release").write_text(text, encoding="utf-8")

    def deploy(self):
        done = self.sh(self.steps["deploy"], check=False)
        return done.returncode

    def approved(self):
        """잘못된 설정이 적용된 동안에도 DB는 소유자 접속으로 직접 본다."""
        url = self.web()
        status = release.smoke(url)
        return {
            "login": status,
            "smoke": release.main(["smoke", url]),
            "state": self.observe("approved"),
            "volume": self.volume(),
            "db": self.containers()["db"]["Id"],
            "applied": {
                name: [
                    info["Image"],
                    info["Config"]["Labels"]["com.docker.compose.config-hash"],
                ]
                for name, info in self.containers().items()
            },
        }

    def report(self, ident):
        """승인본을 API로 다시 읽은 상태 코드."""
        url = self.web() + "/api/v1/"
        login = urllib.request.Request(
            url + "auth/login",
            json.dumps({"email": "r1@example.test", "password": "local-demo"}).encode(),
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(login, timeout=20) as response:
                token = json.load(response)["accessToken"]
            read = urllib.request.Request(
                url + "orgs/O1/reports/" + ident,
                headers={"Authorization": "Bearer " + token},
            )
            with urllib.request.urlopen(read, timeout=20) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def status(self):
        """시작을 거부한 컨테이너가 끝날 때까지 잠깐 기다린다."""
        end = time.monotonic() + 15
        while True:
            found = self.containers()
            states = {k: found[k]["State"]["Status"] for k in ("api", "worker")}
            if set(states.values()) == {"exited"} or time.monotonic() > end:
                return states
            time.sleep(0.5)

    def rollback(self):
        """정상본을 고정하고 잘못된 설정을 적용했다가 보관본으로 되돌린다."""
        self.steps = blocks(self.site / "docs/operations/deploy.md")
        report = self.observe("prepare")["report"]
        for name in ("api", "worker", "web"):
            built = f"{self.project}-{name}"
            self.docker("image", "tag", built, built + ":kept")

        def good():
            self.settings()
            up = self.deploy()
            return {"up": up, "report": self.report(report)} | self.approved()

        self.stages["baseline"] = good()
        password = secrets.token_hex(12)
        wrong = "postgresql+psycopg:/" + f"/d0_api:{password}@db/edupulse_d0"
        for case, change in (
            ("missing", {"D0_MODE": ""}),
            ("password", {"DATABASE_URL": wrong}),
        ):
            self.settings(**change)
            up = self.deploy()
            status = self.status()
            seen = self.approved()
            logs = subprocess.run(
                ["docker", "compose", "logs", "api", "worker"],
                cwd=self.site,
                env=self.env,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            ).stdout
            self.stages[case] = seen | {
                "up": up,
                "status": status,
                "leaked": password.encode() in logs,
            }
            self.stages[case + "_rollback"] = good()

    def judge(self):
        (self.out / "observations.json").write_text(
            json.dumps(
                {"run": self.project, "stages": self.stages}, ensure_ascii=False
            ),
            encoding="utf-8",
        )
        mounts = {
            f"{self.out}": "/out",
            f"{self.site}": "/release:ro",
            f"{self.site / 'tests'}": "/app/tests:ro",
        }
        return subprocess.run(
            [
                *("docker", "compose", "run", "--rm", "--no-deps"),
                *(x for a, b in mounts.items() for x in ("-v", f"{a}:{b}")),
                *("-e", f"DRILL_ID={self.project}"),
                *("-e", "PYTHONPATH=/app:/release/tools"),
                *("-e", "PYTHONDONTWRITEBYTECODE=1"),
                *("api", "python", "-m", "pytest", SUITE, "-q"),
                *("-p", "no:cacheprovider", "--import-mode=importlib"),
                *("-W", "error", "--junitxml=/out/result.xml"),
            ],
            cwd=self.site,
            env=self.env,
        ).returncode

    def clean(self):
        """이 실행이 만든 것만 지우고 남은 것이 없는지 확인한다."""
        label = f"label=com.docker.compose.project={self.project}"
        subprocess.run(
            ["docker", "compose", "down", "-v", "--rmi", "local", "--remove-orphans"],
            cwd=self.site,
            env=self.env,
            check=True,
        )
        # 고정한 꼬리표는 Compose가 만든 이름이 아니라 따로 지운다.
        kept = f"{self.project}-*"
        tags = self.docker(
            "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", kept
        ).split()
        if tags:
            self.docker("image", "rm", *tags)
        for kind, option in (
            ("container", ["-a", "--filter", label]),
            ("volume", ["--filter", label]),
            ("network", ["--filter", label]),
            ("image", [kept]),
        ):
            if self.docker(kind, "ls", "-q", *option):
                raise RuntimeError(f"{self.project} {kind} 정리 실패")
