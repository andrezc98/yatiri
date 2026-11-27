import type { Dye, Stripe } from "@/lib/trace";
import s from "./Weave.module.css";

export const DYE_NAME: Record<Dye, string> = {
  filtro: "Filtro",
  modelo: "Modelo",
  control: "Control previo",
  cedar: "Cedar",
  reglas: "Reglas",
  caso: "Caso para la dueña",
  pagos: "Pagos API",
  herramienta: "Herramienta",
  recibo: "Comprobante",
};
const STATE = { ok: "pasó", pending: "pendiente", stop: "se detuvo" };

/** One stripe per layer in its dye; solid passed, dashed pending, a red diamond where it stopped. */
export function Weave({ stripes, size = "md" }: { stripes: Stripe[]; size?: "sm" | "md" }) {
  if (!stripes.length) return null;
  const label = stripes.map((x) => x.label ?? `${DYE_NAME[x.dye]} ${STATE[x.state]}`).join(", ");
  return (
    <span className={`${s.weave} ${s[size]}`} role="img" aria-label={label}>
      {stripes.map((x, i) =>
        x.state === "stop" ? (
          <i key={i} className={s.stop} title={x.label ?? `${DYE_NAME[x.dye]}: se detuvo`} />
        ) : (
          <i key={i} className={`${s.stripe} ${s[x.state]}`} style={{ "--dye": `var(--dye-${x.dye})` } as React.CSSProperties} title={`${DYE_NAME[x.dye]}: ${STATE[x.state]}`} />
        ),
      )}
    </span>
  );
}

/** The legend, shown once per screen. */
export function Legend({ dyes }: { dyes: Dye[] }) {
  return (
    <p className={s.legend}>
      {dyes.map((d) => (
        <span key={d}>
          <i style={{ "--dye": `var(--dye-${d})` } as React.CSSProperties} />
          {DYE_NAME[d]}
        </span>
      ))}
      <span>
        <i className={s.legendStop} />
        Se detuvo
      </span>
    </p>
  );
}
