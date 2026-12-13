import { redirect } from "next/navigation";
import { auth } from "../../lib/auth/server";
import { deleteAccount } from "./actions";

export default async function AccountPage() {
  const { data: session } = await auth.getSession();
  if (!session?.user) redirect("/auth");

  return <main className="account-page">
    <section className="account-panel">
      <p className="auth-kicker">ACCOUNT SETTINGS</p>
      <h1>Your account</h1>
      <p>{session.user.email || "Signed-in account"}</p>
      <p>Export the application data attached to your account, or permanently delete your account and its owner-linked records.</p>
      <div className="account-actions"><a href="/api/v1/account/export">Download account data (JSON)</a><a href="/">Back to Council</a></div>
      <form className="account-delete" action={deleteAccount}>
        <h2>Delete account</h2>
        <p>This permanently deletes your Neon Auth account and its linked Council sessions, approvals and integration records. This cannot be undone.</p>
        <label>Type DELETE to confirm<input name="confirmation" required pattern="DELETE" minLength={6} maxLength={6} autoComplete="off" /></label>
        <button type="submit">Permanently delete my account</button>
      </form>
    </section>
  </main>;
}
