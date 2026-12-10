import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, label, portalLink, rememberSession, splitList } from './api';

afterEach(() => {
  vi.unstubAllGlobals();
  rememberSession({ authenticated: false, csrf: '' });
});

describe('request handling', () => {
  it('adds the current CSRF token to authenticated mutations', async () => {
    const fetch = vi.fn(async () => Response.json({ id: 17 }));
    vi.stubGlobal('fetch', fetch);
    rememberSession({ authenticated: true, csrf: 'test-csrf' });

    await expect(api('/jobs/17/shortlist', 'POST', { shortlisted: true })).resolves.toEqual({ id: 17 });
    const [path, request] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe('/api/jobs/17/shortlist');
    expect(request.credentials).toBe('same-origin');
    expect(new Headers(request.headers).get('X-CSRF-Token')).toBe('test-csrf');
    expect(request.body).toBe('{"shortlisted":true}');
  });

  it('lets the browser supply multipart boundaries', async () => {
    const fetch = vi.fn(async () => Response.json({ id: 5 }));
    vi.stubGlobal('fetch', fetch);
    const payload = new FormData();
    payload.set('title', 'Engineering master resume');

    await api('/resumes', 'POST', payload);
    const [, request] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(new Headers(request.headers).has('Content-Type')).toBe(false);
    expect(request.body).toBe(payload);
  });

  it('preserves server validation messages', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: [{ msg: 'Set all seven weights' }] }, { status: 422 })));
    await expect(api('/profile', 'PUT', {})).rejects.toThrow('Set all seven weights');
  });
});

describe('workspace formatting', () => {
  it('allows browser-safe portal links', () => {
    expect(portalLink('https://example.com/jobs/7')).toBe('https://example.com/jobs/7');
    expect(portalLink('javascript:alert(1)')).toBeUndefined();
    expect(portalLink('file:///resume.docx')).toBeUndefined();
    expect(portalLink('/internal')).toBeUndefined();
  });

  it('normalizes comma-separated preferences and status labels', () => {
    expect(splitList('Python, SQL, , React')).toEqual(['Python', 'SQL', 'React']);
    expect(label('awaiting_approval')).toBe('Awaiting approval');
  });
});
