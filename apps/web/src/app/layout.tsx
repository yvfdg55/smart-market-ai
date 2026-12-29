import type { Metadata } from "next";
import type { ReactNode } from "react";

import { dirOf } from "@/lib/i18n";
import { getLocale } from "@/lib/server-locale";

import "./globals.css";

export const metadata: Metadata = {
  title: "Smart Market AI",
  description: "Multi-vendor marketplace with local AI",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  return (
    <html lang={locale} dir={dirOf(locale)}>
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
