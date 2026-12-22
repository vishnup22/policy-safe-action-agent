"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { Plus, Trash2 } from "lucide-react";
import { ErrorState, LoadingState, PageHeader } from "@/components/page";
import { Select } from "@/components/select";
import { Button } from "@/components/ui/button";
import { GlassPanel } from "@/components/ui/glass";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBusiness, useBusinessChange, useCan } from "@/lib/api/business";
import type { Autonomy, Connection, Controls, Limit, Operator, Role } from "@/lib/api/business-schemas";
import { formatDateTime } from "@/lib/utils";

const ROLES: Role[] = ["viewer", "reviewer", "manager", "admin"];

function Section({ title, about, children }: { title: string; about: string; children: ReactNode }) {
  return (
    <GlassPanel as="section" aria-label={title} className="mb-6 p-5">
      <h2 className="font-semibold">{title}</h2>
      <p className="mb-4 text-sm text-muted-foreground">{about}</p>
      {children}
    </GlassPanel>
  );
}

function LimitRow({
  limit,
  actions,
  disabled,
  onChange,
  onRemove,
}: {
  limit: Limit;
  actions: string[];
  disabled: boolean;
  onChange: (limit: Limit) => void;
  onRemove: () => void;
}) {
  const number = (value: string) => (value === "" ? null : Number(value));
  return (
    <li className="grid grid-cols-2 items-end gap-2 md:grid-cols-[2fr_1fr_1fr_1fr_auto]">
      <Label className="flex-col items-start">
        Action
        <Select value={limit.action} disabled={disabled} onChange={(e) => onChange({ ...limit, action: e.target.value })}>
          <option value="*">All actions together</option>
          {actions.map((a) => (
            <option key={a}>{a}</option>
          ))}
        </Select>
      </Label>
      <Label className="flex-col items-start">
        Hours
        <Input
          type="number"
          min={1}
          required
          value={limit.window_hours}
          disabled={disabled}
          onChange={(e) => onChange({ ...limit, window_hours: Number(e.target.value) })}
        />
      </Label>
      <Label className="flex-col items-start">
        Most dollars
        <Input
          type="number"
          min={0}
          step="0.01"
          value={limit.max_cents === null ? "" : limit.max_cents / 100}
          disabled={disabled}
          onChange={(e) => {
            const dollars = number(e.target.value);
            onChange({ ...limit, max_cents: dollars === null ? null : Math.round(dollars * 100) });
          }}
        />
      </Label>
      <Label className="flex-col items-start">
        Most times
        <Input
          type="number"
          min={0}
          value={limit.max_count ?? ""}
          disabled={disabled}
          onChange={(e) => onChange({ ...limit, max_count: number(e.target.value) })}
        />
      </Label>
      {!disabled && (
        <Button type="button" variant="ghost" size="icon" aria-label={`Remove limit on ${limit.action}`} onClick={onRemove}>
          <Trash2 aria-hidden />
        </Button>
      )}
    </li>
  );
}

function ControlsForm({ saved, editable }: { saved: Controls; editable: boolean }) {
  const [draft, setDraft] = useState(saved);
  const save = useBusinessChange("saveControls", "Settings saved");
  const change = (part: Partial<Controls>) => setDraft((now) => ({ ...now, ...part }));

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    const { autonomy, paused_actions, policies, limits } = draft;
    save.mutate({ body: { autonomy, paused_actions, policies, limits } });
  }

  return (
    <form onSubmit={onSubmit} className="space-y-6">
      <div className="max-w-sm space-y-1.5">
        <Label htmlFor="autonomy">What the business may do on its own</Label>
        <Select
          id="autonomy"
          value={draft.autonomy}
          disabled={!editable}
          onChange={(e) => change({ autonomy: e.target.value as Autonomy })}
        >
          <option value="off">Off: nothing</option>
          <option value="shadow">Shadow: decide and record, change nothing</option>
          <option value="live">Live: act within policy and limits</option>
        </Select>
      </div>
      <fieldset disabled={!editable}>
        <legend className="mb-2 text-sm font-medium">Paused actions (stopped for everyone, customers included)</legend>
        <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
          {draft.actions.map((action) => (
            <label key={action} className="flex items-center gap-2 font-mono text-xs">
              <input
                type="checkbox"
                checked={draft.paused_actions.includes(action)}
                onChange={(e) =>
                  change({
                    paused_actions: e.target.checked
                      ? [...draft.paused_actions, action]
                      : draft.paused_actions.filter((a) => a !== action),
                  })
                }
              />
              {action}
            </label>
          ))}
        </div>
      </fieldset>
      <div>
        <h3 className="mb-2 text-sm font-medium">Spending limits</h3>
        <ul className="space-y-3">
          {draft.limits.map((limit, i) => (
            <LimitRow
              key={i}
              limit={limit}
              actions={draft.actions}
              disabled={!editable}
              onChange={(next) => change({ limits: draft.limits.map((l, n) => (n === i ? next : l)) })}
              onRemove={() => change({ limits: draft.limits.filter((_, n) => n !== i) })}
            />
          ))}
        </ul>
        {draft.limits.length === 0 && <p className="text-sm text-muted-foreground">No limits beyond policy.</p>}
      </div>
      {editable && (
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending}>
            Save settings
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() =>
              change({ limits: [...draft.limits, { action: "*", window_hours: 24, max_cents: null, max_count: null }] })
            }
          >
            <Plus aria-hidden /> Add limit
          </Button>
        </div>
      )}
    </form>
  );
}

