import test from "node:test";
import assert from "node:assert/strict";
import { handleRequest } from "../src/index.ts";

const mockEnv = {
  APP_BEARER_TOKEN: "test-secret-bearer-12345",
  GEMINI_API_KEY: "google-secret-api-key-99999",
  DEFAULT_MODEL: "gemini-4-hydrogen",
  UPSTREAM_BASE_URL: "https://mock-upstream.test/v1",
  ENVIRONMENT: "staging",
};

test("GET /healthz returns 200 and minimal health metadata without auth", async () => {
  const req = new Request("https://gateway.test/healthz", { method: "GET" });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 200);
  const data = await res.json();
  assert.equal(data.status, "healthy");
  assert.equal(data.service, "yuna-hydrogen-gateway");
  assert.equal(data.model, "gemini-4-hydrogen");
  assert.equal(data.environment, "staging");
});

test("GET /v1/models without auth returns 401 unauthorized", async () => {
  const req = new Request("https://gateway.test/v1/models", { method: "GET" });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 401);
  const data = await res.json();
  assert.equal(data.error.code, "unauthorized");
});

test("GET /v1/models with valid Bearer token returns only gemini-4-hydrogen", async () => {
  const req = new Request("https://gateway.test/v1/models", {
    method: "GET",
    headers: { Authorization: "Bearer test-secret-bearer-12345" },
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 200);
  const data = await res.json();
  assert.equal(data.object, "list");
  assert.equal(data.data.length, 1);
  assert.equal(data.data[0].id, "gemini-4-hydrogen");
});

test("GET /openai/v1/models alias functions identically", async () => {
  const req = new Request("https://gateway.test/openai/v1/models", {
    method: "GET",
    headers: { Authorization: "Bearer test-secret-bearer-12345" },
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 200);
  const data = await res.json();
  assert.equal(data.data[0].id, "gemini-4-hydrogen");
});

test("POST /v1/chat/completions with unsupported model returns 400", async () => {
  const req = new Request("https://gateway.test/v1/chat/completions", {
    method: "POST",
    headers: {
      Authorization: "Bearer test-secret-bearer-12345",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model: "gpt-4-turbo",
      messages: [{ role: "user", content: "Hello" }],
    }),
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 400);
  const data = await res.json();
  assert.equal(data.error.code, "model_not_supported");
  assert.ok(data.error.message.includes("gemini-4-hydrogen"));
});

test("POST /v1/chat/completions with empty messages returns 400", async () => {
  const req = new Request("https://gateway.test/v1/chat/completions", {
    method: "POST",
    headers: {
      Authorization: "Bearer test-secret-bearer-12345",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model: "gemini-4-hydrogen",
      messages: [],
    }),
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 400);
  const data = await res.json();
  assert.equal(data.error.code, "invalid_messages");
});

test("POST /v1/chat/completions non-streaming forward and response", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, "https://mock-upstream.test/v1/chat/completions");
    assert.equal(options.headers.Authorization, "Bearer google-secret-api-key-99999");
    const reqBody = JSON.parse(options.body);
    assert.equal(reqBody.model, "gemini-4-hydrogen");
    assert.equal(reqBody.messages[0].content, "Chào Yuna");

    return new Response(
      JSON.stringify({
        id: "chatcmpl-mock-123",
        object: "chat.completion",
        created: 1732233600,
        model: "gemini-4-hydrogen",
        choices: [
          {
            index: 0,
            message: { role: "assistant", content: "Chào cậu! Hôm nay tớ giúp gì nào?" },
            finish_reason: "stop",
          },
        ],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  try {
    const req = new Request("https://gateway.test/v1/chat/completions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        messages: [{ role: "user", content: "Chào Yuna" }],
      }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 200);
    const data = await res.json();
    assert.equal(data.id, "chatcmpl-mock-123");
    assert.equal(data.choices[0].message.content, "Chào cậu! Hôm nay tớ giúp gì nào?");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("POST /v1/chat/completions upstream 429 quota handling", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    return new Response(
      JSON.stringify({ error: { message: "Resource has been exhausted (quota)." } }),
      { status: 429, headers: { "Retry-After": "30" } }
    );
  };

  try {
    const req = new Request("https://gateway.test/v1/chat/completions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        messages: [{ role: "user", content: "Hello" }],
      }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 429);
    assert.equal(res.headers.get("Retry-After"), "30");
    const data = await res.json();
    assert.equal(data.error.code, "rate_limit_exceeded");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("POST /v1/chat/completions streaming SSE returns text/event-stream", async () => {
  const originalFetch = globalThis.fetch;
  const sseData =
    'data: {"id":"chatcmpl-stream","choices":[{"delta":{"content":"Chào "}}]}\n\n' +
    'data: {"id":"chatcmpl-stream","choices":[{"delta":{"content":"cậu!"}}]}\n\n' +
    "data: [DONE]\n\n";

  globalThis.fetch = async () => {
    return new Response(sseData, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    });
  };

  try {
    const req = new Request("https://gateway.test/v1/chat/completions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        stream: true,
        messages: [{ role: "user", content: "Hello stream" }],
      }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get("Content-Type"), "text/event-stream; charset=utf-8");
    const text = await res.text();
    assert.ok(text.includes("[DONE]"));
    assert.ok(text.includes("Chào "));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Error responses never leak secrets", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("Connection failed to upstream https://secret-url?key=google-secret-api-key-99999");
  };

  try {
    const req = new Request("https://gateway.test/v1/chat/completions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        messages: [{ role: "user", content: "Fail test" }],
      }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 502);
    const bodyText = await res.text();
    assert.ok(!bodyText.includes("google-secret-api-key-99999"));
    assert.ok(!bodyText.includes("test-secret-bearer-12345"));
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("POST /v1/yuna/agent/interactions requires auth", async () => {
  const req = new Request("https://gateway.test/v1/yuna/agent/interactions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt: "Hello agent" }),
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 401);
});

test("POST /v1/yuna/agent/interactions returns BLOCKED when upstream interactions preview is not rolled out", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => {
    return new Response(JSON.stringify({ error: { code: 404, message: "Method not found" } }), {
      status: 404,
    });
  };

  try {
    const req = new Request("https://gateway.test/v1/yuna/agent/interactions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ prompt: "Hello AGY Managed Agent" }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 503);
    const data = await res.json();
    assert.equal(data.status, "BLOCKED");
    assert.equal(data.reason, "MANAGED_INTERACTIONS_PREVIEW_ACCESS_PENDING");
    assert.equal(data.provider_id, "agy_managed_cloud");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("POST /v1/yuna/agent/interactions completes successfully when upstream responds", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.ok(url.includes("/interactions"));
    const body = JSON.parse(options.body);
    assert.equal(body.agent, "antigravity-preview-09-2026");
    assert.equal(body.environment, "remote");
    return new Response(
      JSON.stringify({
        id: "inter_remote_123",
        status: "COMPLETED",
        output: "Yuna managed agent trả lời từ cloud!",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  try {
    const req = new Request("https://gateway.test/v1/yuna/agent/interactions", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ prompt: "Hello AGY Managed Agent" }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 200);
    const data = await res.json();
    assert.equal(data.status, "COMPLETED");
    assert.equal(data.provider_id, "agy_managed_cloud");
    assert.equal(data.source_verified, true);
    assert.equal(data.output, "Yuna managed agent trả lời từ cloud!");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("POST /v1/yuna/agent/interactions/:id/continue multi-turn interaction", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.ok(url.includes("/interactions/inter_123/continue"));
    assert.equal(options.headers["x-goog-api-key"], "google-secret-api-key-99999");
    const body = JSON.parse(options.body);
    assert.equal(body.input.text, "Tiếp tục nhé cậu");
    return new Response(
      JSON.stringify({
        id: "inter_123",
        status: "COMPLETED",
        output: "Tớ đây, câu chuyện tiếp tục nhé!",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  try {
    const req = new Request("https://gateway.test/v1/yuna/agent/interactions/inter_123/continue", {
      method: "POST",
      headers: {
        Authorization: "Bearer test-secret-bearer-12345",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ prompt: "Tiếp tục nhé cậu" }),
    });
    const res = await handleRequest(req, mockEnv);
    assert.equal(res.status, 200);
    const data = await res.json();
    assert.equal(data.status, "COMPLETED");
    assert.equal(data.interaction_id, "inter_123");
    assert.equal(data.provider_id, "agy_managed_cloud");
    assert.equal(data.output, "Tớ đây, câu chuyện tiếp tục nhé!");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("GET /v1/yuna/agent/interactions/:id returns interaction status", async () => {
  // Unauthorized check
  const unauthReq = new Request("https://gateway.test/v1/yuna/agent/interactions/inter_status_456", {
    method: "GET",
  });
  const unauthRes = await handleRequest(unauthReq, mockEnv);
  assert.equal(unauthRes.status, 401);

  // Authorized check
  const req = new Request("https://gateway.test/v1/yuna/agent/interactions/inter_status_456", {
    method: "GET",
    headers: { Authorization: "Bearer test-secret-bearer-12345" },
  });
  const res = await handleRequest(req, mockEnv);
  assert.equal(res.status, 200);
  const data = await res.json();
  assert.equal(data.status, "COMPLETED");
  assert.equal(data.interaction_id, "inter_status_456");
  assert.equal(data.provider_id, "agy_managed_cloud");
  assert.equal(data.source_verified, true);
});
