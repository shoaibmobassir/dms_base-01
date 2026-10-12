import type { ReactNode } from "react";
import { useSurface, type Feature } from "@/api/surface";

/** Render children only when the deployment serves ``feature`` (plan 21 surface switches). */
export function IfFeature({ feature, children, fallback = null }: { feature: Feature; children: ReactNode; fallback?: ReactNode }) {
  return <>{useSurface()[feature] ? children : fallback}</>;
}