function Connections({ editable }: { editable: boolean }) {
  const { data = [] } = useBusiness("connections");
  const add = useBusinessChange("addConnection", "Store connected, read-only");
  const setMode = useBusinessChange("setConnectionMode", "Connection updated");

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    add.mutate({ body: { account: new FormData(event.currentTarget).get("account") } });
  }

  return (
    <>
      <ul className="space-y-3">
        {data.map((c) => (
          <li key={c.connection_id} className="flex flex-wrap items-center gap-3 text-sm">
            <span className="min-w-0 flex-1 basis-48">
              <span className="block font-medium">{c.account}</span>
              <span className="text-xs text-muted-foreground">
                {c.synced_at ? `Synced ${formatDateTime(c.synced_at)} UTC` : "Not synced yet"} · {c.waiting} webhooks
                waiting · {c.failed} failed
              </span>
            </span>
            <Select
              aria-label={`Mode of ${c.account}`}
              className="w-56"
              value={c.mode}
              disabled={!editable || setMode.isPending}
              onChange={(e) =>
                setMode.mutate({ id: c.connection_id, body: { mode: e.target.value as Connection["mode"] } })
              }
            >
              <option value="read_only">Read only</option>
              <option value="shadow">Shadow: record, don&apos;t write</option>
              <option value="live">Live: write approved changes</option>
            </Select>
          </li>
        ))}
      </ul>
      {data.length === 0 && <p className="text-sm text-muted-foreground">No store connected.</p>}
      {editable && (
        <form onSubmit={onSubmit} className="mt-4 flex max-w-lg items-end gap-2">
          <div className="flex-1 space-y-1.5">
            <Label htmlFor="shop">Shopify development store</Label>
            <Input id="shop" name="account" required placeholder="your-store.myshopify.com" />
          </div>
          <Button type="submit" variant="outline" disabled={add.isPending}>
            Connect
          </Button>
        </form>
      )}
    </>
  );
}

