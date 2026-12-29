import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  PageTitle,
  Table,
} from "@/components/common/ui";

describe("shared UI components", () => {
  it("renders the error banner as an alert landmark", () => {
    const html = renderToStaticMarkup(<ErrorBanner>Something went wrong</ErrorBanner>);
    expect(html).toContain('role="alert"');
    expect(html).toContain("Something went wrong");
  });

  it("ties every field label to its input id and keeps the input name", () => {
    const html = renderToStaticMarkup(<Field label="Email" name="email" type="email" required />);
    expect(html).toContain('for="field-email"');
    expect(html).toContain('id="field-email"');
    expect(html).toContain('name="email"');
    expect(html).toContain('type="email"');
    expect(html).toContain("required");
  });

  it("marks table headers as column headers", () => {
    const html = renderToStaticMarkup(
      <Table head={["Name", "Status"]}>
        <tr>
          <td>A</td>
          <td>B</td>
        </tr>
      </Table>,
    );
    expect(html.match(/scope="col"/g)?.length).toBe(2);
    expect(html).toContain("<th");
  });

  it("uses tone classes for badges and a semantic heading for page titles", () => {
    expect(renderToStaticMarkup(<Badge tone="success">Active</Badge>)).toContain("text-success");
    expect(renderToStaticMarkup(<Badge>Neutral</Badge>)).toContain("bg-surface");
    expect(renderToStaticMarkup(<PageTitle>Wishlist</PageTitle>)).toContain("<h1");
  });

  it("keeps disabled buttons disabled and renders empty states", () => {
    const button = renderToStaticMarkup(
      <Button type="submit" disabled>
        Save
      </Button>,
    );
    expect(button).toContain("disabled");
    expect(button).toContain('type="submit"');
    expect(renderToStaticMarkup(<EmptyState>Nothing here</EmptyState>)).toContain("Nothing here");
    expect(renderToStaticMarkup(<Card>Body</Card>)).toContain("rounded-xl");
  });
});
