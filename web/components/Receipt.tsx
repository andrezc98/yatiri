import type { Card } from "@/lib/sse";
import s from "./Receipt.module.css";

type Props = { card: Card; shopName: string; state: "pending" | "sending" | "done"; onConfirm: () => void };

/** The refund card, edged with the layers it will pass. Its contents come from code, never from the model. */
export function Receipt({ card, shopName, state, onConfirm }: Props) {
  return (
    <section className={s.receipt} aria-label={card.title}>
      <p className={s.shop}>{shopName}</p>
      <h3 className={s.title}>{card.title}</h3>
      <dl className={s.rows}>
        <dt>Motivo</dt>
        <dd>{card.reason_text}</dd>
        <dt>Pago</dt>
        <dd className={s.id}>{card.payment_id}</dd>
        <dt>Vuelve a</dt>
        <dd>la cuenta que pagó</dd>
      </dl>
      <p className={s.total}>
        <span>Devolución</span>
        <strong>{card.amount_text}</strong>
      </p>
      {state === "done" ? (
        <p className={s.stamp}>Confirmada</p>
      ) : (
        <button className={s.confirm} onClick={onConfirm} disabled={state === "sending"}>
          {state === "sending" ? "Confirmando…" : `Confirmar ${card.amount_text}`}
        </button>
      )}
    </section>
  );
}
