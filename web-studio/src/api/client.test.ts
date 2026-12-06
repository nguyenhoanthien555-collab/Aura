import { describe, expect, it, vi, afterEach } from 'vitest';
import { ApiError, buildMindStreamUrl, yunaApi } from './client';

describe('YUNA Web Studio API client', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('builds mind-stream URL with optional encoded token', () => {
    expect(buildMindStreamUrl('')).toBe('/api/brain/mind-stream');
    expect(buildMindStreamUrl('  ')).toBe('/api/brain/mind-stream');
    expect(buildMindStreamUrl('sec ret+1')).toBe('/api/brain/mind-stream?token=sec%20ret%2B1');
  });

  it('sends Bearer token and JSON body on autonomy level update', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ autonomy_level: 'L2', label: 'Co-pilot' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await yunaApi.setAutonomyLevel('L2', 'studio-tok');
    expect(result.autonomy_level).toBe('L2');

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/autonomy/level');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(JSON.stringify({ level: 'L2' }));
    const headers = init.headers as Headers;
    expect(headers.get('Authorization')).toBe('Bearer studio-tok');
  });

  it('throws typed ApiError on SecretSanitizer 422 response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: 'secret_redacted_or_rejected',
          message: 'secret rejected by SecretSanitizer',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const err = await yunaApi
      .updateCoreBlock('core_user_hoan_thien', { append: 'sk-1234567890123' })
      .catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({
      status: 422,
      code: 'secret_redacted_or_rejected',
    });
  });

  it('builds temporal graph query parameters cleanly', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ enabled: true, triples: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await yunaApi.getTemporalGraph({
      entities: 'Yuna,Hoan Thien',
      valid_at: '2026-12-06T00:00:00Z',
      limit: 25,
    });

    const [url] = fetchMock.mock.calls[0] as [string];
    expect(url).toContain('/api/memory/temporal-graph?');
    expect(url).toContain('entities=Yuna%2CHoan+Thien');
    expect(url).toContain('valid_at=2026-12-06T00%3A00%3A00Z');
    expect(url).toContain('limit=25');
  });
});
