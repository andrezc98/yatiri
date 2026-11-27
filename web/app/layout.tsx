import type { Metadata } from "next";
import { Atkinson_Hyperlegible, Atkinson_Hyperlegible_Mono } from "next/font/google";
import "./globals.css";
import { SHOPS } from "@/lib/sse";

const sans = Atkinson_Hyperlegible({ subsets: ["latin"], weight: ["400", "700"], variable: "--font-sans" });
const mono = Atkinson_Hyperlegible_Mono({ subsets: ["latin"], weight: ["400", "600"], variable: "--font-mono" });

export const metadata: Metadata = {
  title: "Yatiri",
  description: "Devoluciones con reglas para tiendas que cobran con billetera digital.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es-PE" className={`${sans.variable} ${mono.variable}`}>
      <body>
        <header className="top">
          <a href="/demo" className="brand">Yatiri</a>
          <nav aria-label="Secciones">
            <a href="/demo">Escenarios</a>
            {Object.entries(SHOPS).map(([id, shop]) => (
              <a key={id} href={`/owner/${id}`}>Casos de {shop.name}</a>
            ))}
          </nav>
          <span className="note">Demo con datos sintéticos</span>
        </header>
        {children}
      </body>
    </html>
  );
}
