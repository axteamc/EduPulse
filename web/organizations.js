// GET /config/organizations: 관리자에게만 운영 구성의 기관 ID를 준다(nginx njs).
// 정적 파일이면 로그인하지 않아도 보이므로 API로 계정을 먼저 확인한다.

function reply(r, status, body) {
  r.headersOut["Content-Type"] = "application/json";
  r.headersOut["Cache-Control"] = "no-store";
  r.return(status, body);
}

async function list(r) {
  const me = await r.subrequest("/api/v1/me", { method: "GET" });
  if (me.status !== 200) {
    reply(r, me.status, me.responseText);
    return;
  }
  if (JSON.parse(me.responseText).role !== "ADMIN") {
    reply(r, 403, JSON.stringify({
      code: "FORBIDDEN",
      message: "이 작업을 할 권한이 없습니다.",
      field: null,
      requestId: me.headersOut["X-Request-Id"],
    }));
    return;
  }
  const items = (process.env.ADMIN_ORGS || "").split(",").map((id) => id.trim()).filter(Boolean);
  reply(r, 200, JSON.stringify({ items }));
}

export default { list };
