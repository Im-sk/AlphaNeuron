import { useEffect, useState } from "react";
import { Eye, EyeOff, Lock, User } from "lucide-react";
import { api } from "@/api/client";
import { ThemeToggle } from "@/components/ThemeToggle";
import { AlphaNeuronLockup } from "@/components/AlphaNeuronLockup";

interface Props {
  onSuccess: () => void;
}

export function LoginPage({ onSuccess }: Props) {
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [prefillDone, setPrefillDone] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const d = await api.loginDefaults();
        if (cancelled) return;
        if (d.exposed) {
          setUser(d.username);
          setPassword(d.password);
        }
      } catch {
        if (!cancelled) {
          setUser("admin");
          setPassword("admin@123");
        }
      } finally {
        if (!cancelled) setPrefillDone(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      await api.login(user, password);
      onSuccess();
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      if (
        msg.includes("timed out") ||
        msg.includes("AbortError") ||
        msg.includes("aborted")
      ) {
        setErr(
          "Sign-in timed out. Start the API on 127.0.0.1:8000 (e.g. uvicorn) so Vite can proxy /api."
        );
      } else if (msg.includes("Failed to fetch")) {
        setErr(
          "Cannot reach the API. Start the backend on 127.0.0.1:8000 and use this page via http://localhost:5173 (not an HTML file)."
        );
      } else {
        setErr(
          msg.trim().length > 0
            ? msg
            : "Could not sign in. Check username and password."
        );
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-full flex flex-col relative overflow-hidden">
      <div className="login-ambient" aria-hidden>
        <div className="login-orb login-orb-1" />
        <div className="login-orb login-orb-2" />
        <div className="login-orb login-orb-3" />
        <div className="login-orb login-orb-4" />
        <div className="login-ambient-veil" />
        <div className="login-ambient-glass" />
        <div className="login-ambient-shine" />
        <div className="login-mesh" />
      </div>
      <div className="absolute top-4 right-4 z-20">
        <ThemeToggle />
      </div>
      <div className="flex-1 flex items-center justify-center p-6 relative z-10">
        <div className="glass-modal modal-enter theme-morph-fast w-full max-w-[400px] rounded-3xl p-8 md:p-10">
          <div className="flex flex-col items-center text-center">
            <AlphaNeuronLockup markSize={48} />
            <p className="text-sm text-muted mt-1.5">
              Sign in to your portfolio summary
            </p>
          </div>

          <form onSubmit={onSubmit} className="mt-8 space-y-4">
            <div>
              <label htmlFor="login-user" className="kpi-label">
                User ID
              </label>
              <div className="glass-well mt-1.5 flex items-center gap-2.5 rounded-2xl px-3.5 py-2.5 transition-all focus-within:border-brand/60 focus-within:ring-2 focus-within:ring-brand/20">
                <User className="text-muted shrink-0" size={18} />
                <input
                  id="login-user"
                  type="text"
                  autoComplete="username"
                  value={user}
                  onChange={(e) => setUser(e.target.value)}
                  disabled={!prefillDone}
                  className="w-full bg-transparent outline-none text-sm text-fg placeholder:text-muted/60 disabled:opacity-60"
                />
              </div>
            </div>
            <div>
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="login-password" className="kpi-label">
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="text-xs text-muted hover:text-fg flex items-center gap-1 shrink-0"
                >
                  {showPassword ? (
                    <><EyeOff size={14} /> Hide</>
                  ) : (
                    <><Eye size={14} /> Show</>
                  )}
                </button>
              </div>
              <div className="glass-well mt-1.5 flex items-center gap-2.5 rounded-2xl px-3.5 py-2.5 transition-all focus-within:border-brand/60 focus-within:ring-2 focus-within:ring-brand/20">
                <Lock className="text-muted shrink-0" size={18} />
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  disabled={!prefillDone}
                  className="w-full bg-transparent outline-none text-sm text-fg placeholder:text-muted/60 disabled:opacity-60"
                />
              </div>
            </div>
            {err ? (
              <p className="text-sm text-neg text-center" role="alert">
                {err}
              </p>
            ) : null}
            <button
              type="submit"
              disabled={busy || !prefillDone}
              className="btn-primary w-full py-3 rounded-2xl"
            >
              {busy ? "Signing in…" : !prefillDone ? "Loading…" : "Sign in"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
