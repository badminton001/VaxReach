import { forward } from "@/lib/server/proxy";

// Every /api/v1/... request of the browser is forwarded to the same path on the
// backend (see src/lib/server/proxy.ts).

async function handle(request: Request, ctx: RouteContext<"/api/v1/[...path]">) {
  const { path } = await ctx.params;
  return forward(request, `/api/v1/${path.map(encodeURIComponent).join("/")}`);
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
