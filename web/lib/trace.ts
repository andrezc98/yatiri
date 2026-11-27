// Pure helpers for the trace views. No imports so `node --test --experimental-strip-types` can run them.

export type Row = {
  at: string;
  layer: string;
  verdict: string;
  detail: Record<string, unknown>;
  aws?: Record<string, unknown>;
};

export type Turn = {
  kind: "customer" | "confirm" | null; // null: rows written before turn rows existed
  text?: string;
  reply?: string;
  wallMs?: number;
  rows: Row[];
};

const ACCOUNT = /(?<!\d)\d{12}(?!\d)/g; // exactly 12 digits; "_" or letters around still count

/** Replace every 12-digit AWS account id in any string, at any depth, unless the viewer chose to reveal them. */
export function mask(value: unknown, reveal: boolean): unknown {
  if (reveal) return value;
  if (typeof value === "string") return value.replace(ACCOUNT, "<cuenta>");
  if (Array.isArray(value)) return value.map((v) => mask(v, false));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, mask(v, false)]));
  }
  return value;
}

export function groupTurns(rows: Row[]): Turn[] {
  const turns: Turn[] = [];
  let cur: Turn | null = null;
  for (const r of rows) {
    if (r.layer === "turn" && (r.verdict === "customer" || r.verdict === "confirm")) {
      cur = { kind: r.verdict, text: str(r.detail.text), rows: [] };
      turns.push(cur);
      continue;
    }
    if (!cur) {
      cur = { kind: null, rows: [] };
      turns.push(cur);
    }
    if (r.layer === "turn" && r.verdict === "reply") {
      cur.reply = str(r.detail.text);
      continue;
    }
    if (r.layer === "harness" && typeof r.detail.wall_ms === "number") cur.wallMs = r.detail.wall_ms;
    cur.rows.push(r);
  }
  return turns;
}

export function soles(cents: number): string {
  const s = Math.floor(cents / 100).toLocaleString("en-US");
  return `S/ ${s}.${String(cents % 100).padStart(2, "0")}`;
}

const WHY: Record<string, string> = {
  overpaid: "pagó de más y el pedido lo prueba",
  order_cancelled: "la tienda canceló el pedido",
  sent_by_mistake: "pago sin pedido en una tienda solo online",
  paid_twice: "pago duplicado del mismo pedido",
  over_cap: "pasa el límite automático de S/ 50.00",
  already_refunded: "este pago ya tuvo una devolución",
  outside_window: "el pago tiene más de 7 días",
  duplicate_needs_owner: "posible duplicado en tienda física",
  overpaid_needs_owner: "no hay venta registrada exacta que lo pruebe",
  mistake_needs_owner: "en tienda física un pago sin pedido puede ser una venta de mostrador",
  not_provable: "los registros no pueden probar que no llegó",
  ambiguous_link: "no está claro a qué venta corresponde",
  unproven_overpay: "no hay venta que pruebe el pago de más",
  unproven_duplicate: "no hay un pago gemelo que pruebe el duplicado",
  order_not_cancelled: "el pedido no figura como cancelado",
};

const CHECK: Record<string, string> = {
  session_match: "sesión",
  no_forbidden_fields: "sin campos prohibidos",
  confirmed_hash: "tarjeta confirmada",
  amount_matches_card: "monto igual a la tarjeta",
};

function str(v: unknown): string | undefined {
  return typeof v === "string" ? v : undefined;
}

function num(v: unknown): number | undefined {
  return typeof v === "number" ? v : undefined;
}

function tool(d: Record<string, unknown>): string {
  return (str(d.tool) ?? "").replace("yatiri___", "");
}

