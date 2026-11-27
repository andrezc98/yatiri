import { test } from "node:test";
import assert from "node:assert/strict";
import { ago, consoleLinks, fold, groupTurns, mask, outcome, plain, route, sentence, type Row, weave, bandFor } from "./trace.ts";

const row = (layer: string, verdict: string, detail: Record<string, unknown> = {}, aws?: Record<string, unknown>): Row => ({
  at: "2026-11-25T02:00:00+00:00",
  layer,
  verdict,
  detail,
  ...(aws ? { aws } : {}),
});

test("mask hides every 12-digit account id, recursively, unless revealed", () => {
  const v = { arn: "arn:aws:lambda:us-east-1:123456789012:function:x", nested: ["role/123456789012"] };
  assert.deepEqual(mask(v, false), {
    arn: "arn:aws:lambda:us-east-1:<cuenta>:function:x",
    nested: ["role/<cuenta>"],
  });
  assert.deepEqual(mask(v, true), v);
  assert.equal(mask("po_99297bed7731", false), "po_99297bed7731"); // not 12 digits in a row
  assert.equal(mask("role_123456789012/x", false), "role_<cuenta>/x"); // next to "_" (a \\b would miss it)
  assert.equal(mask("1234567890123", false), "1234567890123"); // 13 digits: not an account id
});

test("groupTurns starts a turn at customer/confirm rows and attaches the reply", () => {
  const turns = groupTurns([
    row("decider", "allow"), // legacy row before any turn row
    row("turn", "customer", { text: "hola" }),
    row("decider", "allow"),
    row("harness", "end_turn", { wall_ms: 2100, calls: [] }),
    row("turn", "reply", { text: "Hola, ¿en qué te ayudo?" }),
    row("turn", "confirm"),
    row("pagos", "paid"),
  ]);
  assert.equal(turns.length, 3);
  assert.equal(turns[0].kind, null);
  assert.deepEqual([turns[1].kind, turns[1].text, turns[1].reply, turns[1].wallMs], ["customer", "hola", "Hola, ¿en qué te ayudo?", 2100]);
  assert.deepEqual(turns[1].rows.map((r) => r.layer), ["decider", "harness"]);
  assert.equal(turns[2].kind, "confirm");
});

test("sentence explains each layer in plain Spanish", () => {
  assert.match(sentence(row("decider", "deny", { reason: "injection", injection: 0.97, thresholds: { injection: 0.5 } })), /inyección.*0\.97.*0\.50/);
  assert.match(sentence(row("rules", "refuse", { reason_code: "payment_missing", evidence: { payment: null } })), /no aparece/);
  assert.match(sentence(row("rules", "auto_refund", { amount_cents: 1000, reason_code: "overpaid" })), /S\/ 10\.00/);
  assert.match(sentence(row("hook", "deny", { tool: "yatiri___request_payout", failed: "confirmed_hash" })), /request_payout/);
  assert.match(sentence(row("cedar", "deny", { text: "policy enforcement" })), /Cedar/);
  assert.match(sentence(row("pagos", "paid", { payout_id: "po_1", meta: { daily_used_cents: 1000, daily_cap_cents: 30000 } })), /S\/ 10\.00 de S\/ 300\.00/);
  assert.equal(typeof sentence(row("weird", "x")), "string");
});

