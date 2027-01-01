"""06 정의서의 독립 기대표와 배포 계약 대조."""

from dataclasses import dataclass

import yaml

from tests.support.http import SPEC

ROLES = dict(R="REQUESTER", P="APPROVER", M="ADMIN")
BASE = """
login POST /auth/login - 200
me GET /me RPM 200
upload POST /batches R 202
batches GET /batches RPM 200
batch GET /batches/{batchId} RPM 200
quality GET /batches/{batchId}/quality RPM 200
issues GET /batches/{batchId}/issues RM 200
weekly GET /analytics/weekly RPM 200
courses GET /analytics/courses RPM 200
risks GET /analytics/risks RPM 200
recipients GET /recipients RPM 200
generate POST /generations R 202
generation GET /generations/{generationId} RPM 200
reports GET /reports RPM 200
report GET /reports/{reportId} RPM 200
edit PATCH /reports/{reportId} RP 200
submit POST /reports/{reportId}/submit R 200
approve POST /reports/{reportId}/approve P 200
reject POST /reports/{reportId}/reject P 200
clone POST /reports/{reportId}/clone R 201
send POST /reports/{reportId}/send P 202
delivery GET /deliveries/{deliveryId} RPM 200
retry POST /deliveries/{deliveryId}/retry P 202
reconcile POST /deliveries/{deliveryId}/reconcile M 200
audit GET /audit RPM 200
calls GET /llm-calls M 200
usage GET /llm-usage M 200
"""
EXTENSIONS = """
diagnostics GET /analytics/diagnostics RPM 200
diagnosticSummary GET /analytics/diagnostics/summary RPM 200
auditSummary GET /audit/summary RPM 200
assignments GET /assignments RPM 200
lessons GET /analytics/lessons RPM 200
questions GET /questions R 200
support GET /support RP 200
home GET /home RP 200
"""


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    protected: bool
    roles: frozenset
    org: bool


def expected():
    table = {}
    for group, count in [(BASE, 27), (EXTENSIONS, 8)]:
        lines = group.strip().splitlines()
        assert len(lines) == count
        for line in lines:
            name, method, suffix, letters, status = line.split()
            org = name not in {"login", "me"}
            path = "/api/v1" + ("/orgs/{orgId}" if org else "") + suffix
            roles = frozenset(ROLES[k] for k in letters.strip("-"))
            table[name] = Route(method, path, name != "login", roles, org), int(status)
    assert len(table) == 35
    return table


class UniqueLoader(yaml.SafeLoader):
    """중복 경로나 메서드가 YAML 파싱 중 덮어써지지 않게 한다."""

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        assert len(result) == len(node.value), node.start_mark.line
        return result


def load():
    return yaml.load(SPEC.read_text(encoding="utf8"), Loader=UniqueLoader)


def extract(spec):
    bearer = spec["components"]["securitySchemes"].get("bearer", {})
    assert bearer.get("type") == "http" and bearer.get("scheme") == "bearer"
    result = {}
    seen = set()
    for suffix, item in spec["paths"].items():
        servers = item.get("servers", spec["servers"])
        for verb, op in item.items():
            method = verb.upper()
            if method not in "GET PUT POST DELETE OPTIONS HEAD PATCH TRACE".split():
                continue
            name = op.get("operationId")
            assert name and name not in result, name
            effective = op.get("servers", servers)
            assert effective and all(s.get("url") == "/api/v1" for s in effective), name
            path = effective[0]["url"] + suffix
            assert (method, path) not in seen, (method, path)
            seen.add((method, path))
            roles = op.get("x-roles")
            assert isinstance(roles, list) and len(set(roles)) == len(roles), name
            security = op.get("security", spec.get("security"))
            assert security in ([], [{"bearer": []}]), name
            result[name] = Route(
                method,
                path,
                bool(security),
                frozenset(roles),
                suffix.startswith("/orgs/{orgId}/"),
            )
    assert result == {k: v for k, (v, _) in expected().items()}
    return result
