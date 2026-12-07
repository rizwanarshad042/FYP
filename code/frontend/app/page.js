"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { Loading } from "@/components/ui";

export default function Home() {
  const { user, ready } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!ready) return;
    if (!user) router.replace("/login");
    else router.replace(user.role === "admin" ? "/admin" : user.role === "manager" ? "/pos" : "/dashboard");
  }, [ready, user, router]);
  return <div className="center-screen"><Loading /></div>;
}