function Operators() {
  const { data = [] } = useBusiness("operators");
  const { data: me } = useBusiness("me");
  const add = useBusinessChange("addOperator", "Operator added");
  const change = useBusinessChange("changeOperator", "Operator updated and signed out");

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    add.mutate({ body: Object.fromEntries(new FormData(form)) }, { onSuccess: () => form.reset() });
  }

  const update = (o: Operator, part: Partial<Operator>) =>
    change.mutate({ id: o.operator_id, body: { role: o.role, status: o.status, ...part } });

  return (
    <>
      <ul className="space-y-2">
        {data.map((o) => {
          const self = o.username === me?.username;
          return (
            <li key={o.operator_id} className="flex flex-wrap items-center gap-3 text-sm">
              <span className="min-w-0 flex-1 font-medium">
                {o.username}
                {self && <span className="font-normal text-muted-foreground"> (you)</span>}
              </span>
              <Select
                aria-label={`Role of ${o.username}`}
                className="w-36"
                value={o.role}
                disabled={self || change.isPending}
                onChange={(e) => update(o, { role: e.target.value as Role })}
              >
                {ROLES.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </Select>
              <Button
                size="sm"
                variant="outline"
                disabled={self || change.isPending}
                onClick={() => update(o, { status: o.status === "active" ? "disabled" : "active" })}
              >
                {o.status === "active" ? "Disable" : "Enable"}
              </Button>
            </li>
          );
        })}
      </ul>
      <form onSubmit={onSubmit} className="mt-5 grid items-end gap-3 md:grid-cols-[1fr_1fr_auto_auto]">
        <div className="space-y-1.5">
          <Label htmlFor="new-username">Username</Label>
          <Input id="new-username" name="username" required autoComplete="off" />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="new-password">Password (12 characters or more)</Label>
          <Input id="new-password" name="password" type="password" required minLength={12} autoComplete="new-password" />
        </div>
        <Select aria-label="Role" name="role" defaultValue="viewer">
          {ROLES.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </Select>
        <Button type="submit" variant="outline" disabled={add.isPending}>
          Add operator
        </Button>
      </form>
    </>
  );
}

function OptOut() {
  const optOut = useBusinessChange("optOut", "No more marketing for this customer");
  return (
    <form
      className="flex max-w-lg items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const form = event.currentTarget;
        optOut.mutate({ id: String(new FormData(form).get("customer")) }, { onSuccess: () => form.reset() });
      }}
    >
      <div className="flex-1 space-y-1.5">
        <Label htmlFor="opt-out-id">Customer ID</Label>
        <Input id="opt-out-id" name="customer" required placeholder="cus_…" />
      </div>
      <Button type="submit" variant="outline" disabled={optOut.isPending}>
        Opt out
      </Button>
    </form>
  );
}

function Erasure() {
  const erase = useBusinessChange("eraseCustomer", "Customer erased");
  return (
    <form
      className="flex max-w-lg items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const id = String(new FormData(event.currentTarget).get("customer"));
        if (window.confirm(`Erase ${id}? This can't be undone.`)) erase.mutate({ id });
      }}
    >
      <div className="flex-1 space-y-1.5">
        <Label htmlFor="erase-id">Customer ID</Label>
        <Input id="erase-id" name="customer" required placeholder="cus_…" />
      </div>
      <Button type="submit" variant="destructive" disabled={erase.isPending}>
        Erase
      </Button>
    </form>
  );
}

function AccessLog() {
  const { data = [] } = useBusiness("accessLog");
  return (
    <div className="max-h-80 overflow-auto">
      <table className="w-full text-left text-xs">
        <thead className="text-muted-foreground">
          <tr>
            <th className="font-normal">When (UTC)</th>
            <th className="font-normal">Operator</th>
            <th className="font-normal">Action</th>
            <th className="font-normal">Record</th>
          </tr>
        </thead>
        <tbody>
          {data.map((row, i) => (
            <tr key={i} className="border-t border-glass-edge">
              <td className="py-1.5 pr-3 whitespace-nowrap">{formatDateTime(row.at)}</td>
              <td className="pr-3 font-mono">{row.operator_id}</td>
              <td className="pr-3 font-mono">{row.action}</td>
              <td className="font-mono break-all">{row.resource}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SettingsView() {
  const { data, error, isPending, refetch } = useBusiness("controls");
  const admin = useCan("admin");
  const reviewer = useCan("reviewer");
  if (isPending) return <LoadingState />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  return (
    <>
      <PageHeader
        title="Settings"
        description={
          admin
            ? "What agents may do for this business, and who may change it."
            : "What agents may do for this business. Only administrators can change it."
        }
      />
      <Section title="Controls" about="These hold whatever the policy allows. Every change is logged.">
        <ControlsForm key={JSON.stringify(data)} saved={data} editable={admin} />
      </Section>
      <Section title="Connected stores" about="Credentials stay in the server's environment. New stores start read-only.">
        <Connections editable={admin} />
      </Section>
      {reviewer && (
        <Section
          title="Stop marketing to a customer"
          about="For customers who ask for no more offers. Messages about their own orders still go out."
        >
          <OptOut />
        </Section>
      )}
      {admin && (
        <>
          <Section title="Operators" about="Changing a role signs that person out.">
            <Operators />
          </Section>
          <Section
            title="Erase a customer"
            about="Removes their contact details and messages. Amounts, dates and decisions stay for the accounts."
          >
            <Erasure />
          </Section>
          <Section title="Access log" about="The last 200 things operators opened or changed.">
            <AccessLog />
          </Section>
        </>
      )}
    </>
  );
}
