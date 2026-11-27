import { Suspense } from "react";
import { notFound } from "next/navigation";
import { SHOPS } from "@/lib/sse";
import { Chat } from "./Chat";

export default async function ShopChat({ params }: { params: Promise<{ shop: string }> }) {
  const { shop } = await params;
  if (!SHOPS[shop]) notFound();
  return (
    <Suspense>
      <Chat shop={shop} />
    </Suspense>
  );
}
