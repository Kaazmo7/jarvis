import type { Metadata, Viewport } from "next";
import { Inter, Orbitron, Share_Tech_Mono } from "next/font/google";
import "./globals.css";
import SwRegister from "./sw-register";
import { ToastProvider } from "./components/ToastProvider";

const orbitron = Orbitron({
  subsets: ["latin"],
  weight: ["500", "700"],
  variable: "--font-display",
});

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
});

const shareTechMono = Share_Tech_Mono({
  subsets: ["latin"],
  weight: "400",
  variable: "--font-hud-mono",
});

export const metadata: Metadata = {
  title: "Jarvis",
  description: "Personal AI assistant",
  manifest: "/manifest.json",
  icons: { apple: "/icons/apple-touch-icon.png" },
  appleWebApp: { capable: true, title: "Jarvis", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  themeColor: "#09090b",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`h-full ${inter.variable} ${orbitron.variable} ${shareTechMono.variable}`}>
      <body className="h-full">
        <SwRegister />
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}
