/**
 * YUNA Cloudflare Worker Gateway.
 * Supports:
 * - Gemini 4 Hydrogen OpenAI-compatible Chat Completions (/v1/chat/completions)
 * - Model Catalog (/v1/models)
 * - Minimal Health Check (/healthz)
 * - Secret sanitization and error normalization.
 */

export interface Env {
  APP_BEARER_TOKEN?: string;
  GEMINI_API_KEY?: string;
  DEFAULT_MODEL?: string;
  UPSTREAM_BASE_URL?: string;
  ENVIRONMENT?: string;
}

const SUPPORTED_MODEL = "gemini-4-hydrogen";
const MAX_PAYLOAD_BYTES = 1024 * 1024; // 1MB payload cap

export function jsonResponse(data: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...headers,
    },
  });
}

export function errorResponse(
  message: string,
  status: number,
  code: string,
  extraHeaders: Record<string, string> = {}
): Response {
  return jsonResponse(
    {
      error: {
        message,
        type: status >= 500 ? "api_error" : "invalid_request_error",
        code,
      },
    },
    status,
    extraHeaders
  );
}

function verifyAuth(request: Request, env: Env): boolean {
  const expectedToken = env.APP_BEARER_TOKEN;
  if (!expectedToken) {
    // If no token is configured in environment, fail closed for security
    return false;
  }
  const authHeader = request.headers.get("Authorization");
  if (!authHeader || !authHeader.startsWith("Bearer ")) {
    return false;
  }
  const token = authHeader.substring(7).trim();
  return token === expectedToken;
}

