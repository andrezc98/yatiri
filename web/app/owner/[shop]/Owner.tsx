"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Evidence } from "@/components/Evidence";
import { BFF, SHOPS, soles } from "@/lib/sse";
import { type Stripe, ago } from "@/lib/trace";
import { Legend, Weave } from "@/components/Weave";
import s from "./owner.module.css";

type Case = {
  case_id: string;
  payer_token: string;
  claim: string;
  summary: string;
  updated_at: string;
  opened_at?: string;
  resolved_at?: string;
  urgent?: boolean;
  status: string;
  updates: number;
  payout_id?: string;
  payout_reason?: string;
  evidence?: Parameters<typeof Evidence>[0]["evidence"];
  decision?: { reason_code?: string; amount_cents?: number; payment_id?: string };
};
type Summary = { auto_today_cents: number; owner_today_cents: number; open: number; urgent: number };
type TurnRow = { at: string; verdict: string; text?: string | null };
type Tab = "open" | "approved" | "rejected";

const TABS: { id: Tab; label: string }[] = [
  { id: "open", label: "Abiertos" },
  { id: "approved", label: "Aprobados" },
  { id: "rejected", label: "Rechazados" },
];

const CLAIM: Record<string, string> = { receipt_mismatch: "Comprobante sin un pago que coincida" };

const WHY: Record<string, string> = {
  over_cap: "Pasa el límite automático de S/ 50.00",
  already_refunded: "Este pago ya tuvo una devolución",
  outside_window: "El pago tiene más de 7 días",
  duplicate_needs_owner: "Posible pago duplicado en tienda",
  overpaid_needs_owner: "Posible pago de más sin venta registrada exacta",
  mistake_needs_owner: "Dice que pagó por error",
  not_provable: "Dice que no recibió el pedido",
  ambiguous_link: "No está claro a qué venta corresponde",
  unproven_overpay: "No hay venta que pruebe el pago de más",
};

const STATUS: Record<string, string> = { open: "Abierto", approved: "Aprobado", rejected: "Rechazado" };

const when = (iso?: string) => (iso ? new Date(iso).toLocaleString("es-PE") : "");

