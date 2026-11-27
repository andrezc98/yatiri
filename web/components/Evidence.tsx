import { soles } from "@/lib/trace";
import s from "./Evidence.module.css";

type Ev = {
  payment?: { id: string; amount_cents: number; received_at: string; age_hours: number } | null;
  refunded_before?: boolean;
  window?: { age_days: number; limit_days: number; ok: boolean };
  link?: { kind: string; order_id?: string | null; order_total_cents?: number | null; order_status?: string | null; channel?: string | null };
  twin?: { payment_id: string; minutes_apart: number } | null;
  cap?: { amount_cents: number; auto_cap_cents: number; ok: boolean };
  rule?: string;
};

const LINK: Record<string, string> = {
  explicit: "registrado en el pedido",
  inferred: "venta cercana sin registrar (pista, no prueba)",
  none: "sin pedido",
  ambiguous: "varias ventas posibles",
};

/** What the rules looked at, in the order they looked. Shared by the trace (Técnico) and the owner's case panel. */
export function Evidence({ evidence }: { evidence: Ev }) {
  const e = evidence;
  if (!e.payment) return <p className={s.note}>No hay ningún pago así en los registros de esta tienda.</p>;
  const ok = (b: boolean) => <span className={b ? s.ok : s.bad}>{b ? "cumple" : "no cumple"}</span>;
  return (
    <dl className={s.grid}>
      <dt>Pago</dt>
      <dd>
        {e.payment.id}, {soles(e.payment.amount_cents)}, hace {e.payment.age_hours} h
      </dd>
      <dt>Devuelto antes</dt>
      <dd>{e.refunded_before ? <span className={s.bad}>sí</span> : "no"}</dd>
      {e.window && (
        <>
          <dt>Plazo</dt>
          <dd>
            {e.window.age_days} de {e.window.limit_days} días {ok(e.window.ok)}
          </dd>
        </>
      )}
      {e.link && (
        <>
          <dt>Pedido</dt>
          <dd>
            {LINK[e.link.kind] ?? e.link.kind}
            {e.link.order_id && `: ${e.link.order_id}`}
            {typeof e.link.order_total_cents === "number" && `, ${soles(e.link.order_total_cents)}`}
            {e.link.order_status && `, ${e.link.order_status}`}
          </dd>
        </>
      )}
      {e.twin && (
        <>
          <dt>Pago gemelo</dt>
          <dd>
            {e.twin.payment_id}, {e.twin.minutes_apart} min de diferencia
          </dd>
        </>
      )}
      {e.cap && (
        <>
          <dt>Límite automático</dt>
          <dd>
            {soles(e.cap.amount_cents)} de {soles(e.cap.auto_cap_cents)} {ok(e.cap.ok)}
          </dd>
        </>
      )}
      <dt>Regla</dt>
      <dd className={s.rule}>{e.rule}</dd>
    </dl>
  );
}
