import { FormEvent, useState } from "react";
import { api, ApiError, AuthStatus } from "../api";
import { Logo } from "../App";
import { Alert } from "../components/ui";

export default function Login({ status, onDone }: { status: AuthStatus; onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const setup = status.setupRequired;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(setup ? "/api/v1/auth/setup" : "/api/v1/auth/login", { method: "POST", json: { username, password } });
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <form className="login-panel" onSubmit={submit}>
        <div className="login-header">
          <Logo size={48} />
          Ladlarr
        </div>
        <div className="login-body">
          <p className="muted">
            {setup
              ? "Create the account that signs in to this Ladlarr. There is one account; the API key covers other tools."
              : "Sign in to continue."}
          </p>
          <label>
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={setup ? "new-password" : "current-password"}
              minLength={setup ? 8 : undefined}
              required
            />
          </label>
          {error && <Alert kind="danger">{error}</Alert>}
          <button className="btn btn-primary" disabled={busy}>{setup ? "Create Account" : "Login"}</button>
        </div>
      </form>
    </div>
  );
}
