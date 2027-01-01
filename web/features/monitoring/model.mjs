const statuses = new Map([
  [401, "signed-out"], [403, "forbidden"], [404, "missing"],
  [409, "conflict"], [422, "invalid"], [429, "limited"],
]);

export function usd(amount) {
  if (typeof amount === "string") {
    const [whole, fraction = ""] = amount.split(".");
    return `USD ${whole}.${fraction.padEnd(8, "0")}`;
  }
  return amount === null ? "미산정" : `USD ${amount.toFixed(8)}`;
}

export function usageLabels(usage) {
  return {
    cost: usage.calls === 0 ? "호출 없음" : usd(usage.knownCostUsd),
    unknown: `미산정 ${usage.unknownCostCount}건`,
  };
}

function sessionKey(session) {
  return session && JSON.stringify([
    session.actorId, session.orgId, session.role, session.generation, session.accessToken,
  ]);
}

function emptyView(status) {
  return { status, items: [], usage: null, nextCursor: null, detail: null, busy: false };
}

export function createMonitoring({ getSession, request, publish }) {
  let current = emptyView("idle");
  let filters;
  let screen;
  let controller;
  let displayedKey;

  function display(view) {
    current = view;
    publish(view);
  }

  function suspend() {
    controller?.abort();
    controller = undefined;
    displayedKey = undefined;
    display(emptyView("idle"));
  }

  async function get(path, signal) {
    const response = await request(path, { signal, cache: "no-store" });
    if (!response.ok) throw new Error(statuses.get(response.status) ?? "error");
    // PostgreSQL amounts arrive as decimal JSON numbers. Retain their source for display.
    return JSON.parse(await response.text(), (name, value, context) =>
      (name === "costUsd" || name === "knownCostUsd") && typeof value === "number"
        ? (context?.source ?? value)
        : value);
  }

  async function read(pending, query) {
    controller?.abort();
    const session = getSession();
    if (!session || (screen === "llm-logs" && session.role !== "ADMIN")) {
      suspend();
      display(emptyView(session ? "forbidden" : "signed-out"));
      return;
    }

    const key = sessionKey(session);
    const active = new AbortController();
    controller = active;
    displayedKey = key;
    const path = `/api/v1/orgs/${encodeURIComponent(session.orgId)}`;
    const isCurrent = () => controller === active && key === sessionKey(getSession());
    display(pending);
    try {
      const state = await query(path, active.signal);
      if (isCurrent()) display({ ...state, status: "ready", busy: false });
    } catch (error) {
      if (isCurrent()) {
        const status = [...statuses.values()].includes(error.message) ? error.message : "error";
        display(emptyView(status));
      }
    } finally {
      if (controller === active && !isCurrent()) suspend();
    }
  }

  function load(mode, selection) {
    screen = mode;
    filters = { ...selection };
    return restore();
  }

  function pageQuery(cursor) {
    const params = new URLSearchParams({ from: filters.from, until: filters.until });
    const filterName = screen === "history" ? "reportId" : "generationId";
    if (filters[filterName]) params.set(filterName, filters[filterName]);
    if (cursor) params.set("cursor", cursor);
    return params;
  }

  async function restore() {
    suspend();
    if (!screen) return;
    const period = new URLSearchParams({ from: filters.from, until: filters.until });
    const page = pageQuery();
    const audit = screen === "history";
    await read(emptyView("loading"), async (base, signal) => {
      const [list, usage] = await Promise.all([
        get(`${base}/${audit ? "audit" : "llm-calls"}?${page}`, signal),
        audit ? null : get(`${base}/llm-usage?${period}`, signal),
      ]);
      return { ...emptyView("ready"), items: list.items, nextCursor: list.nextCursor, usage };
    });
  }

  async function more() {
    if (displayedKey !== sessionKey(getSession())) return restore();
    if (!current.nextCursor || current.busy) return;
    const old = current;
    const page = pageQuery(old.nextCursor);
    const endpoint = screen === "history" ? "audit" : "llm-calls";
    await read({ ...old, busy: true }, async (base, signal) => {
      const list = await get(`${base}/${endpoint}?${page}`, signal);
      return { ...old, items: [...old.items, ...list.items], nextCursor: list.nextCursor };
    });
  }

  async function openDelivery(reportId) {
    if (displayedKey !== sessionKey(getSession())) return restore();
    if (screen !== "history" || current.busy || !current.items.some((row) => row.reportId === reportId)) return;
    const old = current;
    await read({ ...old, detail: null, busy: true }, async (base, signal) => {
      const report = await get(`${base}/reports/${encodeURIComponent(reportId)}`, signal);
      const delivery = report.deliveryId
        ? await get(`${base}/deliveries/${encodeURIComponent(report.deliveryId)}`, signal)
        : null;
      return { ...old, detail: { reportId, delivery } };
    });
  }

  return { load, restore, suspend, more, openDelivery };
}
