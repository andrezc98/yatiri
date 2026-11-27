import { Trace } from "@/components/Trace";

export default async function TracePage({ params }: { params: Promise<{ session: string }> }) {
  const { session } = await params;
  return (
    <main className="page">
      <h1>Traza de la conversación</h1>
      <p className="muted">Lo que decidió cada capa, en orden. Se actualiza cada segundo.</p>
      <Trace sessionId={session} />
    </main>
  );
}
