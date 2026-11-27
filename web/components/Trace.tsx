"use client";

import { useEffect, useState } from "react";
import { BFF } from "@/lib/sse";
import { type Row, type Turn, consoleLinks, fold, groupTurns, mask, plain, route, sentence, soles, weave } from "@/lib/trace";
import { Legend, Weave } from "./Weave";
import { Evidence } from "./Evidence";
import s from "./Trace.module.css";

type Mode = "resumen" | "tecnico" | "aws";
const MODES: { id: Mode; label: string }[] = [
  { id: "resumen", label: "Resumen" },
  { id: "tecnico", label: "Técnico" },
  { id: "aws", label: "AWS" },
];

const LAYER: Record<string, string> = {
  decider: "Filtro de mensajes",
  hook: "Control previo",
  cedar: "Política Cedar",
  rules: "Reglas de la tienda",
  card: "Caso para la dueña",
  pagos: "Pagos API",
  harness: "Modelo",
  tool: "Herramienta",
  receipt: "Comprobante",
};
const DYE_OF: Record<string, string> = { decider: "filtro", harness: "modelo", hook: "control", cedar: "cedar", rules: "reglas", card: "caso", pagos: "pagos", receipt: "recibo" };
const SAY: Record<string, string> = {
  allow: "permitido",
  deny: "bloqueado",
  blocked: "bloqueado",
  auto_refund: "devolución automática",
  handoff: "pasa a la dueña",
  refuse: "rechazado",
  rejected: "rechazado",
  paid: "pagado",
  tool_use: "pidió datos",
  end_turn: "respondió",
  error: "falló",
  matches: "coincide",
  no_match: "sin pago",
  unreadable: "ilegible",
};
const BAD = new Set(["deny", "refuse", "rejected", "error", "blocked"]);
const GOOD = new Set(["allow", "auto_refund", "paid"]);

function tone(r: Row) {
  return BAD.has(r.verdict) ? s.bad : GOOD.has(r.verdict) ? s.good : s.neutral;
}