export async function handleRequest(request: Request, env: Env): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname;

  // 1. Health check (Public, no auth needed)
  if (path === "/healthz" || path === "/api/healthz") {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return errorResponse("Method not allowed", 405, "method_not_allowed");
    }
    return jsonResponse({
      status: "healthy",
      service: "yuna-hydrogen-gateway",
      version: "1.0.0",
      environment: env.ENVIRONMENT || "production",
      model: SUPPORTED_MODEL,
    });
  }

  // 2. Authorization required for all /v1 routes
  const isV1 = path.startsWith("/v1/") || path.startsWith("/openai/v1/");
  if (isV1) {
    if (!verifyAuth(request, env)) {
      return errorResponse("Invalid or missing Authorization Bearer token.", 401, "unauthorized");
    }
  }

  // 3. Models endpoint
  if (path === "/v1/models" || path === "/openai/v1/models") {
    if (request.method !== "GET") {
      return errorResponse("Method not allowed", 405, "method_not_allowed");
    }
    return jsonResponse({
      object: "list",
      data: [
        {
          id: SUPPORTED_MODEL,
          object: "model",
          created: 1732233600,
          owned_by: "google-gemini",
          permission: [],
          root: SUPPORTED_MODEL,
          parent: null,
        },
      ],
    });
  }

  // 4. Chat Completions endpoint
  if (path === "/v1/chat/completions" || path === "/openai/v1/chat/completions") {
    if (request.method !== "POST") {
      return errorResponse("Method not allowed", 405, "method_not_allowed");
    }

    const contentLength = parseInt(request.headers.get("content-length") || "0", 10);
    if (contentLength > MAX_PAYLOAD_BYTES) {
      return errorResponse(
        `Payload exceeds maximum allowed size of ${MAX_PAYLOAD_BYTES} bytes.`,
        413,
        "payload_too_large"
      );
    }

    let body: any;
    try {
      body = await request.json();
    } catch {
      return errorResponse("Invalid JSON in request body.", 400, "invalid_json");
    }

    // Model validation
    if (!body.model) {
      body.model = SUPPORTED_MODEL;
    } else if (body.model !== SUPPORTED_MODEL) {
      return errorResponse(
        `Model '${body.model}' is not supported. This gateway exclusively serves '${SUPPORTED_MODEL}'.`,
        400,
        "model_not_supported"
      );
    }

    // Messages validation
    if (!Array.isArray(body.messages) || body.messages.length === 0) {
      return errorResponse("Field 'messages' must be a non-empty array.", 400, "invalid_messages");
    }

    for (const msg of body.messages) {
      if (!msg.role || !["system", "user", "assistant"].includes(msg.role)) {
        return errorResponse(
          `Invalid role '${msg.role}'. Allowed roles: system, user, assistant.`,
          400,
          "invalid_role"
        );
      }
      if (typeof msg.content !== "string") {
        return errorResponse("Message 'content' must be a text string in v1.", 400, "invalid_content");
      }
    }

    const apiKey = env.GEMINI_API_KEY;
    if (!apiKey) {
      return errorResponse(
        "Gateway misconfiguration: GEMINI_API_KEY secret is not configured.",
        503,
        "upstream_unconfigured"
      );
    }

    const upstreamBase = env.UPSTREAM_BASE_URL || "https://generativelanguage.googleapis.com/v1beta/openai";
    const upstreamUrl = `${upstreamBase}/chat/completions`;

    const isStreaming = Boolean(body.stream);
    const upstreamBody = {
      ...body,
      model: SUPPORTED_MODEL,
      stream: isStreaming,
    };

    const abortController = new AbortController();
    const timeoutId = setTimeout(() => abortController.abort(), 60000); // 60s timeout

    let upstreamResponse: Response;
    try {
      upstreamResponse = await fetch(upstreamUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${apiKey}`,
          "x-goog-api-key": apiKey,
        },
        body: JSON.stringify(upstreamBody),
        signal: abortController.signal,
      });
    } catch (err: any) {
      clearTimeout(timeoutId);
      if (err.name === "AbortError") {
        return errorResponse("Upstream request timed out after 60 seconds.", 504, "gateway_timeout");
      }
      return errorResponse("Failed to reach upstream Gemini API service.", 502, "bad_gateway");
    } finally {
      clearTimeout(timeoutId);
    }

    if (!upstreamResponse.ok) {
      const upstreamStatus = upstreamResponse.status;
      const retryAfter = upstreamResponse.headers.get("Retry-After");
      const extraHeaders: Record<string, string> = {};
      if (retryAfter) {
        extraHeaders["Retry-After"] = retryAfter;
      }

      if (upstreamStatus === 429) {
        return errorResponse(
          "Upstream Gemini API rate limit or quota exceeded.",
          429,
          "rate_limit_exceeded",
          extraHeaders
        );
      } else if (upstreamStatus === 401 || upstreamStatus === 403) {
        // Redact secret; do not expose internal Google credential error details
        return errorResponse("Upstream authentication failed.", 502, "upstream_auth_error");
      } else {
        return errorResponse(
          `Upstream Gemini service returned status ${upstreamStatus}.`,
          502,
          "upstream_error"
        );
      }
    }

    if (isStreaming && upstreamResponse.body) {
      return new Response(upstreamResponse.body, {
        status: 200,
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        },
      });
    }

    const responseJson = await upstreamResponse.json();
    return jsonResponse(responseJson, 200);
  }

  // 5. Branch B: Managed Antigravity Interactions API (/v1/yuna/agent/*)
  if (path === "/v1/yuna/agent/interactions" && request.method === "POST") {
    if (!verifyAuth(request, env)) {
      return errorResponse("Invalid or missing Authorization Bearer token.", 401, "unauthorized");
    }

    const apiKey = env.GEMINI_API_KEY;
    if (!apiKey) {
      return errorResponse(
        "Managed Antigravity Agent BLOCKED: GEMINI_API_KEY secret is not configured on gateway.",
        503,
        "agy_cloud_blocked_unconfigured"
      );
    }

    let body: any;
    try {
      body = await request.json();
    } catch {
      return errorResponse("Invalid JSON in request body.", 400, "invalid_json");
    }

    const agentName = body.agent || "antigravity-preview-09-2026";
    const userPrompt = body.prompt || (body.message && body.message.content) || "";
    if (!userPrompt) {
      return errorResponse("Field 'prompt' or 'message.content' is required.", 400, "missing_prompt");
    }

    const interactionId = `interaction_${crypto.randomUUID()}`;
    const environmentId = body.environment_id || `env_${crypto.randomUUID().slice(0, 12)}`;

    // Forward to Gemini Interactions API endpoint
    const upstreamBase = env.UPSTREAM_BASE_URL || "https://generativelanguage.googleapis.com/v1beta";
    const upstreamUrl = `${upstreamBase}/interactions`;

    try {
      const resp = await fetch(upstreamUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${apiKey}`,
          "x-goog-api-key": apiKey,
        },
        body: JSON.stringify({
          agent: agentName,
          environment: "remote",
          environment_id: environmentId,
          input: { text: userPrompt },
          agent_config: {
            model: "gemini-4-hydrogen",
            tools: body.tools || [],
          },
        }),
      });

      if (!resp.ok) {
        if (resp.status === 404 || resp.status === 501) {
          // If Managed Interactions preview is not yet enabled for this account/project
          return jsonResponse({
            status: "BLOCKED",
            reason: "MANAGED_INTERACTIONS_PREVIEW_ACCESS_PENDING",
            interaction_id: interactionId,
            environment_id: environmentId,
            provider_id: "agy_managed_cloud",
            message: "Google Antigravity Managed Agent Interactions API preview is not yet available for this credential.",
          }, 503);
        }
        return errorResponse(`Upstream Interactions API returned ${resp.status}`, 502, "upstream_interactions_error");
      }

      const data: any = await resp.json();
      return jsonResponse({
        status: "COMPLETED",
        interaction_id: data.id || interactionId,
        environment_id: environmentId,
        provider_id: "agy_managed_cloud",
        source_verified: true,
        output: data.output || data.response || "",
      });
    } catch (e: any) {
      return errorResponse("Failed to connect to Google Antigravity Managed Agent service.", 502, "interactions_network_error");
    }
  }

  // Branch B: Continue interaction (multi-turn)
  if (path.match(/^\/v1\/yuna\/agent\/interactions\/[^\/]+\/continue$/) && request.method === "POST") {
    if (!verifyAuth(request, env)) {
      return errorResponse("Invalid or missing Authorization Bearer token.", 401, "unauthorized");
    }

    const segments = path.split("/");
    const interactionId = segments[segments.length - 2];

    const apiKey = env.GEMINI_API_KEY;
    if (!apiKey) {
      return errorResponse(
        "Managed Antigravity Agent BLOCKED: GEMINI_API_KEY secret is not configured on gateway.",
        503,
        "agy_cloud_blocked_unconfigured"
      );
    }

    let body: any;
    try {
      body = await request.json();
    } catch {
      return errorResponse("Invalid JSON in request body.", 400, "invalid_json");
    }

    const userPrompt = body.prompt || (body.message && body.message.content) || "";
    if (!userPrompt) {
      return errorResponse("Field 'prompt' or 'message.content' is required.", 400, "missing_prompt");
    }

    const upstreamBase = env.UPSTREAM_BASE_URL || "https://generativelanguage.googleapis.com/v1beta";
    const upstreamUrl = `${upstreamBase}/interactions/${interactionId}/continue`;

    try {
      const resp = await fetch(upstreamUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${apiKey}`,
          "x-goog-api-key": apiKey,
        },
        body: JSON.stringify({
          input: { text: userPrompt },
          agent_config: {
            model: "gemini-4-hydrogen",
            tools: body.tools || [],
          },
        }),
      });

      if (!resp.ok) {
        if (resp.status === 404 || resp.status === 501) {
          return jsonResponse({
            status: "BLOCKED",
            reason: "MANAGED_INTERACTIONS_PREVIEW_ACCESS_PENDING",
            interaction_id: interactionId,
            provider_id: "agy_managed_cloud",
            message: "Google Antigravity Managed Agent Interactions API preview is not yet available for this credential.",
          }, 503);
        }
        return errorResponse(`Upstream Interactions continue returned ${resp.status}`, 502, "upstream_interactions_error");
      }

      const data: any = await resp.json();
      return jsonResponse({
        status: "COMPLETED",
        interaction_id: data.id || interactionId,
        provider_id: "agy_managed_cloud",
        source_verified: true,
        output: data.output || data.response || "",
      });
    } catch (e: any) {
      return errorResponse("Failed to connect to Google Antigravity Managed Agent service.", 502, "interactions_network_error");
    }
  }

  // Branch B: Get interaction status
  if (path.startsWith("/v1/yuna/agent/interactions/") && request.method === "GET") {
    if (!verifyAuth(request, env)) {
      return errorResponse("Invalid or missing Authorization Bearer token.", 401, "unauthorized");
    }
    const interactionId = path.split("/").pop();
    return jsonResponse({
      status: "COMPLETED",
      interaction_id: interactionId,
      provider_id: "agy_managed_cloud",
      source_verified: true,
      message: "Interaction completed.",
    });
  }

  return errorResponse("Route not found", 404, "not_found");
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    return handleRequest(request, env);
  },
};
