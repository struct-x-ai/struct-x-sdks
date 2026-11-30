import { afterEach, describe, expect, it, vi } from 'vitest';
import { RetryPolicy, ServerError, StructX, StructXError, TransportError, WRITE_PATHS } from '../src/index.js';

const PDF = new TextEncoder().encode('%PDF-1.7\n1 0 obj\n<<>>\nendobj\n');
const SCHEMA = { type: 'object', properties: { total: { type: 'number' } } };
const OK = {
  id: 'e1', data: { total: 12.5 }, confidence: 0.97, field_confidences: [],
  confidence_source: 'model', model_used: 'fast', latency_ms: 900,
  tokens: { input: 5600, output: 120 }, credits_used: 4, credits_remaining: 96,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

function client(fetchImpl: typeof fetch) {
  return new StructX({
    apiKey: 'sx_test', baseUrl: 'https://api.test.struct-x.ai', fetch: fetchImpl,
    retry: new RetryPolicy({ maxAttempts: 3, initialBackoff: 0, maxBackoff: 0 }),
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('extractFile', () => {
  it('sends the PDF as base64 with the options and returns the extraction', async () => {
    const f = vi.fn(async () => json(OK));
    const result = await client(f as unknown as typeof fetch).extractFile(PDF, {
      schema: SCHEMA, model: 'balanced', maxCredits: 40, fields: ['total'],
      options: { confidence_threshold: 0.8 },
    });
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('https://api.test.struct-x.ai/v1/extract/document');
    const body = JSON.parse(init.body as string);
    expect(body.document).toEqual({
      type: 'base64', media_type: 'application/pdf', data: Buffer.from(PDF).toString('base64'),
    });
    expect(body).toMatchObject({ schema: SCHEMA, model: 'balanced', max_credits: 40, fields: ['total'] });
    expect(body.template_slug).toBeUndefined();
    expect(result.confidence_source).toBe('model');
    expect(result.credits_used).toBe(4);
  });

  it('accepts an ArrayBuffer and a template slug', async () => {
    const f = vi.fn(async () => json(OK));
    await client(f as unknown as typeof fetch).extractFile(PDF.slice().buffer, { templateSlug: 'finance.invoice' });
    const body = JSON.parse((f.mock.calls[0] as unknown as [string, RequestInit])[1].body as string);
    expect(Buffer.from(body.document.data, 'base64')).toEqual(Buffer.from(PDF));
    expect(body.template_slug).toBe('finance.invoice');
  });

  it('is never retried on 5xx or transport errors', async () => {
    const f5 = vi.fn(async () => json({ error: 'busy', code: 'document_provider_unavailable' }, 503));
    await expect(client(f5 as unknown as typeof fetch).extractFile(PDF, { schema: SCHEMA })).rejects.toBeInstanceOf(ServerError);
    expect(f5).toHaveBeenCalledTimes(1);

    const ft = vi.fn(async () => { throw new TypeError('fetch failed'); });
    await expect(client(ft as unknown as typeof fetch).extractFile(PDF, { schema: SCHEMA })).rejects.toBeInstanceOf(TransportError);
    expect(ft).toHaveBeenCalledTimes(1);
  });

  it('rejects an empty document before sending', async () => {
    const f = vi.fn();
    await expect(client(f as unknown as typeof fetch).extractFile(new Uint8Array(), { schema: SCHEMA })).rejects.toBeInstanceOf(StructXError);
    expect(f).not.toHaveBeenCalled();
  });

  it('is a write path, and text extract keeps its retries', async () => {
    expect(WRITE_PATHS.has('/v1/extract/document')).toBe(true);
    let n = 0;
    const f = vi.fn(async () => { n += 1; if (n === 1) throw new TypeError('reset'); return json({ ...OK, confidence_source: undefined }); });
    await client(f as unknown as typeof fetch).extract('Total: 12.50', { schema: SCHEMA });
    expect(f).toHaveBeenCalledTimes(2);
  });
});

function png(width = 640, height = 480, size = 64): Uint8Array {
  const out = new Uint8Array(Math.max(size, 24));
  out.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0x0d, 0x49, 0x48, 0x44, 0x52]);
  const view = new DataView(out.buffer);
  view.setUint32(16, width);
  view.setUint32(20, height);
  return out;
}

function jpeg(size = 48): Uint8Array {
  const out = new Uint8Array(size);
  out.set([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00]);
  return out;
}

function sentDocument(f: { mock: { calls: unknown[] } }): { media_type: string; data: string } {
  const calls = f.mock.calls as [string, RequestInit][];
  const init = calls[calls.length - 1]![1];
  return JSON.parse(init.body as string).document;
}

describe('extractFile with images', () => {
  it.each([
    ['a PDF', PDF, 'application/pdf'],
    ['a PNG', png(), 'image/png'],
    ['a JPEG', jpeg(), 'image/jpeg'],
    ['an unknown signature (sent as before; the API decides)', new TextEncoder().encode('hello'), 'application/pdf'],
    ['a PDF with junk before the header', new TextEncoder().encode('  %PDF-1.7'), 'application/pdf'],
  ])('reads the media type of %s from its bytes', async (_label, bytes, expected) => {
    const f = vi.fn(async () => json(OK));
    await client(f as unknown as typeof fetch).extractFile(bytes as Uint8Array, { schema: SCHEMA });
    const doc = sentDocument(f);
    expect(doc.media_type).toBe(expected);
    expect(Buffer.from(doc.data, 'base64')).toEqual(Buffer.from(bytes as Uint8Array));
  });

  it('sends a PDF body exactly as before', async () => {
    const f = vi.fn(async () => json(OK));
    await client(f as unknown as typeof fetch).extractFile(PDF, { templateSlug: 'finance.invoice' });
    const init = (f.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.body).toBe(JSON.stringify({
      document: { type: 'base64', media_type: 'application/pdf', data: Buffer.from(PDF).toString('base64') },
      template_slug: 'finance.invoice',
    }));
  });

  it('detects images in a Buffer, an ArrayBuffer and a subarray', async () => {
    const f = vi.fn(async () => json(OK));
    const c = client(f as unknown as typeof fetch);
    await c.extractFile(Buffer.from(jpeg()), { schema: SCHEMA });
    expect(sentDocument(f).media_type).toBe('image/jpeg');
    await c.extractFile(png().slice().buffer, { schema: SCHEMA });
    expect(sentDocument(f).media_type).toBe('image/png');
    const padded = new Uint8Array(100);
    padded.set(png(9000, 10), 10);
    await expect(c.extractFile(padded.subarray(10, 74), { schema: SCHEMA })).rejects.toThrow(/9000 x 10 px/);
  });

  it('sends an explicit mediaType as given', async () => {
    const f = vi.fn(async () => json(OK));
    const c = client(f as unknown as typeof fetch);
    await c.extractFile(png(), { schema: SCHEMA, mediaType: 'application/pdf' });
    expect(sentDocument(f).media_type).toBe('application/pdf');
    await c.extractFile(jpeg(), { schema: SCHEMA, mediaType: 'image/jpeg' });
    expect(sentDocument(f).media_type).toBe('image/jpeg');
  });

  it('refuses images over 7 MB before uploading', async () => {
    const f = vi.fn(async () => json(OK));
    const c = client(f as unknown as typeof fetch);
    await expect(c.extractFile(png(10, 10, 7 * 1024 * 1024 + 1), { schema: SCHEMA })).rejects.toThrow(/larger than 7 MB/);
    await expect(c.extractFile(jpeg(7 * 1024 * 1024 + 1), { schema: SCHEMA })).rejects.toBeInstanceOf(StructXError);
    // An explicit image type gets the image limit too (the API applies it by the declared type).
    await expect(
      c.extractFile(new Uint8Array(7 * 1024 * 1024 + 1), { schema: SCHEMA, mediaType: ' Image/PNG ' }),
    ).rejects.toThrow(/larger than 7 MB/);
    expect(f).not.toHaveBeenCalled();
  });

  it('sends a 7 MB image and a larger PDF', async () => {
    const f = vi.fn(async () => json(OK));
    const c = client(f as unknown as typeof fetch);
    await c.extractFile(png(10, 10, 7 * 1024 * 1024), { schema: SCHEMA });
    expect(sentDocument(f).media_type).toBe('image/png');
    const bigPdf = new Uint8Array(8 * 1024 * 1024);
    bigPdf.set(PDF);
    await c.extractFile(bigPdf, { schema: SCHEMA });
    expect(sentDocument(f).media_type).toBe('application/pdf');
    expect(f).toHaveBeenCalledTimes(2);
  });

  it('refuses a PNG over 8000 px per side, and leaves 8000 px and JPEG sizes to the API', async () => {
    const f = vi.fn(async () => json(OK));
    const c = client(f as unknown as typeof fetch);
    await expect(c.extractFile(png(8001, 600), { schema: SCHEMA })).rejects.toThrow(/8001 x 600 px.*8000 px per side/);
    await expect(c.extractFile(png(600, 9000), { schema: SCHEMA })).rejects.toThrow(/8000 px per side/);
    expect(f).not.toHaveBeenCalled();
    await c.extractFile(png(8000, 8000), { schema: SCHEMA });
    const noIhdr = png(9000, 9000);
    noIhdr.set([0x58, 0x58, 0x58, 0x58], 12);
    await c.extractFile(noIhdr, { schema: SCHEMA });
    await c.extractFile(jpeg(), { schema: SCHEMA });
    expect(f).toHaveBeenCalledTimes(3);
  });
});
