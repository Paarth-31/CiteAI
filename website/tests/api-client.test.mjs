import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function loadClient(fetch) {
  const values = new Map();
  const storage = { getItem: name => values.get(name), removeItem: name => values.delete(name) };
  const events = [];
  const document = { cookie: 'csrf_access_token=expired; csrf_refresh_token=valid-refresh' };
  const context = {
    exports: {}, document, localStorage: storage, sessionStorage: storage,
    window: { dispatchEvent: event => events.push(event.type) },
    Headers, FormData, AbortController, DOMException, Event, setTimeout, clearTimeout,
    fetch: (url, init) => fetch(url, init, document),
  };
  const source = readFileSync(new URL('../lib/api.ts', import.meta.url), 'utf8');
  const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } });
  vm.runInNewContext(compiled.outputText, context);
  return { ...context.exports, events };
}

test('concurrent expired requests share a cookie refresh and replay with fresh CSRF', async () => {
  let refreshes = 0;
  const client = loadClient(async (url, init, document) => {
    const nonce = new Headers(init.headers).get('X-CSRF-TOKEN');
    assert.equal(init.credentials, 'same-origin');
    assert.equal(new Headers(init.headers).has('Authorization'), false);
    if (url === '/api/auth/refresh') {
      refreshes++;
      assert.equal(nonce, 'valid-refresh');
      await new Promise(resolve => setTimeout(resolve, 10));
      document.cookie = 'csrf_access_token=fresh; csrf_refresh_token=valid-refresh';
      return Response.json({ success: true });
    }
    return nonce === 'fresh' ? Response.json({ ok: true }) : Response.json({ msg: 'Token has expired' }, { status: 401 });
  });
  const options = { method: 'POST', body: JSON.stringify({ status: 'ready' }) };
  const results = await Promise.all([client.apiFetch('/api/documents', options), client.apiFetch('/api/inference', options)]);
  assert.equal(results.every(result => result.ok), true);
  assert.equal(refreshes, 1);
});

test('rejected refresh dispatches expiration without replaying the operation', async () => {
  let calls = 0;
  const client = loadClient(async () => {
    calls++;
    return Response.json({ msg: 'Token has expired' }, { status: 401 });
  });
  await assert.rejects(client.apiFetch('/api/documents/upload', { method: 'POST', body: new FormData() }), /Token has expired/);
  assert.equal(calls, 2);
  assert.deepEqual(client.events, ['citeai:session-expired']);
});

test('login errors are returned without attempting refresh', async () => {
  let calls = 0;
  const client = loadClient(async () => {
    calls++;
    return Response.json({ error: 'Invalid credentials' }, { status: 401 });
  });
  await assert.rejects(client.apiFetch('/api/auth/login', { method: 'POST' }), /Invalid credentials/);
  assert.equal(calls, 1);
});
