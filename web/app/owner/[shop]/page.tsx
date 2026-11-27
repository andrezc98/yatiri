import { notFound } from "next/navigation";
import { SHOPS } from "@/lib/sse";
import { Owner } from "./Owner";

export default async function OwnerPage({ params }: { params: Promise<{ shop: string }> }) {
  const { shop } = await params;
  if (!SHOPS[shop]) notFound();
  return <Owner shop={shop} />;
}
