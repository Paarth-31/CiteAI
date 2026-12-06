import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

test('API requests have one same-origin Flask rewrite and no shadow provider route', () => {
  const config = readFileSync(new URL('../next.config.ts', import.meta.url), 'utf8');
  assert.match(config, /beforeFiles:.*source: '\/api\/:path\*'.*destination: backend \+ '\/api\/:path\*'/);
  assert.equal(existsSync(new URL('../app/api/indian-kanoon/search/route.ts', import.meta.url)), false);
});
