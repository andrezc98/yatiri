export const BFF = process.env.NEXT_PUBLIC_BFF_URL ?? "http://localhost:8000";

export type Card = { title: string; amount_text: string; payment_id: string; reason_text: string };

export type ChatEvent =
  | { type: "text"; text: string }
  | { type: "hook"; name: string; hook: string; decision: string; reason?: string }
  | { type: "blocked"; reason: string; text: string }
  | { type: "card"; card: Card; card_hash: string }
  | { type: "done" };

/** POST a JSON body and yield each `data: {...}` server-sent event as it arrives. */
export async function* postSSE(path: string, body: unknown): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${BFF}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok || !res.body) throw new Error(`${path} respondió ${res.status}`);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let cut;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const frame = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      for (const line of frame.split("\n")) {
        if (line.startsWith("data: ")) yield JSON.parse(line.slice(6)) as ChatEvent;
      }
    }
  }
}

export async function postJSON<T>(path: string, body: unknown, headers: HeadersInit = {}): Promise<T> {
  const res = await fetch(`${BFF}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} respondió ${res.status}`);
  return res.json() as Promise<T>;
}

export const SHOPS: Record<string, { name: string; payers: string[] }> = {
  "bodega-rosa": { name: "Bodega Rosa", payers: ["cust_ana", "cust_beto", "cust_carla", "cust_mallory"] },
  "sabor-online": { name: "Sabor Online", payers: ["cust_ana", "cust_dani", "cust_eli", "cust_fer", "cust_mallory"] },
};

export { soles } from "./trace";
