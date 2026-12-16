// Drop cached images and pending forms in every tab when the account changes.
const changes = new BroadcastChannel("mrui-session");
changes.onmessage = () => window.location.reload();

export function sessionChanged() {
  changes.postMessage("changed");
  window.location.reload();
}

export async function fetchSession() {
  const response = await fetch("/api/session");
  if (response.status === 401) return false;
  if (!response.ok) throw new Error("Could not reach MRui");
  return (await response.json()) as string | null;
}
