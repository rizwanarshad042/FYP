"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { Loading } from "@/components/ui";

const DEMO_OWNER = {
  email: "owner@demo.pk",
  password: "Demo@1234",
};

const FEATURES = [
  {
    number: "01",
    title: "Point of sale",
    description: "Record sales and keep stock up to date across your branches.",
  },
  {
    number: "02",
    title: "Sales analysis",
    description: "Import CSV or Excel reports from the POS you already use.",
  },
  {
    number: "03",
    title: "Demand forecasts",
    description: "See what each branch may need, by product and size.",
  },
  {
    number: "04",
    title: "Stock recommendations",
    description: "Get transfer, reorder and markdown suggestions with their impact.",
  },
];

export default function Home() {
  const { user, ready, login } = useAuth();
  const router = useRouter();
  const demoLoginStarted = useRef(false);
  const [demoError, setDemoError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!ready || !user || demoLoginStarted.current) return;
    router.replace(user.role === "admin" ? "/admin" : "/dashboard");
  }, [ready, user, router]);

  async function accessDemo() {
    setBusy(true);
    setDemoError("");
    demoLoginStarted.current = true;
    try {
      await login(DEMO_OWNER.email, DEMO_OWNER.password);
      router.replace("/pos");
    } catch (error) {
      demoLoginStarted.current = false;
      setDemoError(error.message);
    } finally {
      setBusy(false);
    }
  }

  if (!ready || user) {
    return <div className="center-screen"><Loading /></div>;
  }

  return (
    <main className="landing">
      <header className="landing-nav">
        <Link className="brand landing-brand" href="/" aria-label="StockSense home">
          <span className="brand-mark">S</span>
          <span className="brand-name">StockSense</span>
        </Link>
        <nav className="landing-nav-links" aria-label="Main navigation">
          <Link href="/login">Log in</Link>
          <Link className="btn primary" href="/signup">Create business account</Link>
        </nav>
      </header>

      <section className="landing-hero">
        <div className="landing-hero-content">
          <span className="landing-eyebrow">Point of sale · Inventory · Forecasting</span>
          <h1>Make every branch a smarter business.</h1>
          <p>
            Run your point of sale, understand your sales, and make better stock decisions
            with StockSense.
          </p>
        </div>
        <div className="landing-hero-mark" aria-hidden="true">S</div>
      </section>

      <section className="landing-paths" aria-label="Choose how to get started">
        <article className="card landing-path">
          <div className="landing-path-kicker">NEW TO POINT OF SALE?</div>
          <h2>Try the StockSense demo</h2>
          <p>Explore a sample retail business with products, stock and sales already set up.</p>
          <div className="landing-path-footer landing-path-demo-footer">
            <button className="btn primary lg" type="button" onClick={accessDemo} disabled={busy}>
              {busy ? "Opening demo..." : "Access the demo POS"}
            </button>
          </div>
        </article>
        <article className="card landing-path landing-path-secondary">
          <div className="landing-path-kicker">RUN YOUR OWN BUSINESS?</div>
          <h2>Manage it with StockSense</h2>
          <p>Create an account to manage your stores, products, inventory and sales in one place.</p>
          <div className="landing-path-footer">
            <span className="small muted">Start with a free account</span>
            <Link className="btn lg" href="/signup">Create business account</Link>
          </div>
        </article>
      </section>

      {demoError && <div className="alert danger landing-error" role="alert">{demoError}</div>}

      <section className="landing-features">
        <div className="landing-section-heading">
          <span className="landing-path-kicker">WHAT STOCKSENSE CAN DO</span>
          <h2>Everything you need to make stock decisions</h2>
        </div>
        <div className="landing-feature-grid">
          {FEATURES.map((feature) => (
            <article className="card landing-feature" key={feature.number}>
              <span className="landing-feature-number">{feature.number}</span>
              <h3>{feature.title}</h3>
              <p>{feature.description}</p>
            </article>
          ))}
        </div>
      </section>

      <footer className="landing-footer">StockSense</footer>
    </main>
  );
}
