"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, MOCK_PASSCODE } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function safeNext(raw: string | null): string {
  return raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/chat";
}

export function LoginForm() {
  const { client, token, ready, sessionExpired, login } = useAuth();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [passcode, setPasscode] = useState("");
  const [username, setUsername] = useState("");
  const [named, setNamed] = useState(client.mode === "live" && process.env.NEXT_PUBLIC_DEMO_LOGIN !== "true");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (ready && token) router.replace(next);
  }, [ready, token, next, router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(passcode, named ? username : undefined);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed. Try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card className="w-full max-w-sm [--card-spacing:--spacing(6)]">
      <CardHeader>
        <div className="mb-3 flex size-11 items-center justify-center rounded-2xl border border-glass-edge bg-glass-inset shadow-[inset_0_1px_0_0_var(--glass-highlight)]">
          <ShieldCheck aria-hidden className="size-5 text-emerald-700 dark:text-emerald-300" />
        </div>
        <CardTitle className="text-xl font-semibold tracking-tight">Larkspur Policy Console</CardTitle>
        <CardDescription>
          {named ? "Sign in with your operator account." : "Enter the demo passcode to continue."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {sessionExpired && (
          <p role="status" className="mb-4 rounded-xl border border-amber-600/30 bg-amber-50/80 px-3 py-2 text-xs text-amber-900 dark:border-amber-300/25 dark:bg-amber-400/10 dark:text-amber-200">
            Your session expired. Sign in again to continue.
          </p>
        )}
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          {named && (
            <div className="space-y-1.5">
              <Label htmlFor="username">Username</Label>
              <Input
                id="username"
                autoComplete="username"
                autoFocus
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="passcode">{named ? "Password" : "Passcode"}</Label>
            <Input
              id="passcode"
              type="password"
              autoComplete="current-password"
              autoFocus={!named}
              required
              value={passcode}
              onChange={(e) => setPasscode(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "passcode-error" : undefined}
            />
            {error && (
              <p id="passcode-error" role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
          </div>
          <Button type="submit" size="lg" className="w-full" disabled={submitting || !passcode || (named && !username)}>
            {submitting ? "Signing in…" : "Sign in"}
          </Button>
          {client.mode === "live" && (
            <Button type="button" variant="link" size="xs" onClick={() => setNamed(!named)}>
              {named ? "Use the demo passcode" : "Use an operator account"}
            </Button>
          )}
          {client.mode === "mock" && (
            <p className="text-xs text-muted-foreground">
              Mock mode — passcode is <code className="font-mono">{MOCK_PASSCODE}</code>.
            </p>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
