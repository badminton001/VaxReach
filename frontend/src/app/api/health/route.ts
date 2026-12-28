import { forward } from "@/lib/server/proxy";

// The backend's GET /health, which says which features can be used right now
// (`capabilities`). The front end greys out entry points from it.
export async function GET(request: Request) {
  return forward(request, "/health");
}
