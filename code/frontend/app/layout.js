import "./globals.css";
import { AuthProvider } from "@/components/AuthProvider";
import { ToastProvider } from "@/components/ui";

export const metadata = {
  title: "StockSense - Inventory intelligence for multi-branch retailers",
  description: "POS, inventory, demand forecasting and stock recommendations for small retail chains.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <AuthProvider>
          <ToastProvider>{children}</ToastProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
