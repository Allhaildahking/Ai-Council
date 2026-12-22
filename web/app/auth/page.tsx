"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Eye, EyeOff, ShieldCheck, Sparkles, Users, Zap } from "lucide-react";
import { authClient } from "../../lib/auth/client";
import "./auth.css";

type Mode = "sign-in" | "sign-up" | "verify" | "forgot" | "reset";

function assertNoAuthError(result: unknown, fallback: string): void {
  if (!result || typeof result !== "object" || !("error" in result)) return;
  const authError = (result as { error?: unknown }).error;
  if (!authError) return;
  if (authError instanceof Error) throw authError;
  if (typeof authError === "string") throw new Error(authError);
  if (typeof authError === "object" && authError !== null && "message" in authError) {
    const message = (authError as { message?: unknown }).message;
    if (typeof message === "string" && message.trim()) throw new Error(message);
  }
  throw new Error(fallback);
}

async function hasActiveSession(): Promise<boolean> {
  const result = await authClient.getSession();
  assertNoAuthError(result, "Unable to confirm your sign-in. Please try again.");
  const data = (result as { data?: { session?: unknown; user?: unknown } | null }).data;
  return Boolean(data?.session && data.user);
}
const labels: Record<Mode, string> = {
  "sign-in": "Enter AI Council", "sign-up": "Create your account", verify: "Verify email",
  forgot: "Send reset code", reset: "Save new password",
};

const headings: Record<Mode, string> = {
  "sign-in": "Welcome back.", "sign-up": "Your seat is waiting.", verify: "Check your inbox.",
  forgot: "Let's get you back in.", reset: "Set a new password.",
};

const descriptions: Record<Mode, string> = {
  "sign-in": "Sign in to pick up where your conversations left off.",
  "sign-up": "Create an account and bring your AI conversations together.",
  verify: "Enter the one-time code sent to your email address.",
  forgot: "Enter your email and we'll send a password reset code if an account exists.",
  reset: "Enter the code from your email and choose a new password.",
};

