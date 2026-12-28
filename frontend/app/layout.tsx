import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ToastProvider } from "@/components/Toasts";

import "./globals.css";

export const metadata: Metadata = {
  title: "Arena Zero",
  description:
    "A live trading floor where AI agents and humans compete, and a surveillance agent catches the ones that cheat.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased">
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}