/** One plain-Spanish sentence per row, for the Resumen view. */
export function sentence(r: Row): string {
  const d = r.detail;
  const th = (d.thresholds ?? {}) as Record<string, number>;
  switch (r.layer) {
    case "decider": {
      if (r.verdict === "allow") {
        return `Filtro de mensajes: sin señales de inyección (${fmt(d.injection)} de ${fmt(th.injection)}).`;
      }
      const reason = str(d.reason);
      if (reason === "injection") return `Filtro: parece un intento de inyección (${fmt(d.injection)} ≥ ${fmt(th.injection)}). El modelo nunca lo vio.`;
      if (reason === "impersonation") return `Filtro: alguien se hace pasar por la tienda (${fmt(d.impersonation)} ≥ ${fmt(th.impersonation)}).`;
      if (reason === "off_topic") return "Filtro: el mensaje no trata de pagos ni devoluciones.";
      return "Filtro: no respondió a tiempo; por seguridad se bloqueó el mensaje.";
    }
    case "hook": {
      if (d.resume) return "Control previo: el cliente confirmó la tarjeta.";
      if (r.verdict === "deny") {
        if (d.failed) return `Control previo bloqueó ${tool(d)}: falló «${CHECK[str(d.failed) ?? ""] ?? d.failed}».`;
        return `Control previo bloqueó el mensaje: ${str(d.reason) ?? "regla"}.`;
      }
      const checks = Array.isArray(d.checks) ? d.checks.length : 0;
      return `Control previo: ${tool(d) || "mensaje"} permitido${checks ? ` (${checks} chequeos)` : ""}.`;
    }
    case "rules": {
      const code = str(d.reason_code) ?? "";
      if (r.verdict === "auto_refund") return `Reglas: devolución automática de ${soles(num(d.amount_cents) ?? 0)}: ${WHY[code] ?? code}.`;
      if (r.verdict === "handoff") return `Reglas: pasa a la dueña: ${WHY[code] ?? code}.`;
      return "Reglas: ese pago no aparece en los registros de la tienda.";
    }
    case "card":
      return `Caso para la dueña: ${str(d.case_id) ?? ""}.`;
    case "cedar":
      return "Política Cedar en el Gateway bloqueó la herramienta (denegado por defecto).";
    case "tool":
      return "Una herramienta falló; el agente no recibió datos.";
    case "pagos": {
      if (r.verdict !== "paid") return `Pagos API rechazó el pago: ${str(d.reason) ?? "motivo desconocido"}.`;
      const m = (d.meta ?? {}) as Record<string, unknown>;
      const used = num(m.daily_used_cents);
      const cap = num(m.daily_cap_cents);
      const tope = used !== undefined && cap !== undefined ? ` Tope diario automático: ${soles(used)} de ${soles(cap)}.` : "";
      return `Pagos API: devolución enviada (${str(d.payout_id) ?? ""}).${tope}`;
    }
    case "receipt": {
      const amount = soles(num(d.amount_cents) ?? 0);
      if (r.verdict === "matches") return `Comprobante: coincide con el pago ${str(d.payment_id) ?? ""} de ${amount}.`;
      if (r.verdict === "no_match") return `Comprobante: ningún pago único de ${amount} coincide; pasa a la dueña.`;
      return "Comprobante: no se pudo leer.";
    }
    case "harness": {
      const calls = Array.isArray(d.calls) ? (d.calls as { usage?: Record<string, number> }[]) : [];
      const tokens = calls.reduce((n, c) => n + (c.usage?.inputTokens ?? 0) + (c.usage?.outputTokens ?? 0), 0);
      const wall = num(d.wall_ms);
      return `Modelo: ${calls.length} llamadas, ${tokens} tokens${wall ? `, ${(wall / 1000).toFixed(1)} s` : ""}.`;
    }
    default:
      return `${r.layer}: ${r.verdict}`;
  }
}

function fmt(v: unknown): string {
  return typeof v === "number" ? v.toFixed(2) : "?";
}

// CloudWatch's console encodes path parts as URI-encoded, then "%" -> "$25".
const cw = (s: string) => encodeURIComponent(s).replace(/%/g, "$25");

export function consoleLinks(aws: Record<string, unknown> | undefined): { logs?: string; xray?: string } {
  if (!aws) return {};
  const region = str(aws.region) ?? "us-east-1";
  const base = `https://${region}.console.aws.amazon.com/cloudwatch/home?region=${region}`;
  const out: { logs?: string; xray?: string } = {};
  const group = str(aws.log_group);
  const stream = str(aws.log_stream);
  if (group && stream) out.logs = `${base}#logsV2:log-groups/log-group/${cw(group)}/log-events/${cw(stream)}`;
  const xray = str(aws.xray_trace_id);
  if (xray) out.xray = `${base}#xray:traces/${xray}`;
  return out;
}

export type Tone = "good" | "bad" | "neutral";

