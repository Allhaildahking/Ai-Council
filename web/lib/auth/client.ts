"use client";

import { createAuthClient } from "@neon/auth/next";

export const authClient = createAuthClient();

export async function getAuthJwt(): Promise<string | null> {
  const result = await authClient.token();
  if (result.error) {
    const message = (result.error as { message?: string }).message;
    throw new Error(message || "Unable to retrieve your Neon session token.");
  }
  const token = result.data?.token;
  return typeof token === "string" && token.trim() ? token : null;
}
