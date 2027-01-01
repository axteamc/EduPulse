import assert from "node:assert/strict";
import test from "node:test";
import { createMonitoring, usageLabels } from "../../../../web/features/monitoring/model.mjs";

const period = { from: "2026-01-01T00:00:00Z", until: "2026-01-02T00:00:00Z" };
const admin = { actorId: "admin", orgId: "O1", role: "ADMIN" };
const json = (data) => Response.json(data);

test("G2 cost summaries distinguish null, zero, and exact amounts", async () => {
  assert.deepEqual(usageLabels({ calls: 2, knownCostUsd: 0, unknownCostCount: 1 }), {
    cost: "USD 0.00000000", unknown: "미산정 1건",
  });
  assert.deepEqual(usageLabels({ calls: 2, knownCostUsd: 0, unknownCostCount: 0 }), {
    cost: "USD 0.00000000", unknown: "미산정 0건",
  });
  assert.equal(usageLabels({ calls: 0, knownCostUsd: 0, unknownCostCount: 0 }).cost, "호출 없음");
  let view;
  const request = async (path) => path.includes("/llm-usage?")
    ? new Response('{"calls":1,"knownCostUsd":100000000000.00000001,"unknownCostCount":0}')
    : json({ items: [], nextCursor: null });
  const model = createMonitoring({ getSession: () => admin, request, publish: (next) => { view = next; } });
  await model.load("llm-logs", period);
  assert.equal(usageLabels(view.usage).cost, "USD 100000000000.00000001");
});

test("G3 restored page rechecks permissions and discards a late response", async () => {
  let session = admin;
  let resolvePage;
  let resolveUsage;
  let mode = "allow";
  const updates = [];
  const request = (path) => {
    if (mode === "deny") return Promise.resolve(new Response(null, { status: 403 }));
    if (mode === "pending") {
      return new Promise((resolve) => {
        if (path.includes("/llm-calls?")) resolvePage = resolve;
        else resolveUsage = resolve;
      });
    }
    return Promise.resolve(path.includes("/llm-calls?")
      ? json({ items: [{ id: "previous-log" }], nextCursor: null })
      : json({ calls: 1, knownCostUsd: 0, unknownCostCount: 0 }));
  };
  const model = createMonitoring({ getSession: () => session, request, publish: (view) => updates.push(view) });
  await model.load("llm-logs", period);
  assert.equal(updates.at(-1).items[0].id, "previous-log");
  mode = "pending";
  const late = model.restore();
  assert.deepEqual(updates.at(-1).items, []);
  mode = "deny";
  await model.restore();
  assert.equal(updates.at(-1).status, "forbidden");
  resolvePage(json({ items: [{ id: "late-log" }], nextCursor: null }));
  resolveUsage(json({ calls: 1, knownCostUsd: 0, unknownCostCount: 0 }));
  await late;
  assert.deepEqual(updates.at(-1).items, []);
  assert.equal(updates.at(-1).usage, null);
  session = { ...admin, role: "REQUESTER" };
  await model.restore();
  assert.equal(updates.at(-1).status, "forbidden");
});