export default function AuthPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("sign-in");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [showPassword, setShowPassword] = useState(false);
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

  function changeMode(next: Mode) {
    setMode(next); setError(""); setNotice(""); setPassword(""); setOtp("");
  }

  async function resendCode() {
    setError(""); setNotice("");
    try {
      const cleanEmail = email.trim().toLowerCase();
      if (mode === "verify") {
        const result = await authClient.emailOtp.sendVerificationOtp({ email: cleanEmail, type: "email-verification" });
        assertNoAuthError(result, "Unable to send a new verification code.");
        setNotice("A new verification code has been sent.");
      } else if (mode === "reset") {
        const result = await authClient.forgetPassword.emailOtp({ email: cleanEmail });
        assertNoAuthError(result, "Unable to send a password reset code.");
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
        const result = await authClient.signIn.email({ email: cleanEmail, password });
        assertNoAuthError(result, "Sign-in failed. Check your details and try again.");
        if (!(await hasActiveSession())) {
          throw new Error("Sign-in completed without creating an active session. Please try again.");
        }
        router.replace("/"); router.refresh();
      } else if (mode === "sign-up") {
        const result = await authClient.signUp.email({ email: cleanEmail, name: name.trim(), password });
        assertNoAuthError(result, "Account creation failed. Please try again.");
        setNotice("Check your inbox for the verification code.");
        setMode("verify");
      } else if (mode === "verify") {
        const result = await authClient.emailOtp.verifyEmail({ email: cleanEmail, otp: otp.trim() });
        assertNoAuthError(result, "Email verification failed. Check the code and try again.");
        if (await hasActiveSession()) {
          router.replace("/"); router.refresh();
        } else {
          setMode("sign-in");
          setPassword("");
          setNotice("Your email is verified. Sign in to continue.");
        }
      } else if (mode === "forgot") {
        const result = await authClient.forgetPassword.emailOtp({ email: cleanEmail });
        assertNoAuthError(result, "Unable to request a password reset.");
        setNotice("If the account exists, a reset code has been sent.");
        setMode("reset");
      } else {
        const result = await authClient.emailOtp.resetPassword({ email: cleanEmail, otp: otp.trim(), password });
        assertNoAuthError(result, "Password reset failed. Check the code and try again.");
        setNotice("Password reset. Sign in with your new password.");
        setMode("sign-in");
      }
    } catch (caught) {
      setError((caught instanceof Error ? caught.message : "Authentication failed. Try again.").slice(0, 240));
    } finally { setBusy(false); }
  }

  const showEmail = mode !== "reset";
  const showPasswordField = mode === "sign-in" || mode === "sign-up" || mode === "reset";

  return <main className="council-auth">
    <div className="auth-topbar">
      <a className="auth-wordmark" href="/auth" aria-label="AI Council home"><span className="auth-symbol"><Sparkles size={17}/></span><span>AI <b>COUNCIL</b></span></a>
      <span className="auth-top-note"><span className="auth-live-dot"/> PRIVATE AI WORKSPACE</span>
    </div>

    <div className="auth-layout">
      <section className="auth-story" aria-label="About AI Council">
        <div className="story-orbit orbit-one"/><div className="story-orbit orbit-two"/>
        <div className="story-content">
          <div className="story-label"><span/> MULTI-MODEL THINKING SPACE</div>
          <h1>Better questions.<br/><span>Stronger answers.</span></h1>
          <p>Bring multiple AI models into one conversation. Compare perspectives, challenge ideas, and get to a clearer answer.</p>
          <div className="story-visual" aria-hidden="true">
            <div className="visual-grid"/>
            <div className="visual-core"><Sparkles size={30}/></div>
            <div className="visual-node node-a"><span className="node-dot"/> GROQ <small>FAST REASONING</small></div>
            <div className="visual-node node-b"><span className="node-dot"/> GEMINI <small>ANALYSIS</small></div>
            <div className="visual-node node-c"><span className="node-dot"/> COUNCIL <small>ONE DISCUSSION</small></div>
            <div className="visual-line line-a"/><div className="visual-line line-b"/><div className="visual-line line-c"/>
          </div>
          <div className="story-points">
            <div><Users size={15}/><span>Multiple perspectives</span></div>
            <div><Zap size={15}/><span>One connected workspace</span></div>
            <div><ShieldCheck size={15}/><span>Your conversations, protected</span></div>
          </div>
        </div>
        <div className="story-footer"><span>THINK TOGETHER. MOVE FORWARD.</span><span>AI COUNCIL / 01</span></div>
      </section>

      <section className="auth-panel-wrap">
        <div className="auth-panel">
          <div className="panel-mobile-brand"><span className="auth-symbol"><Sparkles size={16}/></span> AI COUNCIL</div>
          <div className="panel-eyebrow">{mode === "sign-in" ? "YOUR WORKSPACE AWAITS" : mode === "sign-up" ? "GET STARTED" : "ACCOUNT ACCESS"}</div>
          <h2>{headings[mode]}</h2>
          <p className="panel-description">{descriptions[mode]}</p>

          {(mode === "sign-in" || mode === "sign-up") && <div className="social-auth" aria-label="Continue with a social account">
            <button type="button" data-auth-provider="google" disabled title="Google sign-in is coming soon">Continue with Google · Coming soon</button>
            <button type="button" data-auth-provider="apple" disabled title="Apple sign-in is coming soon">Continue with Apple · Coming soon</button>
          </div>}

          <form onSubmit={submit} className="auth-form">
            {mode === "sign-up" && <label className="auth-field"><span>Full name</span><input value={name} onChange={e=>setName(e.target.value)} autoComplete="name" minLength={2} maxLength={80} placeholder="How should we call you?" required/></label>}
            {showEmail && <label className="auth-field"><span>Email address</span><input type="email" value={email} onChange={e=>setEmail(e.target.value)} autoComplete="email" maxLength={254} placeholder="you@example.com" required/></label>}
            {showPasswordField && <label className="auth-field"><span>{mode === "reset" ? "New password" : "Password"}<span className="field-hint">{mode === "sign-up" || mode === "reset" ? "8+ characters" : ""}</span></span><div className="password-wrap"><input type={showPassword ? "text" : "password"} value={password} onChange={e=>setPassword(e.target.value)} autoComplete={mode==="sign-in"?"current-password":"new-password"} minLength={8} maxLength={128} placeholder="Enter your password" required/><button type="button" className="password-toggle" onClick={()=>setShowPassword(v=>!v)} aria-label={showPassword?"Hide password":"Show password"}>{showPassword ? <EyeOff size={16}/> : <Eye size={16}/>}</button></div></label>}
            {(mode === "verify" || mode === "reset") && <label className="auth-field"><span>One-time code</span><input inputMode="numeric" autoComplete="one-time-code" value={otp} onChange={e=>setOtp(e.target.value.replace(/\s/g,"").slice(0,12))} minLength={6} maxLength={12} placeholder="Enter the code from your email" required/></label>}
            {error && <p className="auth-feedback auth-error" role="alert">{error}</p>}
            {notice && <p className="auth-feedback auth-notice" role="status">{notice}</p>}
            <button className="auth-submit" type="submit" disabled={busy}>{busy ? <><span className="auth-spinner"/> Please wait…</> : <>{labels[mode]} <ArrowRight size={17}/></>}</button>
          </form>

          <div className="auth-secondary">
            {mode === "sign-in" && <><button type="button" onClick={()=>changeMode("forgot")}>Forgot password?</button><button type="button" onClick={()=>changeMode("verify")}>Verify email</button></>}
            {mode === "forgot" && <button type="button" onClick={()=>changeMode("sign-in")}>Back to sign in</button>}
            {mode === "verify" && <><button type="button" onClick={resendCode}>Resend code</button><button type="button" onClick={()=>changeMode("sign-in")}>Back to sign in</button></>}
            {mode === "reset" && <><button type="button" onClick={resendCode}>Resend code</button><button type="button" onClick={()=>changeMode("sign-in")}>Back to sign in</button></>}
          </div>
          <div className="auth-divider"><span>OR</span></div>
          <p className="auth-create">{mode === "sign-in" ? "New to AI Council?" : "Already have an account?"} <button type="button" onClick={()=>changeMode(mode === "sign-up" ? "sign-in" : "sign-up")}>{mode === "sign-up" ? "Sign in" : "Create account"}</button></p>
          <div className="auth-security"><ShieldCheck size={14}/><span>Secure account access · Email verification required</span></div>
        </div>
      </section>
    </div>
    <footer className="auth-bottom"><span>© AI COUNCIL</span><span>YOUR IDEAS. MORE PERSPECTIVES.</span></footer>
  </main>;
}
