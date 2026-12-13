"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { authClient } from "../../lib/auth/client";

type Mode = "sign-in" | "sign-up" | "verify" | "forgot" | "reset";
const labels: Record<Mode, string> = {
  "sign-in": "Sign in", "sign-up": "Create account", verify: "Verify email",
  forgot: "Send reset code", reset: "Reset password",
};

export default function AuthPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("sign-in");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const requestedEmail = params.get("email");
    const requestedMode = params.get("mode");
    if (requestedEmail && requestedEmail.length <= 254) setEmail(requestedEmail);
    if (requestedMode === "verify") setMode("verify");
  }, []);

  async function resendCode() {
    setError(""); setNotice("");
    try {
      const cleanEmail = email.trim().toLowerCase();
      if (mode === "verify") {
        await authClient.emailOtp.sendVerificationOtp({ email: cleanEmail, type: "email-verification" });
        setNotice("A new verification code has been sent.");
      } else if (mode === "reset") {
        await authClient.forgetPassword.emailOtp({ email: cleanEmail });
        setNotice("A new reset code has been sent if the account exists.");
      }
    } catch (caught) {
      setError((caught instanceof Error ? caught.message : "Unable to send a new code.").slice(0, 240));
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    const cleanEmail = email.trim().toLowerCase();
    try {
      if (mode === "sign-in") {
        await authClient.signIn.email({ email: cleanEmail, password });
        router.replace("/"); router.refresh();
      } else if (mode === "sign-up") {
        await authClient.signUp.email({ email: cleanEmail, name: name.trim(), password });
        setNotice("Check your inbox for the verification code.");
        setMode("verify");
      } else if (mode === "verify") {
        await authClient.emailOtp.verifyEmail({ email: cleanEmail, otp: otp.trim() });
        router.replace("/"); router.refresh();
      } else if (mode === "forgot") {
        await authClient.forgetPassword.emailOtp({ email: cleanEmail });
        setNotice("If the account exists, a reset code has been sent.");
        setMode("reset");
      } else {
        await authClient.emailOtp.resetPassword({ email: cleanEmail, otp: otp.trim(), password });
        setNotice("Password reset. Sign in with your new password.");
        setMode("sign-in");
      }
    } catch (caught) {
      setError((caught instanceof Error ? caught.message : "Authentication failed. Try again.").slice(0, 240));
    } finally { setBusy(false); }
  }

  return <main className="auth-page"><section className="auth-card">
    <div className="auth-brand">◎ <span>AI COUNCIL</span></div>
    <p className="auth-kicker">PRIVATE WORKSPACE</p>
    <h1>{mode === "sign-in" ? "Welcome back" : mode === "sign-up" ? "Create your account" : mode === "verify" ? "Verify your email" : mode === "forgot" ? "Reset your password" : "Choose a new password"}</h1>
    <p className="auth-description">{mode === "verify" ? "Your demo tester account is ready. Send a verification code to its email address, then enter the code below." : "Sign in to keep your Council conversations connected to your account."}</p>
    <form onSubmit={submit}>
      {mode === "sign-up" && <label>Name<input value={name} onChange={e=>setName(e.target.value)} autoComplete="name" minLength={2} maxLength={80} required /></label>}
      <label>Email address<input type="email" value={email} onChange={e=>setEmail(e.target.value)} autoComplete="email" maxLength={254} required /></label>
      {(mode === "sign-in" || mode === "sign-up" || mode === "reset") && <label>{mode === "reset" ? "New password" : "Password"}<input type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete={mode==="sign-in"?"current-password":"new-password"} minLength={8} maxLength={128} required /></label>}
      {(mode === "verify" || mode === "reset") && <label>One-time code<input inputMode="numeric" autoComplete="one-time-code" value={otp} onChange={e=>setOtp(e.target.value.replace(/\s/g,"").slice(0,12))} minLength={6} maxLength={12} required /></label>}
      {error && <p className="auth-error" role="alert">{error}</p>}
      {notice && <p className="auth-notice" role="status">{notice}</p>}
      <button type="submit" disabled={busy}>{busy ? "Please wait…" : labels[mode]}</button>
    </form>
    <div className="auth-switches">
      {mode !== "sign-in" && <button type="button" onClick={()=>{setMode("sign-in");setError("");}}>Sign in</button>}
      {mode !== "sign-up" && <button type="button" onClick={()=>{setMode("sign-up");setError("");}}>Create account</button>}
      {mode === "sign-in" && <><button type="button" onClick={()=>{setMode("forgot");setError("");}}>Forgot password?</button><button type="button" onClick={()=>{setMode("verify");setError("");}}>Verify email</button></>}
      {mode === "forgot" && <button type="button" onClick={()=>setMode("reset")}>I have a reset code</button>}
      {(mode === "verify" || mode === "reset") && <button type="button" onClick={resendCode}>Resend code</button>}
      {mode === "sign-up" && <button type="button" onClick={()=>setMode("verify")}>Enter verification code</button>}
    </div>
    <p className="auth-footnote">Email verification is required. Authentication and session security are managed by Neon.</p>
  </section></main>;
}