function read<T>(key: string, fallback: T, store: () => Storage): T {
  try {
    const v = store().getItem(key);
    return v === null ? fallback : (JSON.parse(v) as T);
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown, store: () => Storage) {
  try {
    store().setItem(key, JSON.stringify(value));
  } catch {
    /* private mode: fine, just not remembered */
  }
}

export function Trace({ sessionId }: { sessionId: string | null }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [mode, setMode] = useState<Mode>("resumen");
  const [reveal, setReveal] = useState(false);
  const [pw, setPw] = useState("");
  const [draft, setDraft] = useState("");
  const [status, setStatus] = useState<"idle" | "auth" | "error" | "ok">("idle");

  useEffect(() => {
    // after hydration (the server render has no storage); next tick keeps the effect free of synchronous setState
    const t = setTimeout(() => {
      setMode(read<Mode>("yatiri-trace-mode", "resumen", () => localStorage));
      setPw(read<string>("yatiri-operator", "", () => sessionStorage));
    }, 0);
    return () => clearTimeout(t);
  }, []);

  useEffect(() => {
    if (!sessionId || !pw) return;
    let live = true;
    const tick = async () => {
      try {
        const res = await fetch(`${BFF}/api/trace/${sessionId}`, {
          headers: { authorization: `Basic ${btoa(`operator:${pw}`)}` },
        });
        if (!live) return;
        if (res.status === 401) {
          setStatus("auth");
          setPw("");
          write("yatiri-operator", "", () => sessionStorage);
          return;
        }
        const data: unknown = res.ok ? await res.json() : null;
        if (!live) return; // the session changed while the body was read
        if (!Array.isArray(data)) {
          setStatus("error");
          return;
        }
        setRows(data as Row[]);
        setStatus("ok");
      } catch {
        if (live) setStatus("error");
      }
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => {
      live = false;
      clearInterval(id);
    };
  }, [sessionId, pw]);

  const pick = (m: Mode) => {
    setMode(m);
    write("yatiri-trace-mode", m, () => localStorage);
  };

  if (!sessionId) return <p className="muted">Elige quién escribe para ver cada decisión aquí.</p>;

  if (!pw) {
    return (
      <form
        className={s.login}
        onSubmit={(e) => {
          e.preventDefault();
          setPw(draft);
          write("yatiri-operator", draft, () => sessionStorage);
        }}
      >
        <label htmlFor="op">La traza es solo para quien opera Yatiri. Contraseña de operador:</label>
        <div>
          <input id="op" type="password" value={draft} onChange={(e) => setDraft(e.target.value)} autoComplete="current-password" />
          <button disabled={!draft}>Ver traza</button>
        </div>
        {status === "auth" && <p className={s.error}>Contraseña incorrecta.</p>}
      </form>
    );
  }

  const turns = groupTurns(mask(rows, reveal) as Row[]);
  return (
    <div>
      <div className={s.bar}>
        <div className={s.switch} role="tablist" aria-label="Nivel de detalle">
          {MODES.map((m) => (
            <button key={m.id} role="tab" aria-selected={mode === m.id} className={mode === m.id ? s.on : undefined} onClick={() => pick(m.id)}>
              {m.label}
            </button>
          ))}
        </div>
        {mode === "aws" && (
          <label className={s.reveal}>
            <input type="checkbox" checked={reveal} onChange={(e) => setReveal(e.target.checked)} /> mostrar ids de cuenta
          </label>
        )}
      </div>
      {turns.length > 0 && (
        <Legend
          dyes={[
            ...(turns.some((t) => t.rows.some((r) => r.layer === "receipt")) ? (["recibo"] as const) : []),
            "filtro",
            "modelo",
            "control",
            "cedar",
            "reglas",
            "caso",
            "pagos",
          ]}
        />
      )}
      {status === "error" && <p className={s.error}>No se pudo leer la traza. Revisa que el BFF esté corriendo en {BFF}.</p>}
      {rows.length === 0 && status === "ok" && <p className="muted">Aún no hay decisiones. Escribe un mensaje.</p>}
      {turns.map((t, i) => (
        <TurnView key={i} turn={t} mode={mode} latest={i === turns.length - 1} />
      ))}
    </div>
  );
}

function TurnView({ turn, mode, latest }: { turn: Turn; mode: Mode; latest: boolean }) {
  const r = route(turn.rows);
  return (
    <section className={`${s.turn} ${latest ? s.latest : ""}`}>
      <header className={s.turnHead}>
        <span className={s.quote}>
          {turn.kind === "confirm" ? "El cliente confirmó la tarjeta" : turn.text ? `“${turn.text}”` : "Mensaje"}
        </span>
        <span className={s.headSide}>
          <Weave stripes={weave(turn.rows)} />
          {turn.wallMs !== undefined && <span className={s.wall}>{(turn.wallMs / 1000).toFixed(1)} s</span>}
        </span>
      </header>
      <ol className={s.rows}>
        {fold(turn.rows).map((item, i) => (
          <li key={i}>{"folded" in item ? <Folded rows={item.folded} mode={mode} /> : <RowView row={item} mode={mode} />}</li>
        ))}
      </ol>
      {turn.reply && mode !== "aws" && <p className={s.reply}>{turn.reply}</p>}
      {(turn.wallMs !== undefined || turn.reply !== undefined || turn.kind === null) && ( // in-flight turns have no route yet
        <p className={`${s.route} ${s[r.tone]}`}>
          <span>Ruta</span>
          <strong>{r.text}</strong>
        </p>
      )}
    </section>
  );
}

function RowView({ row, mode }: { row: Row; mode: Mode }) {
  return (
    <div className={`${s.row} ${tone(row)}`} style={{ "--dye": `var(--dye-${DYE_OF[row.layer] ?? "herramienta"})` } as React.CSSProperties}>
      <div className={s.rowHead}>
        <span className={s.layer}>{LAYER[row.layer] ?? row.layer}</span>
        <span className={s.verdict}>{mode === "resumen" ? (SAY[row.verdict] ?? row.verdict) : row.verdict}</span>
      </div>
      {mode === "resumen" && <p className={s.sentence}>{plain(sentence(row))}</p>}
      {mode === "tecnico" && <Tecnico row={row} />}
      {mode === "aws" && <Aws row={row} />}
    </div>
  );
}

function Folded({ rows, mode }: { rows: Row[]; mode: Mode }) {
  const tools = rows.map((r) => String(r.detail.tool ?? "mensaje").replace("yatiri___", ""));
  return (
    <details className={s.folded}>
      <summary>
        {rows.length} controles previos permitidos: {tools.join(", ")}
      </summary>
      {rows.map((r, i) => (
        <RowView key={i} row={r} mode={mode} />
      ))}
    </details>
  );
}

function Bar({ label, p, threshold }: { label: string; p: number; threshold?: number }) {
  const over = threshold !== undefined && p >= threshold;
  return (
    <div className={s.prob}>
      <span>{label}</span>
      <span className={s.track}>
        <span className={`${s.fill} ${over ? s.fillBad : ""}`} style={{ width: `${Math.round(p * 100)}%` }} />
        {threshold !== undefined && <span className={s.tick} style={{ left: `${threshold * 100}%` }} title={`umbral ${threshold}`} />}
      </span>
      <span className={s.num}>
        {p.toFixed(2)}
        {threshold !== undefined && ` / ${threshold.toFixed(2)}`}
      </span>
    </div>
  );
}

function Tecnico({ row }: { row: Row }) {
  const d = row.detail as Record<string, any>;
  const th = (d.thresholds ?? {}) as Record<string, number>;
  return (
    <div className={s.tech}>
      {row.layer === "decider" && typeof d.injection === "number" && (
        <>
          <Bar label="Inyección" p={d.injection} threshold={th.injection} />
          <Bar label="Suplantación" p={d.impersonation} threshold={th.impersonation} />
          <Bar label={`Tema: ${d.intent}`} p={d.intent_p} threshold={d.intent === "off_topic" ? th.off_topic : undefined} />
        </>
      )}
      {row.layer === "decider" && d.error && <p className={s.kv}>Error: {String(d.error)}</p>}
      {row.layer === "hook" && Array.isArray(d.checks) && (
        <p className={s.chips}>
          {d.tool && <code>{String(d.tool).replace("yatiri___", "")}</code>}
          {d.checks.map((c: string) => (
            <span key={c} className={s.chipOk}><Mark ok />{c}</span>
          ))}
          {d.failed && <span className={s.chipBad}><Mark ok={false} />{d.failed}</span>}
        </p>
      )}
      {row.layer === "rules" && (
        <>
          <p className={s.kv}>
            Reclamo <code>{d.claim}</code> → <strong>{d.outcome}</strong> ({d.reason_code}), {soles(d.amount_cents ?? 0)}
          </p>
          {d.evidence && <Evidence evidence={d.evidence} />}
        </>
      )}
      {row.layer === "pagos" && (
        <p className={s.kv}>
          {d.payout_id ?? d.reason} · aprobó <strong>{d.meta?.approver ?? "?"}</strong> · idempotencia <code>{d.meta?.idempotency_key ?? "-"}</code>
          {typeof d.meta?.daily_used_cents === "number" && ` · tope diario ${soles(d.meta.daily_used_cents)} de ${soles(d.meta.daily_cap_cents)}`}
        </p>
      )}
      {(row.layer === "cedar" || row.layer === "tool") && <p className={s.kv}>{String(d.text ?? "")}</p>}
      {d.cedar && (
        <p className={s.kv}>
          Cedar: <code>{d.cedar.policy}</code>
          {d.cedar.condition && <> cuando <code>{d.cedar.condition}</code></>}
        </p>
      )}
      <details className={s.raw}>
        <summary>JSON</summary>
        <pre>{JSON.stringify(row.detail, null, 2)}</pre>
      </details>
    </div>
  );
}

function Aws({ row }: { row: Row }) {
  const a = (row.aws ?? {}) as Record<string, any>;
  const d = row.detail as Record<string, any>;
  const links = consoleLinks(row.aws);
  if (!row.aws) return <p className={s.kv}>Sin datos de AWS (fila anterior a este registro).</p>;
  return (
    <div className={s.tech}>
      <p className={s.kv}>
        <strong>{a.service}</strong> {a.resource && <code>{a.resource}</code>}
      </p>
      <p className={s.meta}>
        {a.request_id && <>req <code>{a.request_id}</code></>}
        {typeof a.elapsed_ms === "number" && <> · {a.elapsed_ms} ms</>}
        {a.cold_start !== undefined && <> · {a.cold_start ? "arranque en frío" : "caliente"}</>}
        {a.region && <> · {a.region}</>}
      </p>
      {row.layer === "decider" && d.decider && (
        <p className={s.meta}>
          Decider <code>{d.decider.model ?? "?"}</code> en <code>{d.decider.function_url_host}</code>: {Math.round(d.decider.latency_ms ?? 0)} ms
          modelo, {d.decider.client_ms} ms total
          {d.decider.usage && `, ${d.decider.usage.input_tokens ?? 0}+${d.decider.usage.output_tokens ?? 0} tokens`}
        </p>
      )}
      {row.layer === "harness" && Array.isArray(d.calls) && (
        <ul className={s.calls}>
          {d.calls.map((c: { usage?: Record<string, number>; latency_ms?: number }, i: number) => (
            <li key={i}>
              Llamada {i + 1} a <code>{d.model}</code>: {c.usage?.inputTokens ?? 0} entrada, {c.usage?.outputTokens ?? 0} salida,{" "}
              {c.usage?.cacheReadInputTokens ?? 0} desde caché, {c.latency_ms} ms
            </li>
          ))}
        </ul>
      )}
      {row.layer === "pagos" && d.meta && (
        <p className={s.meta}>
          Pagos Lambda req <code>{d.meta.request_id ?? "-"}</code> · DynamoDB TransactWriteItems [{(d.meta.items_written ?? []).join(", ")}] ·
          auditoría <code>{d.meta.audit_id}</code> (solo PutItem)
        </p>
      )}
      {Array.isArray(a.calls) && (
        <ul className={s.calls}>
          {a.calls.map((c: Record<string, any>, i: number) => (
            <li key={i}>
              <strong>{c.service}</strong> {c.op}: {c.role && <code>{c.role}</code>} {c.session && <>sesión <code>{c.session}</code></>}{" "}
              {c.tags && <>etiqueta <code>shop_id={c.tags.shop_id}</code></>} {c.table && <code>{c.table}</code>} {c.key && <code>{c.key}</code>}
            </li>
          ))}
        </ul>
      )}
      {(links.logs || links.xray) && (
        <p className={s.links}>
          {links.logs && <a href={links.logs} target="_blank" rel="noreferrer">CloudWatch Logs</a>}
          {links.xray && <a href={links.xray} target="_blank" rel="noreferrer">X-Ray</a>}
        </p>
      )}
    </div>
  );
}

/** Drawn check / cross for the chips, one stroke weight. */
function Mark({ ok }: { ok: boolean }) {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" style={{ marginRight: 4, verticalAlign: "-1px" }}>
      <path d={ok ? "M2 6.5 5 9.5 10 3" : "M3 3l6 6M9 3 3 9"} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
