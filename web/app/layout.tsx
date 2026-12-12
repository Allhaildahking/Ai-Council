import type { Metadata } from "next";
import "./globals.css";
import "./session-polish.css";
export const metadata: Metadata = { title: "AI Council", description: "One room. Multiple minds. Better answers." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode> }) {
  return <html lang="en"><body>{children}</body></html>;
}