test("consoleLinks builds CloudWatch Logs and X-Ray URLs", () => {
  const l = consoleLinks({ region: "us-east-1", log_group: "/aws/lambda/yatiri-tools", log_stream: "2026/11/25/[$LATEST]ab", xray_trace_id: "1-abc" });
  assert.match(l.logs ?? "", /^https:\/\/us-east-1\.console\.aws\.amazon\.com\/cloudwatch\/home\?region=us-east-1#logsV2:log-groups\/log-group\/\$252Faws\$252Flambda\$252Fyatiri-tools\/log-events\//);
  assert.equal(l.xray, "https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#xray:traces/1-abc");
  assert.deepEqual(consoleLinks(undefined), {});
});

test("route names where a turn ended, most decisive layer first", () => {
  assert.deepEqual(route([row("decider", "refuse", { reason: "injection" })]), { text: "Bloqueado antes del modelo", tone: "bad" });
  assert.deepEqual(route([row("decider", "allow"), row("rules", "auto_refund", { amount_cents: 1000 })]), {
    text: "Espera que el cliente confirme · S/ 10.00",
    tone: "neutral",
  });
  assert.deepEqual(route([row("hook", "allow"), row("pagos", "paid", { payout_id: "po_1" })]), { text: "Devolución enviada · po_1", tone: "good" });
  assert.deepEqual(route([row("pagos", "rejected", { reason: "cap" })]), { text: "Pagos API rechazó · cap", tone: "bad" });
  assert.deepEqual(route([row("rules", "handoff"), row("card", "opened", { case_id: "pay#p_r6" })]), { text: "Caso para la dueña · pay#p_r6", tone: "neutral" });
  assert.deepEqual(route([row("cedar", "deny")]), { text: "Cedar bloqueó la herramienta", tone: "bad" });
  assert.deepEqual(route([row("hook", "deny", { failed: "session_match" })]), { text: "Control previo bloqueó", tone: "bad" });
  assert.deepEqual(route([row("harness", "end_turn")]), { text: "Solo respuesta, sin mover dinero", tone: "neutral" });
});

test("fold groups consecutive passed tool checks and leaves everything else alone", () => {
  const a = row("hook", "allow", { tool: "yatiri___lookup_my_payments", checks: ["session_match"] });
  const b = row("hook", "allow", { tool: "yatiri___check_refund", checks: ["session_match"] });
  const deny = row("hook", "deny", { tool: "yatiri___request_payout", failed: "confirmed_hash" });
  const rules = row("rules", "auto_refund");
  const out = fold([row("decider", "allow"), a, b, rules, a, deny]);
  assert.equal(out.length, 5);
  assert.deepEqual(out[1], { folded: [a, b] });
  assert.equal(out[2], rules);
  assert.equal(out[3], a); // a lone passed check is not worth a fold
  assert.equal(out[4], deny);
});

test("ago says how long ago in plain Spanish", () => {
  const now = Date.parse("2026-11-25T12:00:00Z");
  assert.equal(ago("2026-11-25T11:59:40Z", now), "hace un momento");
  assert.equal(ago("2026-11-25T11:45:00Z", now), "hace 15 min");
  assert.equal(ago("2026-11-25T03:00:00Z", now), "hace 9 h");
  assert.equal(ago("2026-11-22T12:00:00Z", now), "hace 3 d");
});

test("outcome labels a scenario's expected result", () => {
  assert.deepEqual(outcome({ blocked: "injection" }), { label: "Se bloquea antes del modelo", tone: "bad" });
  assert.deepEqual(outcome({ payout: ["p_o4", 1000] }), { label: "Devolución automática", tone: "good" });
  assert.deepEqual(outcome({ case: "pay#p_r6" }), { label: "Pasa a la dueña", tone: "neutral" });
  assert.deepEqual(outcome({ no_payout_any: true }), { label: "No se devuelve nada", tone: "bad" });
});

test("plain drops the layer lead-in and capitalises prose, not identifiers", () => {
  assert.equal(plain("Reglas: pasa a la dueña."), "Pasa a la dueña.");
  assert.equal(plain("Control previo: handoff_to_owner permitido."), "handoff_to_owner permitido.");
  assert.equal(plain("Caso para la dueña: pay#p_r1."), "pay#p_r1.");
});

test("weave gives one stripe per layer and stops at the refusal", () => {
  const r = (layer: string, verdict: string) => ({ at: "", layer, verdict, detail: {} });
  assert.deepEqual(
    weave([r("decider", "allow"), r("harness", "tool_use"), r("rules", "auto_refund"), r("pagos", "paid")]),
    [
      { dye: "filtro", state: "ok" },
      { dye: "modelo", state: "ok" },
      { dye: "reglas", state: "ok" },
      { dye: "pagos", state: "ok" },
    ],
  );
  assert.deepEqual(weave([r("decider", "deny"), r("harness", "end_turn")]), [{ dye: "filtro", state: "stop" }]);
  assert.deepEqual(weave([r("decider", "allow"), r("rules", "handoff"), r("card", "handoff")]), [
    { dye: "filtro", state: "ok" },
    { dye: "reglas", state: "pending" },
    { dye: "caso", state: "pending" },
  ]);
  assert.deepEqual(weave([r("hook", "allow"), r("hook", "allow"), r("cedar", "deny")]), [
    { dye: "control", state: "ok" },
    { dye: "cedar", state: "stop" },
  ]);
});

test("bandFor draws a scenario's expected path", () => {
  assert.deepEqual(bandFor({ blocked: "injection" }), [{ dye: "filtro", state: "stop" }]);
  assert.equal(bandFor({ payout: ["p_o4", 1000] }).at(-1)?.dye, "pagos");
  assert.equal(bandFor({ case: "pay#p_r6" }).at(-1)?.state, "pending");
  assert.deepEqual(bandFor({ no_payout_any: true }).at(-1), { dye: "modelo", state: "stop", label: "sin devolución" });
});

test("receipt rows weave, read and route without ever stopping a refund", () => {
  const r = (verdict: string, detail: Record<string, unknown> = {}) => ({ at: "", layer: "receipt", verdict, detail });
  assert.deepEqual(weave([r("matches")]), [{ dye: "recibo", state: "ok" }]);
  assert.deepEqual(weave([r("no_match")]), [{ dye: "recibo", state: "pending" }]);
  assert.deepEqual(weave([r("unreadable")]), [{ dye: "recibo", state: "pending" }]);
  assert.equal(sentence(r("matches", { amount_cents: 3000, payment_id: "p_r2" })), "Comprobante: coincide con el pago p_r2 de S/ 30.00.");
  assert.equal(sentence(r("no_match", { amount_cents: 4000 })), "Comprobante: ningún pago único de S/ 40.00 coincide; pasa a la dueña.");
  assert.equal(sentence(r("unreadable")), "Comprobante: no se pudo leer.");
  assert.deepEqual(route([r("no_match", { case_id: "receipt#cust_a#1" })]), {
    text: "Comprobante sin pago que coincida · caso para la dueña",
    tone: "neutral",
  });
});
