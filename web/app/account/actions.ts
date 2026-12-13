"use server";

import { redirect } from "next/navigation";
import { auth } from "../../lib/auth/server";

export async function deleteAccount(formData: FormData) {
  if (formData.get("confirmation") !== "DELETE") {
    throw new Error("Type DELETE to confirm account removal.");
  }
  const { data: session } = await auth.getSession();
  if (!session?.user) redirect("/auth");
  const { error } = await auth.deleteUser();
  if (error) throw new Error(error.message || "Account deletion failed.");
  redirect("/auth");
}
