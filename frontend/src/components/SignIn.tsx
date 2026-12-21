import { useState, type FormEvent } from "react";
import { sessionChanged } from "@/api/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export function SignIn() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(form)),
      });
      if (response.ok) {
        sessionChanged();
        return;
      }
      setError(response.status === 401 ? "Incorrect username or password" : "Could not sign in");
    } catch {
      setError("Could not reach MRui");
    }
    setPending(false);
  }

  return (
    <main className="min-h-dvh grid place-items-center p-6">
      <form className="w-full max-w-xs space-y-4" onSubmit={submit}>
        <h1 className="flex items-center gap-2 text-lg font-semibold">
          <img src="/logo.svg" alt="" className="size-6" /> Sign in to MRui
        </h1>
        <label className="block">Username
          <Input className="mt-1" name="username" autoComplete="username" required />
        </label>
        <label className="block">Password
          <Input className="mt-1" name="password" type="password" autoComplete="current-password" required />
        </label>
        {error && <p role="alert" className="text-destructive">{error}</p>}
        <Button className="w-full" disabled={pending}>{pending ? "Signing in…" : "Sign in"}</Button>
      </form>
    </main>
  );
}