export function Owner({ shop }: { shop: string }) {
  const [password, setPassword] = useState("");
  const [authed, setAuthed] = useState(false);
  const [tab, setTab] = useState<Tab>("open");
  const [cases, setCases] = useState<Case[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [close, setClose] = useState<Close | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [now, setNow] = useState(0); // set when data arrives, so render stays pure

  const auth = { authorization: `Basic ${btoa(`${shop}:${password}`)}` };
  const latest = useRef(0); // only the newest request may update the list (tab switches race)

  const load = useCallback(async () => {
    const mine = ++latest.current;
    let res: Response;
    try {
      res = await fetch(`${BFF}/api/owner/${shop}/cases?status=${tab}`, { headers: auth });
    } catch {
      setNote("No se pudo conectar con el BFF.");
      return;
    }
    if (mine !== latest.current) return;
    fetch(`${BFF}/api/owner/${shop}/summary`, { headers: auth })
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => s && setSummary(s))
      .catch(() => {}); // the totals are a nicety; the cases still load
    fetch(`${BFF}/api/owner/${shop}/close`, { headers: auth })
      .then((r) => (r.ok ? r.json() : null))
      .then((c) => c && setClose(c))
      .catch(() => {});
    if (res.status === 401) {
      setAuthed(false);
      setNote("Contraseña incorrecta para esta tienda.");
      return;
    }
    if (!res.ok) {
      setNote(`No se pudieron leer los casos (${res.status}).`);
      return;
    }
    const data = await res.json();
    if (mine !== latest.current) return;
    setCases(data);
    setNow(Date.now());
    setAuthed(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop, password, tab]);

  useEffect(() => {
    if (!authed) return;
    const first = setTimeout(load, 0); // tab changed: refresh now, then every 5 s
    const id = setInterval(load, 5000);
    return () => {
      clearTimeout(first);
      clearInterval(id);
    };
  }, [authed, load]);

  async function resolve(c: Case, action: "approve" | "reject") {
    setWorking(c.case_id);
    setNote(null);
    try {
      const res = await fetch(`${BFF}/api/owner/${shop}/cases/${encodeURIComponent(c.case_id)}`, {
        method: "POST",
        headers: { ...auth, "content-type": "application/json" },
        body: JSON.stringify({ action, seen_updates: c.updates }),
      });
      const body = await res.json();
      if (!res.ok) setNote(typeof body.detail === "string" ? body.detail : `Error ${res.status}`);
      else if (body.stale) setNote("El cliente escribió algo nuevo en este caso. Revísalo otra vez antes de decidir.");
      else if (body.status === "approved") setNote(`Devolución enviada a ${c.payer_token}.`);
      else if (body.status === "rejected") setNote("Caso rechazado.");
      else if (body.payout_reason) setNote(`Pagos API no envió la devolución: ${body.payout_reason}.`);
    } catch {
      setNote("Se cortó la conexión con el BFF. Intenta de nuevo.");
    } finally {
      setWorking(null);
      load();
    }
  }

  if (!authed) {
    return (
      <main className="page">
        <form
          className={s.login}
          onSubmit={(e) => {
            e.preventDefault();
            load();
          }}
        >
          <h1>{SHOPS[shop].name}</h1>
          <p className="muted">Casos que Yatiri no puede decidir solo.</p>
          <label htmlFor="pw">Contraseña de la dueña</label>
          <input id="pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus autoComplete="current-password" />
          <button disabled={!password}>Ver casos</button>
          {note && <p className={s.note} role="alert">{note}</p>}
        </form>
      </main>
    );
  }

  const open = cases.find((c) => c.case_id === selected);
  return (
    <main className={`page ${s.layout} ${open ? s.withPanel : ""}`} data-shop={shop}>
      <div>
        <header className={s.head}>
          <h1>{SHOPS[shop].name}</h1>
          {summary && (
            <dl className={s.totals}>
              <div>
                <dt>Devuelto hoy por Yatiri</dt>
                <dd>{soles(summary.auto_today_cents)}</dd>
              </div>
              <div>
                <dt>Aprobado hoy por ti</dt>
                <dd>{soles(summary.owner_today_cents)}</dd>
              </div>
              <div>
                <dt>Casos abiertos</dt>
                <dd>{summary.open}</dd>
              </div>
            </dl>
          )}
        </header>
        {summary && summary.urgent > 0 && (
          <p className={s.banner} role="status">
            {summary.urgent === 1
              ? "1 caso urgente: monto alto o reclamo serio. Revísalo primero."
              : `${summary.urgent} casos urgentes: monto alto o reclamo serio. Revísalos primero.`}
          </p>
        )}
        {close && <ClosePanel key={close.message} close={close} />}
        <div className={s.tabs} role="tablist">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              className={tab === t.id ? s.tabOn : undefined}
              onClick={() => {
                setTab(t.id);
                setSelected(null);
                setCases([]); // never show one tab's cases (and their buttons) under another
              }}
            >
              {t.label}
              {t.id === "open" && summary ? ` (${summary.open})` : ""}
            </button>
          ))}
        </div>
        {note && <p className={s.note} role="status">{note}</p>}
        {cases.length === 0 && <p className="muted">{tab === "open" ? "No tienes casos abiertos." : "Nada por aquí todavía."}</p>}
        {cases.length > 0 && (
          <Legend dyes={[...(cases.some((c) => c.case_id.startsWith("receipt#")) ? (["recibo"] as const) : []), "filtro", "modelo", "caso", "pagos"]} />
        )}
        <ul className={s.cases}>
          {cases.map((c) => {
            const d = c.decision ?? {};
            return (
              <li key={c.case_id} className={`${s.case} ${c.urgent && tab === "open" ? s.urgent : ""} ${selected === c.case_id ? s.selected : ""}`}>
                <button className={s.caseMain} onClick={() => setSelected(selected === c.case_id ? null : c.case_id)} aria-expanded={selected === c.case_id}>
                  <span className={s.amount}>
                    {typeof d.amount_cents === "number" ? soles(d.amount_cents) : <span className={s.noAmount}>Sin monto</span>}
                    {c.urgent && tab === "open" && <span className={s.tag}>Urgente</span>}
                  </span>
                  <span className={s.body}>
                    <Weave stripes={caseBand(tab, c.case_id)} size="sm" />
                    <strong>{WHY[d.reason_code ?? ""] ?? CLAIM[c.claim ?? ""] ?? c.claim ?? "Consulta del cliente"}</strong>
                    <span className="muted">
                      {c.payer_token}
                      {d.payment_id ? `, pago ${d.payment_id}` : ""}, {now ? ago(c.updated_at, now) : when(c.updated_at)}
                      {c.updates > 1 ? `, ${c.updates} mensajes` : ""}
                    </span>
                  </span>
                </button>
                {tab === "open" && (
                  <div className={s.actions}>
                    <button className={s.approve} disabled={working !== null || !d.payment_id} onClick={() => resolve(c, "approve")}>
                      {working === c.case_id ? "Enviando…" : "Aprobar devolución"}
                    </button>
                    <button className={s.reject} disabled={working !== null} onClick={() => resolve(c, "reject")}>
                      Rechazar
                    </button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
      {open && <CasePanel key={open.case_id} shop={shop} c={open} auth={auth} now={now} onClose={() => setSelected(null)} />}
    </main>
  );
}

function CasePanel({ shop, c, auth, now, onClose }: { shop: string; c: Case; auth: HeadersInit; now: number; onClose: () => void }) {
  const [detail, setDetail] = useState<{ case: Case; transcript: TurnRow[] } | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let live = true;
    fetch(`${BFF}/api/owner/${shop}/cases/${encodeURIComponent(c.case_id)}`, { headers: auth })
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => live && setDetail(d))
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shop, c.case_id, c.updates]);

  const k = detail?.case ?? c;
  return (
    <aside className={s.panel} aria-label="Detalle del caso">
      <header className={s.panelHead}>
        <h2>Caso {k.case_id.startsWith("receipt#") ? `comprobante de ${k.payer_token}${k.opened_at ? `, ${new Date(k.opened_at).toLocaleTimeString("es-PE", { timeZone: "America/Lima", hour: "2-digit", minute: "2-digit" })}` : ""}` : k.case_id.replace("pay#", "pago ").replace("payer#", "cliente ")}</h2>
        <button onClick={onClose} className={s.close} aria-label="Cerrar detalle">
          Cerrar
        </button>
      </header>
      {error && <p className={s.fail}>No se pudo leer el detalle del caso.</p>}
      <p className={s.badges}>
        {k.urgent && k.status === "open" && <span className={s.tag}>Urgente</span>}
        <span className={s.status}>{STATUS[k.status] ?? k.status}</span>
      </p>
      <p className={s.stats}>
        {typeof k.decision?.amount_cents === "number" ? soles(k.decision.amount_cents) : "Sin monto"} · {k.payer_token} · {k.updates}{" "}
        {k.updates === 1 ? "mensaje" : "mensajes"}
        {k.opened_at && now ? ` · abierto ${ago(k.opened_at, now)}` : ""}
      </p>
      <div className={s.why}>
        <h3>Por qué te llegó</h3>
        <p>{WHY[k.decision?.reason_code ?? ""] ?? CLAIM[k.claim ?? ""] ?? "El agente no pudo decidirlo solo."}</p>
      </div>

      <h3>{k.claim === "receipt_mismatch" ? "Lo que se comparó" : "Lo que revisaron las reglas"}</h3>
      {k.claim === "receipt_mismatch" ? (
        <ReceiptCheck evidence={k.evidence as unknown as ReceiptEvidence} />
      ) : k.evidence ? (
        <Evidence evidence={k.evidence} />
      ) : (
        <p className="muted">Este caso no trae evidencia (lo abrió el agente con un resumen).</p>
      )}
      {k.summary && <p className={s.summary}>{k.summary}</p>}

      <h3>Conversación</h3>
      {!detail ? (
        <p className="muted">Cargando…</p>
      ) : detail.transcript.length === 0 ? (
        <p className="muted">No hay conversación guardada para este caso.</p>
      ) : (
        <ol className={s.transcript}>
          {detail.transcript.map((t, i) => (
            <li key={i} className={t.verdict === "reply" ? s.agent : s.customer}>
              <span className={s.who}>{t.verdict === "reply" ? "Yatiri" : t.verdict === "confirm" ? "Cliente (confirmó)" : "Cliente"}</span>
              {t.text ?? (t.verdict === "confirm" ? "Confirmó la tarjeta." : "")}
            </li>
          ))}
        </ol>
      )}

      <h3>Historial</h3>
      <ol className={s.history}>
        {k.opened_at && <li>Abierto el {when(k.opened_at)}</li>}
        <li>
          {k.updates} {k.updates === 1 ? "mensaje" : "mensajes"}, el último el {when(k.updated_at)}
        </li>
        {k.status !== "open" && k.resolved_at && (
          <li>
            {k.status === "approved" ? "Aprobado" : k.status === "rejected" ? "Rechazado" : k.status} el {when(k.resolved_at)}
            {k.payout_id && `, pago ${k.payout_id}`}
          </li>
        )}
        {k.payout_reason && <li className={s.fail}>Último intento de pago falló: {k.payout_reason}</li>}
      </ol>
    </aside>
  );
}

/** How far the claim got: it reached the owner (via the rules or a direct handoff), and her decision closes or cuts the band. */
function caseBand(tab: string, caseId = ""): Stripe[] {
  if (caseId.startsWith("receipt#")) return [{ dye: "recibo", state: "pending" }, { dye: "caso", state: tab === "rejected" ? "stop" : "pending" }];
  const head: Stripe[] = [
    { dye: "filtro", state: "ok" },
    { dye: "modelo", state: "ok" },
  ];
  if (tab === "approved") return [...head, { dye: "caso", state: "ok" }, { dye: "pagos", state: "ok" }];
  if (tab === "rejected") return [...head, { dye: "caso", state: "stop" }];
  return [...head, { dye: "caso", state: "pending" }];
}

type ReceiptEvidence = {
  receipt?: { amount_cents?: number; paid_at?: string; paid_on?: string; operation_code?: string; payee_name?: string };
  closest?: { payment_id: string; amount_cents: number; received_at: string } | null;
};

/** What the receipt claimed next to this customer's nearest real payment. The image itself is never stored. */
function ReceiptCheck({ evidence }: { evidence?: ReceiptEvidence }) {
  const r = evidence?.receipt ?? {};
  const c = evidence?.closest;
  const when = r.paid_at ? new Date(r.paid_at).toLocaleString("es-PE", { timeZone: "America/Lima" }) : r.paid_on ?? "sin fecha";
  return (
    <dl className={s.receipt}>
      <dt>El comprobante dice</dt>
      <dd>
        <span className={s.mono}>{typeof r.amount_cents === "number" ? soles(r.amount_cents) : "sin monto"}</span>, {when}
        {r.operation_code ? <> · operación <span className={s.mono}>{r.operation_code}</span></> : null}
      </dd>
      <dt>Pago más cercano de este cliente</dt>
      <dd>
        {c ? (
          <>
            <span className={s.mono}>{c.payment_id}</span>, <span className={s.mono}>{soles(c.amount_cents)}</span>,{" "}
            {new Date(c.received_at).toLocaleString("es-PE", { timeZone: "America/Lima" })}
          </>
        ) : (
          "ninguno"
        )}
      </dd>
    </dl>
  );
}

type Close = {
  paid: { payout_id: string; payment_id: string; amount_cents: number; approver: string; at: string }[];
  paid_total_cents: number;
  open_cases: unknown[];
  refused: number;
  injection: number;
  receipts_flagged: number;
  message: string;
};

/** The day's close: what Yatiri and the owner paid, what waits, what was refused, as a message ready to copy. */
function ClosePanel({ close }: { close: Close }) {
  const [copied, setCopied] = useState(false);
  const full: Stripe[] = [
    { dye: "filtro", state: "ok" },
    { dye: "reglas", state: "ok" },
    { dye: "pagos", state: "ok" },
  ];
  return (
    <details className={s.closePanel} open>
      <summary>Cierre del día</summary>
      <dl className={s.closeTotals}>
        <div><dt>Devuelto hoy</dt><dd>{soles(close.paid_total_cents)}</dd></div>
        <div><dt>Casos esperando</dt><dd>{close.open_cases.length}</dd></div>
        <div><dt>Intentos rechazados</dt><dd>{close.refused + close.injection}</dd></div>
        <div><dt>Comprobantes marcados</dt><dd>{close.receipts_flagged}</dd></div>
      </dl>
      {close.paid.length > 0 && (
        <ul className={s.paid}>
          {close.paid.map((p) => (
            <li key={p.payout_id}>
              <Weave stripes={full} size="sm" />
              <span className={s.mono}>{p.payment_id}</span>
              <span className={s.mono}>{soles(p.amount_cents)}</span>
              <span className="muted">{p.approver === "owner" ? "aprobada por ti" : "automática"}</span>
            </li>
          ))}
        </ul>
      )}
      <pre className={s.message}>{close.message}</pre>
      <button
        className={s.copy}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(close.message);
            setCopied(true);
          } catch {
            setCopied(false);
          }
        }}
      >
        {copied ? "Copiado" : "Copiar mensaje"}
      </button>
    </details>
  );
}
