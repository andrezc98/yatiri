import scenarios from "../../../scripts/scenarios.json";
import { SHOPS } from "@/lib/sse";
import { bandFor, outcome } from "@/lib/trace";
import { Legend, Weave } from "@/components/Weave";
import s from "./demo.module.css";

type Scenario = { id: string; shop: string; payer: string; text: string; expect: Record<string, unknown> };

export default function Demo() {
  return (
    <main className="page">
      <h1>Yatiri</h1>
      <p className={s.lede}>
        Devoluciones para tiendas que cobran con billetera digital. Las pequeñas que se pueden probar se hacen
        solas; todo lo demás lo decide la dueña. Abre un caso y míralo pasar por cada capa.
      </p>
      <p className={s.links}>
        {Object.entries(SHOPS).map(([id, shop]) => (
          <span key={id}>
            <a href={`/s/${id}`}>Chat de {shop.name}</a>
            <a href={`/owner/${id}`}>Casos de {shop.name}</a>
          </span>
        ))}
      </p>
      <Legend dyes={["filtro", "modelo", "control", "reglas", "caso", "pagos"]} />
      <ul className={s.list}>
        {(scenarios as Scenario[]).map((sc) => {
          const o = outcome(sc.expect);
          const href = `/s/${sc.shop}?payer=${sc.payer}&text=${encodeURIComponent(sc.text)}`;
          return (
            <li key={sc.id} className={s.item}>
              <a href={href} target="_blank" rel="noreferrer" className={s.open}>
                <span className={s.quote}>“{sc.text}”</span>
                <span className="muted">
                  {SHOPS[sc.shop]?.name}, escribe {sc.payer}
                </span>
              </a>
              <span className={`${s.expect} ${s[o.tone]}`}>
                <Weave stripes={bandFor(sc.expect)} size="sm" />
                {o.label}
              </span>
            </li>
          );
        })}
      </ul>
    </main>
  );
}
