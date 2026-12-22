import { readFileSync } from "node:fs";
import path from "node:path";
import type { ComponentProps, ReactNode } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ObjectiveView } from "@/app/(console)/business/[id]/objective-view";
import { BusinessView } from "@/app/(console)/business/business-view";
import { SettingsView } from "@/app/(console)/settings/settings-view";
import { Providers } from "@/components/providers";
import { MockClient } from "@/lib/api/mock-client";
import { ROUTES, type CallOptions, type RouteName, type RouteResult } from "@/lib/api/routes";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: ComponentProps<"a"> & { href: string }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

class Recorder extends MockClient {
  calls: Array<{ name: RouteName; options?: CallOptions }> = [];
  constructor(private readonly role = "admin") {
    super({ latencyMs: [0, 0] });
  }
  override async call<N extends RouteName>(name: N, options?: CallOptions): Promise<RouteResult<N>> {
    if (ROUTES[name].method === "POST") this.calls.push({ name, options });
    const result = await super.call(name, options);
    return name === "me" ? ({ ...(result as object), role: this.role } as RouteResult<N>) : result;
  }
}

function show(ui: ReactNode, client = new Recorder()) {
  render(<Providers client={client}>{ui}</Providers>);
  return { client, user: userEvent.setup() };
}

describe("Business", () => {
  it("shows figures, including ones that can't be computed", async () => {
    show(<BusinessView />);
    const figures = await screen.findByRole("region", { name: "Key figures" });
    expect(within(figures).getByText("$48,213.00")).toBeInTheDocument();
    expect(within(figures).getByText("—")).toBeInTheDocument();
  });

  it("stops autonomy with one click", async () => {
    const { user, client } = show(<BusinessView />);
    await user.click(await screen.findByRole("button", { name: /Stop all autonomy/ }));
    expect(await screen.findByText("Autonomy off")).toBeInTheDocument();
    expect(client.calls.map((c) => c.name)).toEqual(["stopAutonomy"]);
  });

  it("creates an objective", async () => {
    const { user, client } = show(<BusinessView />);
    await user.click(await screen.findByRole("button", { name: /New objective/ }));
    const create = await screen.findByRole("button", { name: "Create objective" });
    expect(create).toBeDisabled();
    await user.type(screen.getByLabelText("What should improve?"), "Fewer late parcels");
    await user.click(screen.getByRole("checkbox", { name: /operations/i }));
    await user.click(create);
    expect(await screen.findByText("Fewer late parcels")).toBeInTheDocument();
    expect(client.calls[0].options?.body).toMatchObject({
      name: "Fewer late parcels",
      config: { workflows: ["operations"], holdout_rate: 0.2, interval_hours: null },
    });
  });

  it("offers viewers nothing they aren't allowed to do", async () => {
    show(<BusinessView />, new Recorder("viewer"));
    await screen.findByRole("region", { name: "Key figures" });
    expect(screen.queryByRole("button", { name: /Stop all|New objective/ })).toBeNull();
  });
});

describe("Objective", () => {
  it("labels simulated results and doesn't claim an unclear effect", async () => {
    show(<ObjectiveView id="obj_demo1" />);
    const effect = await screen.findByRole("region", { name: "Effect" });
    expect(within(effect).getByText(/No clear effect/)).toBeInTheDocument();
    expect(within(effect).getByText(/not a business result/)).toBeInTheDocument();
  });

  it("starts a run and lists what it did", async () => {
    const { user } = show(<ObjectiveView id="obj_demo1" />);
    await user.click(await screen.findByRole("button", { name: /Run now/ }));
    expect(await screen.findByText(/12 would have been done, 2 left alone/)).toBeInTheDocument();
  });
});

describe("Settings", () => {
  it("saves the whole set of controls", async () => {
    const { user, client } = show(<SettingsView />);
    await user.selectOptions(await screen.findByLabelText("What the business may do on its own"), "live");
    await user.click(screen.getByRole("checkbox", { name: "change_price" }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    expect(client.calls[0]).toMatchObject({
      name: "saveControls",
      options: { body: { autonomy: "live", paused_actions: ["change_price"] } },
    });
  });

  it("is read-only below administrator", async () => {
    show(<SettingsView />, new Recorder("manager"));
    expect(await screen.findByLabelText("What the business may do on its own")).toBeDisabled();
    expect(screen.queryByRole("region", { name: "Operators" })).toBeNull();
  });
});

describe("route drift against src/psa/api/business.py", () => {
  it("lists exactly the routes the API has", () => {
    const py = readFileSync(path.resolve(import.meta.dirname, "../../src/psa/api/business.py"), "utf8");
    const api = [...py.matchAll(/@router\.(get|post)\("([^"]+)"/g)].map((m) => `${m[1].toUpperCase()} ${m[2]}`);
    const web = Object.entries(ROUTES)
      .filter(([name]) => name !== "me")
      .map(([, r]) => `${r.method} ${typeof r.path === "string" ? r.path : r.path("X")}`);
    const clean = (route: string) => route.replace(/\{[a-z_]+\}/, "X");
    expect(web.sort()).toEqual(api.map(clean).sort());
  });
});
