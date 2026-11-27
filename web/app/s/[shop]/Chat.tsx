"use client";

import { useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Receipt } from "@/components/Receipt";
import { Trace } from "@/components/Trace";
import { type Card, type ChatEvent, SHOPS, postJSON, postSSE } from "@/lib/sse";
import { bandFor, outcome } from "@/lib/trace";
import { Weave } from "@/components/Weave";
import scenarios from "../../../../scripts/scenarios.json";
import s from "./chat.module.css";

type Scenario = { id: string; shop: string; payer: string; text: string; expect: Record<string, unknown> };

type Msg = { at: number } & (
  | { kind: "me" | "bot"; text: string }
  | { kind: "blocked"; text: string }
  | { kind: "card"; card: Card; hash: string; state: "pending" | "sending" | "done" }
);

const QUICK = ["Pagué de más", "Me cobraron dos veces", "Me cancelaron el pedido", "Pagué por error"];

const now = () => Date.now(); // event handlers only; never called during render
const hhmm = (at: number) => new Date(at).toLocaleTimeString("es-PE", { hour: "2-digit", minute: "2-digit" });
const initials = (name: string) =>
  name
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

export function Chat({ shop }: { shop: string }) {
  const q = useSearchParams();
  const info = SHOPS[shop];
  const [payer, setPayer] = useState<string | null>(null);
  const [sid, setSid] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [draft, setDraft] = useState(q.get("text") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const opening = useRef(0); // only the newest session request may take over the phone

  async function play(sc: Scenario) {
    if (busy) return;
    setActive(sc.id);
    setBusy(true); // no sends under the old session while the new one opens
    try {
      if (await start(sc.payer)) setDraft(sc.text); // a fresh session per scenario: the trace starts clean
    } finally {
      setBusy(false);
    }
  }

  const push = (m: Msg) => setMsgs((xs) => [...xs, m]);
  const scroll = () => requestAnimationFrame(() => end.current?.scrollIntoView({ block: "end" }));

  async function start(p: string): Promise<boolean> {
    const mine = ++opening.current;
    setError(null);
    try {
      const { session_id } = await postJSON<{ session_id: string }>("/api/session", { shop_id: shop, payer_token: p });
      if (mine !== opening.current) return false;
      setPayer(p);
      setSid(session_id);
      setMsgs([]);
      return true;
    } catch {
      if (mine === opening.current) setError("No se pudo abrir la conversación. ¿Está corriendo el BFF con DEMO_PICKER=1?");
      return false;
    }
  }

  async function consume(events: AsyncGenerator<ChatEvent>) {
    let open = false; // whether the last bubble is the bot reply being streamed
    for await (const e of events) {
      if (e.type === "text") {
        setMsgs((xs) => {
          const last = xs[xs.length - 1];
          if (open && last?.kind === "bot") return [...xs.slice(0, -1), { ...last, text: last.text + e.text }];
          return [...xs, { kind: "bot", text: e.text, at: now() }];
        });
        open = true;
      } else if (e.type === "blocked") {
        push({ kind: "blocked", text: e.text, at: now() });
        open = false;
      } else if (e.type === "card") {
        push({ kind: "card", card: e.card, hash: e.card_hash, state: "pending", at: now() });
        open = false;
      }
      scroll();
    }
  }

  async function run(events: () => AsyncGenerator<ChatEvent>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await consume(events());
      return true;
    } catch {
      setError("Se cortó la conexión con el BFF. Intenta de nuevo.");
      return false;
    } finally {
      setBusy(false);
      scroll();
    }
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    await say(draft.trim());
  }

  async function say(text: string) {
    if (!text || !sid || busy) return;
    setDraft("");
    push({ kind: "me", text, at: now() });
    scroll();
    await run(() => postSSE("/api/chat", { session_id: sid, text }));
  }

  async function attach(file: File) {
    if (!sid || busy) return;
    if (!["image/png", "image/jpeg"].includes(file.type) || file.size > 2 * 1024 * 1024) {
      setError("El comprobante debe ser una imagen PNG o JPG de hasta 2 MB.");
      return;
    }
    const session_id = sid; // the receipt belongs to this conversation even if another one opens meanwhile
    setBusy(true);
    let image_b64: string;
    try {
      image_b64 = await new Promise<string>((ok, fail) => {
        const r = new FileReader();
        r.onload = () => ok(String(r.result).split(",")[1] ?? "");
        r.onerror = () => fail(r.error);
        r.readAsDataURL(file);
      });
    } catch {
      setBusy(false);
      setError("No se pudo leer el archivo.");
      return;
    }
    push({ kind: "me", text: `Comprobante: ${file.name}`, at: now() });
    scroll();
    await run(() => postSSE("/api/receipt", { session_id, media_type: file.type, image_b64 }));
  }

  async function confirm(i: number, hash: string) {
    const mark = (state: "sending" | "done" | "pending") =>
      setMsgs((xs) => xs.map((m, j) => (j === i && m.kind === "card" ? { ...m, state } : m)));
    mark("sending");
    let blocked = false;
    const ok = await run(async function* () {
      for await (const ev of postSSE("/api/confirm", { session_id: sid, card_hash: hash })) {
        if (ev.type === "blocked") blocked = true;
        yield ev;
      }
    });
    mark(ok && !blocked ? "done" : "pending");
  }

  return (
    <main className={s.layout} data-shop={shop}>
      <nav className={s.rail} aria-label="Escenarios de la demo">
        <h2>Escenarios</h2>
        <ul>
          {(scenarios as Scenario[]).map((sc) => {
            const o = outcome(sc.expect);
            const body = (
              <>
                <span className={s.railText}>“{sc.text}”</span>
                <span className={s.railShop}>
                  {SHOPS[sc.shop]?.name}, escribe {sc.payer}
                </span>
                <span className={s.railFoot}>
                  <Weave stripes={bandFor(sc.expect)} size="sm" />
                  <span className={`${s.railExpect} ${s[o.tone]}`}>{o.label}</span>
                </span>
              </>
            );
            return (
              <li key={sc.id}>
                {sc.shop === shop ? (
                  <button onClick={() => play(sc)} disabled={busy} aria-current={active === sc.id ? "true" : undefined}>
                    {body}
                  </button>
                ) : (
                  <a href={`/s/${sc.shop}?payer=${sc.payer}&text=${encodeURIComponent(sc.text)}`}>{body}</a>
                )}
              </li>
            );
          })}
        </ul>
        <p className={s.railNote}>Identidades de prueba y datos sintéticos. Al elegir un escenario se abre una conversación nueva.</p>
      </nav>
      <section className={s.phone} aria-label={`Chat con ${info.name}`}>
        <header className={s.bar}>
          <span className={s.avatar} aria-hidden="true">
            {initials(info.name)}
          </span>
          <span className={s.who}>
            <strong>{info.name}</strong>
            <span>{busy ? "escribiendo…" : payer ? `en línea · hablas como ${payer}` : "devoluciones al instante"}</span>
          </span>
        </header>

        {!sid ? (
          <div className={s.picker}>
            <h2>¿Quién escribe?</h2>
            <p className="muted">
              En producción esto viene del número verificado del canal. Aquí lo eliges para la demo.
            </p>
            <div className={s.payers}>
              {info.payers.map((p) => (
                <button key={p} onClick={() => start(p)} className={p === q.get("payer") ? s.suggested : undefined}>
                  {p}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className={s.thread} aria-live="polite">
            <p className={s.day}>Hoy</p>
            {msgs.length === 0 && (
              <div className={s.welcome}>
                <p>
                  Hola, soy el asistente de devoluciones de {info.name}. Cuéntame qué pasó con tu pago y lo reviso en los
                  registros de la tienda.
                </p>
                <div className={s.quick}>
                  {QUICK.map((qr) => (
                    <button key={qr} onClick={() => say(qr)} disabled={busy}>
                      {qr}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => {
              if (m.kind === "card") {
                return (
                  <Receipt key={i} card={m.card} shopName={info.name} state={m.state} onConfirm={() => confirm(i, m.hash)} />
                );
              }
              const read = m.kind === "me" && msgs.slice(i + 1).some((x) => x.kind !== "me");
              return (
                <div key={i} className={`${s.bubble} ${s[m.kind]}`}>
                  <span className={s.text}>{m.text}</span>
                  <span className={s.meta}>
                    {hhmm(m.at)}
                    {m.kind === "me" && (
                      <span className={read ? s.read : s.sent} aria-label={read ? "leído" : "enviado"}>
                        <Ticks n={read ? 2 : 1} />
                      </span>
                    )}
                  </span>
                </div>
              );
            })}
            {busy && (
              <div className={`${s.bubble} ${s.bot} ${s.typing}`}>
                <span className={s.sr}>Escribiendo…</span>
                <span className={s.dot} />
                <span className={s.dot} />
                <span className={s.dot} />
              </div>
            )}
            <div ref={end} />
          </div>
        )}

        {error && <p className={s.error} role="alert">{error}</p>}

        <form className={s.compose} onSubmit={send}>
          <label htmlFor="msg" className={s.sr}>Mensaje</label>
          <input
            id="msg"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={sid ? "Escribe tu mensaje" : "Primero elige quién escribe"}
            disabled={!sid}
            maxLength={2000}
            autoComplete="off"
          />
          <label className={`${s.attach} ${!sid || busy ? s.attachOff : ""}`} title="Adjuntar comprobante">
            <input
              type="file"
              accept="image/png,image/jpeg"
              disabled={!sid || busy}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) attach(f);
              }}
            />
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
              <path d="M12.5 5.5 6.8 11.2a1.6 1.6 0 0 0 2.3 2.3l6-6a3.2 3.2 0 0 0-4.5-4.5l-6 6a4.8 4.8 0 0 0 6.8 6.8l5-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
            <span className={s.sr}>Adjuntar comprobante</span>
          </label>
          <button disabled={!sid || busy || !draft.trim()}>Enviar</button>
        </form>
      </section>

      <aside className={s.side}>
        <h2>Qué decidió cada capa</h2>
        <p className="muted">Cada mensaje pasa por el filtro, las reglas y Pagos API antes de mover dinero.</p>
        <Trace key={sid ?? "none"} sessionId={sid} />
        {sid && (
          <p><a href={`/trace/${sid}`} target="_blank" rel="noreferrer">Abrir la traza aparte</a></p>
        )}
      </aside>
    </main>
  );
}

/** Sent / read ticks, drawn. */
function Ticks({ n }: { n: 1 | 2 }) {
  return (
    <svg width={n === 2 ? 16 : 11} height="10" viewBox={`0 0 ${n === 2 ? 16 : 11} 10`} aria-hidden="true">
      <path d="M1 5.5 4 8.5 10 1.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      {n === 2 && <path d="M7 7.5 8 8.5 14.5 1.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />}
    </svg>
  );
}
