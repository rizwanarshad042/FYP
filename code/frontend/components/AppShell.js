"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "./AuthProvider";
import { Loading } from "./ui";
import { api } from "@/lib/api";

const NAV = [
  { section: "Operations" },
  { href: "/dashboard", label: "Dashboard", icon: "◧" },
  { href: "/pos", label: "Point of Sale", icon: "🛒" },
  { href: "/sales", label: "Sales", icon: "🧾" },
  { href: "/inventory", label: "Inventory", icon: "📦" },
  { href: "/transfers", label: "Transfers", icon: "⇄" },
  { section: "Insights", paid: true },
  { href: "/forecasts", label: "Forecasts", icon: "📈", paid: true },
  { href: "/recommendations", label: "Recommendations", icon: "💡", paid: true },
  { section: "Setup" },
  { href: "/products", label: "Products", icon: "👟" },
  { href: "/stores", label: "Stores", icon: "🏬", owner: true },
  { href: "/team", label: "Store managers", icon: "👥", owner: true },
  { href: "/upload", label: "Upload sales", icon: "⬆", owner: true },
  { href: "/subscription", label: "Subscription", icon: "💳", owner: true },
];

export default function AppShell({ children, admin = false }) {
  const { user, ready, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!ready) return;
    if (!user) router.replace("/login");
    else if (admin && user.role !== "admin") router.replace("/dashboard");
    else if (!admin && user.role === "admin") router.replace("/admin");
  }, [ready, user, admin, router]);

  useEffect(() => {
    if (!user || user.role === "admin") return;
    let alive = true;
    const load = () => api("/api/notifications").then((n) => alive && setUnread(n.filter((x) => !x.is_read).length)).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => { alive = false; clearInterval(t); };
  }, [user, pathname]);

  if (!ready || !user || (admin && user.role !== "admin") || (!admin && user.role === "admin")) {
    return <div className="center-screen"><Loading /></div>;
  }
  const isOwner = user.role === "owner";
  const paid = user.plan === "paid";
  const items = admin
    ? [
      { section: "Administration" },
      { href: "/admin", label: "Tenants", icon: "🏢", exact: true },
      { href: "/admin/earnings", label: "Earnings", icon: "💰" },
    ]
    : NAV.filter((n) => !n.owner || isOwner);

  return (
    <div className="shell">
      <aside className="sidebar">
        <Link className="brand" href={admin ? "/admin" : "/dashboard"} aria-label="StockSense dashboard">
          <div className="brand-mark">S</div>
          <div className="brand-name">StockSense</div>
        </Link>
        <nav className="nav">
          {items.map((n, i) =>
            n.section ? (
              <div key={i} className="nav-label">{n.section}</div>
            ) : (
              <Link key={n.href} href={n.href} className={pathname === n.href || (!n.exact && pathname.startsWith(n.href + "/")) ? "active" : ""}>
                <span className="nav-icon">{n.icon}</span>
                {n.label}
                {n.paid && !paid && <span className="lock">PRO</span>}
              </Link>
            )
          )}
        </nav>
        <div className="sidebar-foot">
          <div className="who">{user.name}</div>
          <div style={{ opacity: 0.75 }}>
            {admin ? "System administrator" : user.role === "owner" ? "Business owner" : `Manager · ${user.store_name || "no store"}`}
          </div>
          <button className="btn sm" style={{ marginTop: 10, width: "100%" }} onClick={logout}>Log out</button>
        </div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div style={{ fontWeight: 650 }}>{admin ? "StockSense Admin" : user.business_name}</div>
          <div className="spacer" />
          {!admin && (
            <Link href="/notifications" className="btn ghost" aria-label="Notifications">
              🔔 {unread > 0 && <span className="badge danger">{unread}</span>}
            </Link>
          )}
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}