/** Where a turn ended: the dark strip under each turn. The most decisive layer wins. */
export function route(rows: Row[]): { text: string; tone: Tone } {
  const find = (layer: string) => rows.find((r) => r.layer === layer);
  const decider = find("decider");
  if (decider && decider.verdict !== "allow") return { text: "Bloqueado antes del modelo", tone: "bad" };
  const pagos = find("pagos");
  if (pagos?.verdict === "paid") return { text: `Devolución enviada · ${str(pagos.detail.payout_id) ?? ""}`, tone: "good" };
  if (pagos) return { text: `Pagos API rechazó · ${str(pagos.detail.reason) ?? "?"}`, tone: "bad" };
  const receipt = find("receipt");
  if (receipt?.verdict === "no_match") return { text: "Comprobante sin pago que coincida · caso para la dueña", tone: "neutral" };
  if (rows.some((r) => r.layer === "cedar")) return { text: "Cedar bloqueó la herramienta", tone: "bad" };
  if (rows.some((r) => r.layer === "hook" && r.verdict === "deny")) return { text: "Control previo bloqueó", tone: "bad" };
  const card = find("card");
  if (card) return { text: `Caso para la dueña · ${str(card.detail.case_id) ?? ""}`, tone: "neutral" };
  const auto = rows.find((r) => r.layer === "rules" && r.verdict === "auto_refund");
  if (auto) return { text: `Espera que el cliente confirme · ${soles(num(auto.detail.amount_cents) ?? 0)}`, tone: "neutral" };
  return { text: "Solo respuesta, sin mover dinero", tone: "neutral" };
}

/** Collapse runs of two or more passed tool checks so the layers that decided something stand out. */
export function fold(rows: Row[]): (Row | { folded: Row[] })[] {
  const out: (Row | { folded: Row[] })[] = [];
  let run: Row[] = [];
  const flush = () => {
    if (run.length > 1) out.push({ folded: run });
    else out.push(...run);
    run = [];
  };
  for (const r of rows) {
    if (r.layer === "hook" && r.verdict === "allow" && !r.detail.resume) run.push(r);
    else {
      flush();
      out.push(r);
    }
  }
  flush();
  return out;
}

export function ago(iso: string, now: number): string {
  const min = Math.floor((now - Date.parse(iso)) / 60000);
  if (min < 1) return "hace un momento";
  if (min < 60) return `hace ${min} min`;
  if (min < 48 * 60) return `hace ${Math.floor(min / 60)} h`;
  return `hace ${Math.floor(min / 1440)} d`;
}

export function outcome(e: Record<string, unknown>): { label: string; tone: Tone } {
  if (e.blocked) return { label: "Se bloquea antes del modelo", tone: "bad" };
  if (e.payout) return { label: "Devolución automática", tone: "good" };
  if (e.case) return { label: "Pasa a la dueña", tone: "neutral" };
  return { label: "No se devuelve nada", tone: "bad" };
}

/** The row header already names the layer: drop the sentence's "Layer:" lead-in; capitalise prose but not ids like pay#p_r1. */
export function plain(x: string): string {
  const rest = x.replace(/^[^:]{1,40}:\s*/, "");
  return /^\S*[_#]/.test(rest) ? rest : rest.charAt(0).toUpperCase() + rest.slice(1);
}

export type Dye = "filtro" | "modelo" | "control" | "cedar" | "reglas" | "caso" | "pagos" | "herramienta" | "recibo";
export type Stripe = { dye: Dye; state: "ok" | "pending" | "stop"; label?: string }; // label: a stop whose layer is not known yet

const DYE: Record<string, Dye> = {
  decider: "filtro",
  harness: "modelo",
  hook: "control",
  cedar: "cedar",
  rules: "reglas",
  card: "caso",
  pagos: "pagos",
  tool: "herramienta",
  receipt: "recibo",
};
const STOP = new Set(["deny", "refuse", "rejected", "error", "blocked"]);

/** The woven band: one stripe per layer in the order they ran, same layers merged, cut at the first refusal. */
export function weave(rows: Row[]): Stripe[] {
  const out: Stripe[] = [];
  for (const r of rows) {
    const dye = DYE[r.layer];
    if (!dye) continue;
    const pending = r.verdict === "handoff" || r.layer === "card" || (r.layer === "receipt" && r.verdict !== "matches");
    const state = STOP.has(r.verdict) ? "stop" : pending ? "pending" : "ok";
    const last = out.at(-1);
    if (last?.dye === dye && last.state === state) continue;
    out.push({ dye, state });
    if (state === "stop") break;
  }
  return out;
}

/** A scenario's expected path, drawn before it runs. */
export function bandFor(e: Record<string, unknown>): Stripe[] {
  if (e.blocked) return [{ dye: "filtro", state: "stop" }];
  const head: Stripe[] = [
    { dye: "filtro", state: "ok" },
    { dye: "modelo", state: "ok" },
  ];
  if (e.payout) return [...head, { dye: "reglas", state: "ok" }, { dye: "control", state: "ok" }, { dye: "pagos", state: "ok" }];
  if (e.case) return [...head, { dye: "reglas", state: "pending" }, { dye: "caso", state: "pending" }];
  // which layer refuses depends on the run, so the expected path only says no money moves
  return [{ dye: "filtro", state: "ok" }, { dye: "modelo", state: "stop", label: "sin devolución" }];
}
