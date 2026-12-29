import Link from "next/link";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";

type Tone = "neutral" | "brand" | "success" | "danger";

const BADGE_TONE: Record<Tone, string> = {
  neutral: "bg-surface text-muted border-line",
  brand: "bg-brand/10 text-brand border-brand/30",
  success: "bg-success/10 text-success border-success/30",
  danger: "bg-danger/10 text-danger border-danger/30",
};

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-xl border border-line bg-surface p-4 ${className}`}>{children}</div>;
}

export function PageTitle({ children }: { children: ReactNode }) {
  return <h1 className="mb-4 text-2xl font-bold">{children}</h1>;
}

export function Button({
  children,
  variant = "primary",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" }) {
  const styles =
    variant === "primary"
      ? "bg-brand text-white hover:bg-brand-strong"
      : variant === "danger"
        ? "bg-danger text-white"
        : "border border-line bg-canvas hover:bg-surface";
  return (
    <button
      {...rest}
      className={`inline-flex items-center justify-center rounded-lg px-3 py-2 text-sm font-medium disabled:opacity-50 ${styles} ${className}`}
    >
      {children}
    </button>
  );
}

export function LinkButton({
  href,
  children,
  variant = "ghost",
}: {
  href: string;
  children: ReactNode;
  variant?: "primary" | "ghost";
}) {
  const styles = variant === "primary" ? "bg-brand text-white hover:bg-brand-strong" : "border border-line bg-canvas hover:bg-surface";
  return (
    <Link href={href} className={`inline-flex items-center justify-center rounded-lg px-3 py-2 text-sm font-medium ${styles}`}>
      {children}
    </Link>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  return <span className={`inline-block rounded-full border px-2 py-0.5 text-xs ${BADGE_TONE[tone]}`}>{children}</span>;
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="rounded-lg border border-dashed border-line p-6 text-center text-muted">{children}</p>;
}

export function ErrorBanner({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
      {children}
    </p>
  );
}

export function Field({
  label,
  name,
  ...rest
}: InputHTMLAttributes<HTMLInputElement> & { label: string; name: string }) {
  const id = `field-${name}`;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <input
        id={id}
        name={name}
        {...rest}
        className="rounded-lg border border-line bg-canvas px-3 py-2 text-sm"
      />
    </div>
  );
}

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-start text-sm">
        <thead>
          <tr className="border-b border-line text-start text-muted">
            {head.map((cell) => (
              <th key={cell} scope="col" className="px-2 py-2 text-start font-medium">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
