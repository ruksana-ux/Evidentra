import "./globals.css";
import type { Metadata, Viewport } from "next";

export const metadata: Metadata = {
  title: "Evidentra — Evidence-Verified Due Diligence",
  description:
    "Executive AI due diligence dashboard with deterministic financial verification, visual PDF bounding-box proof, and a SHA-256 audit trail.",
};

export const viewport: Viewport = {
  themeColor: "#0B1120",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
