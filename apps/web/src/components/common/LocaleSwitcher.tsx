"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { setLocaleAction } from "@/app/actions";

export function LocaleSwitcher({ locale, label }: { locale: "ar" | "en"; label: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <button
      type="button"
      disabled={pending}
      onClick={() =>
        startTransition(async () => {
          await setLocaleAction(locale === "ar" ? "en" : "ar");
          router.refresh();
        })
      }
      className="rounded-lg border border-line px-2 py-1 text-xs hover:bg-surface"
    >
      {label}
    </button>
  );
}
