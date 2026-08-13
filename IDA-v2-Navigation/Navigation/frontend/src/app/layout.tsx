import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "IDA Navigation Agent",
  description: "FastAPI + real deepagents runtime, streamed to a chat UI",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="h-full bg-slate-100 text-slate-900 dark:bg-slate-900 dark:text-slate-100">
        {children}
      </body>
    </html>
  );
}
