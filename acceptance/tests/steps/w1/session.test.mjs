import assert from "node:assert/strict";
import test from "node:test";
import { createSessionStore } from "../../../../web/features/auth/session.ts";
import { createRequest } from "../../../../web/shared/http/client.ts";

const EXPIRES = "2026-01-01T00:15:00Z";
const ISSUED = "Thu, 01 Jan 2026 00:00:00 GMT";
const accounts = {
  m: { id: "00000000-0000-4000-8000-00000000000a", orgId: null, role: "ADMIN" },
  r: { id: "00000000-0000-4000-8000-00000000000b", orgId: "O2", role: "REQUESTER" },
};

function setup() {
  let clock = 0;
  const timers = new Map();
  const calls = [];
  const store = createSessionStore({
    now: () => clock,
    setTimer: (run, delay) => {
      const id = timers.size + 1;
      timers.set(id, { run, at: clock + delay });
      return id;
    },
    clearTimer: (id) => timers.delete(id),
    fetch: async (_path, init) => {
      const { email } = JSON.parse(init.body);
      return Response.json(
        { accessToken: `token-${email}`, expiresAt: EXPIRES, account: accounts[email] },
        { headers: { Date: ISSUED } },
      );
    },
  });
  const request = createRequest(store, (path, init) =>
    new Promise((resolve, reject) => {
      calls.push({ path, init, resolve });
      init.signal.addEventListener("abort", () => reject(init.signal.reason));
    }));
  return { store, request, calls, timers, tick: (ms) => { clock += ms; } };
}

test("T1 expiry clears the token at the server deadline even if the timer slept", async () => {
  const { store, request, calls, timers, tick } = setup();
  await store.signIn("r", "pw");
  assert.deepEqual([...timers.values()].map((t) => t.at), [900_000]);
  tick(899_999);
  store.check();
  assert.equal(store.getSession().accessToken, "token-r");
  tick(1);
  await assert.rejects(request("/api/v1/me"), { status: 401 });
  assert.equal(calls.length, 0);
  assert.equal(store.getSession(), null);
  assert.equal(store.getState().ended, "expired");
});

test("T2 the token is sent only to this app", async () => {
  const { store, request, calls } = setup();
  await store.signIn("r", "pw");
  for (const path of ["https://evil.example/api/v1/me", "//evil.example/api/v1/", "/_d0/x", "api/v1/me"]) {
    await assert.rejects(request(path), TypeError);
  }
  assert.equal(calls.length, 0);
  const pending = request("/api/v1/me");
  assert.equal(calls[0].init.headers.get("Authorization"), "Bearer token-r");
  calls[0].resolve(new Response(null, { status: 403 }));
  assert.equal((await pending).status, 403);
  assert.notEqual(store.getSession(), null);
  assert.throws(() => store.selectOrg("O1"));
  assert.equal(store.getSession().orgId, "O2");
});

test("T3 switching organization aborts and discards the previous response", async () => {
  const { store, request, calls } = setup();
  await store.signIn("m", "pw");
  store.selectOrg("O1");
  const seen = [];
  const unsubscribe = store.subscribe(() => seen.push(store.getSession()?.orgId));
  const late = request("/api/v1/orgs/O1/reports");
  const before = store.getSession().generation;
  store.selectOrg("O2");
  assert.equal(calls[0].init.signal.aborted, true);
  await assert.rejects(late, { name: "AbortError" });
  assert.deepEqual(seen, ["O2"]);
  assert.ok(store.getSession().generation > before);
  unsubscribe();
});

test("T3 a response that ignored the abort is still discarded", async () => {
  const { store } = setup();
  let finish;
  const request = createRequest(store, () => new Promise((resolve) => { finish = resolve; }));
  await store.signIn("m", "pw");
  store.selectOrg("O1");
  const late = request("/api/v1/orgs/O1/reports");
  store.selectOrg("O2");
  // 이전 기관 요청의 늦은 401이 지금 세션을 끝내면 안 된다.
  finish(new Response(null, { status: 401 }));
  await assert.rejects(late, { name: "AbortError" });
  assert.equal(store.getSession().orgId, "O2");
});

test("T3 a login answer that arrives after a newer login is ignored", async () => {
  const answers = [];
  const store = createSessionStore({
    now: () => 0,
    setTimer: () => 1,
    clearTimer: () => {},
    fetch: () => new Promise((resolve) => { answers.push(resolve); }),
  });
  const reply = (name) => Response.json(
    { accessToken: name, expiresAt: EXPIRES, account: accounts[name] }, { headers: { Date: ISSUED } });
  const first = store.signIn("m", "pw");
  const second = store.signIn("r", "pw");
  answers[1](reply("r"));
  await second;
  answers[0](reply("m"));
  await assert.rejects(first, { name: "AbortError" });
  assert.equal(store.getSession().accessToken, "r");
});
