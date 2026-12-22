/**
 * The business routes (src/psa/api/business.py) as one typed table, so live, mock and lazy
 * clients each need a single `call` method instead of one per route.
 */
import { z } from "zod";
import * as b from "./business-schemas";

type Path = string | ((id: string) => string);
interface Route {
  method: "GET" | "POST";
  path: Path;
  schema: z.ZodType;
}

const at = (before: string, after = "") => (id: string) => `${before}/${encodeURIComponent(id)}${after}`;

export const ROUTES = {
  me: { method: "GET", path: "/auth/me", schema: b.MeSchema },
  overview: { method: "GET", path: "/overview", schema: b.OverviewSchema },
  objectiveOptions: { method: "GET", path: "/objective-options", schema: b.ObjectiveOptionsSchema },
  objectives: { method: "GET", path: "/objectives", schema: z.array(b.ObjectiveSchema) },
  objective: { method: "GET", path: at("/objectives"), schema: b.ObjectiveDetailSchema },
  createObjective: { method: "POST", path: "/objectives", schema: b.ObjectiveSchema },
  setObjectiveStatus: { method: "POST", path: at("/objectives", "/status"), schema: b.ObjectiveSchema },
  startRun: { method: "POST", path: at("/objectives", "/runs"), schema: b.RunSchema },
  stopRun: { method: "POST", path: at("/business-runs", "/stop"), schema: b.RunSchema },
  controls: { method: "GET", path: "/controls", schema: b.ControlsSchema },
  saveControls: { method: "POST", path: "/controls", schema: b.ControlsSchema },
  stopAutonomy: { method: "POST", path: "/controls/stop", schema: b.ControlsSchema },
  connections: { method: "GET", path: "/connections", schema: z.array(b.ConnectionSchema) },
  addConnection: { method: "POST", path: "/connections", schema: b.ConnectionSchema },
  setConnectionMode: { method: "POST", path: at("/connections", "/mode"), schema: b.ConnectionSchema },
  operators: { method: "GET", path: "/operators", schema: z.array(b.OperatorSchema) },
  addOperator: { method: "POST", path: "/operators", schema: b.OperatorSchema },
  changeOperator: { method: "POST", path: at("/operators"), schema: b.OperatorSchema },
  accessLog: { method: "GET", path: "/access-log", schema: z.array(b.AccessItemSchema) },
  optOut: { method: "POST", path: at("/customers", "/opt-out"), schema: b.OptOutSchema },
  eraseCustomer: { method: "POST", path: at("/customers", "/erase"), schema: b.ErasureSchema },
} satisfies Record<string, Route>;

export type RouteName = keyof typeof ROUTES;
export type RouteResult<N extends RouteName> = z.infer<(typeof ROUTES)[N]["schema"]>;
export interface CallOptions {
  id?: string;
  body?: unknown;
}

export function routePath(name: RouteName, id?: string): string {
  const path: Path = ROUTES[name].path;
  if (typeof path === "string") return path;
  if (!id) throw new Error(`${name} needs an id`);
  return path(id);
}
