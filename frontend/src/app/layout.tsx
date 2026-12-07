import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FPL Scout — Fantasy Premier League Assistant",
  description:
    "Your personal Fantasy Premier League scout for transfers, captaincy picks, fixture analysis, and squad strategy.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
