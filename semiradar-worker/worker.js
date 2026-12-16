const DAY = 86400;
const LIMIT = 6 * 1024 * 1024;
const mediaPath = /^\/admin\/media\/((?:image|png)-[a-f0-9-]{36})$/;
const encoder = new TextEncoder();

async function sign(secret, value) {
  const key = await crypto.subtle.importKey('raw', encoder.encode(secret), {name:'HMAC', hash:'SHA-256'}, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, encoder.encode('card-session-v2:' + value)))
    .reduce((hex, byte) => hex + byte.toString(16).padStart(2, '0'), '');
}

function equal(a, b) {
  const left = encoder.encode(a);
  const right = encoder.encode(b);
  return left.byteLength === right.byteLength && crypto.subtle.timingSafeEqual(left, right);
}

async function authorized(request, env) {
  const cookie = request.headers.get('Cookie')?.match(/(?:^|;\s*)sr_cards=([0-9]+)\.([a-f0-9]{64})(?:;|$)/);
  return cookie && Number(cookie[1]) > Date.now() / 1000 &&
    equal(await sign(env.CARD_SERVICE_KEY, cookie[1]), cookie[2]);
}

function response(body, status=200, headers={}) {
  return new Response(body, {status, headers:{'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff', ...headers}});
}

function redirect(path, cookie) {
  return response(null, 303, {Location:path, ...(cookie ? {'Set-Cookie':cookie} : {})});
}

async function adminAsset(env, url, path) {
  const asset = await env.SITE.fetch(new Request(new URL(path, url)));
  return response(asset.body, asset.status, {
    'Content-Type':'text/html; charset=utf-8',
    'Content-Security-Policy':"default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'"
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = decodeURIComponent(url.pathname);
    const method = request.method;
    if (/^\/card-editor\/(?:editor|login)\.html\/?$/.test(path)) return response(null, 404);
    if (path === '/headlines.json') {
      if (method === 'GET') {
        const feed = await env.CARDS.prepare('SELECT content FROM public_feed WHERE id=1').first('content');
        return feed ? response(feed, 200, {'Content-Type':'application/json; charset=utf-8'}) : env.SITE.fetch(request);
      }
      if (method === 'PUT') {
        const token = request.headers.get('Authorization') || '';
        if (!env.CARD_SERVICE_KEY || !equal(token, 'Bearer ' + env.CARD_SERVICE_KEY)) return response(null, 401);
        const content = await request.text();
        if (content.length > 500000) return response(null, 413);
        let feed;
        try { feed = JSON.parse(content); } catch { return response(null, 400); }
        if (!feed?.author || !feed.clipping || !feed.monitor) return response(null, 400);
        await env.CARDS.prepare('INSERT OR REPLACE INTO public_feed (id,content) VALUES (1,?)').bind(content).run();
        return response(null, 204);
      }
      return response(null, 405);
    }
    if (path === '/') return env.SITE.fetch(new Request(new URL('/index.html', url), request));
    if (path !== '/admin' && !path.startsWith('/admin/')) return env.SITE.fetch(request);
    if (!env.CARD_ADMIN_PASSWORD || !env.CARD_SERVICE_KEY) return response('관리자 설정을 확인해 주세요.', 503);
    if (method !== 'GET' && request.headers.get('Origin') !== url.origin) return response(null, 403);
    const cookie = 'Path=/admin; HttpOnly; Secure; SameSite=Strict';
    if (path === '/admin/login') {
      if (method === 'GET') return adminAsset(env, url, '/card-editor/login.html');
      if (method !== 'POST' || !request.headers.get('Content-Type')?.startsWith('application/x-www-form-urlencoded')) return response(null, 405);
      const candidate = (await request.formData()).get('password');
      if (typeof candidate !== 'string' || !equal(candidate, env.CARD_ADMIN_PASSWORD)) {
        return response('비밀번호가 맞지 않습니다. /admin/login에서 다시 시도하세요.', 401, {'Content-Type':'text/plain; charset=utf-8'});
      }
      const expires = String(Math.floor(Date.now() / 1000) + DAY);
      const signed = `sr_cards=${expires}.${await sign(env.CARD_SERVICE_KEY, expires)}; ${cookie}; Max-Age=${DAY}`;
      if (request.headers.get('Accept') === 'application/json') {
        return response('{"ok":true}', 200, {'Content-Type':'application/json', 'Set-Cookie':signed});
      }
      return redirect('/admin', signed);
    }
    if (!await authorized(request, env)) return path === '/admin' ? redirect('/admin/login') : response(null, 401);
    if (path === '/admin' && method === 'GET') return adminAsset(env, url, '/card-editor/editor.html');
    if (path === '/admin/logout' && method === 'POST') return redirect('/admin/login', `sr_cards=; ${cookie}; Max-Age=0`);
    if (path === '/admin/deck') {
      const jsonHeaders = {'Content-Type':'application/json; charset=utf-8'};
      if (method === 'GET') {
        const content = await env.CARDS.prepare('SELECT content FROM card_deck WHERE id=1').first('content');
        return response(content || 'null', 200, jsonHeaders);
      }
      if (method === 'DELETE') {
        await env.CARDS.prepare('DELETE FROM card_deck WHERE id=1').run();
        return response(null, 204);
      }
      if (method === 'PUT') {
        const content = await request.text();
        if (content.length > 200000) return response(null, 413);
        let deck;
        try { deck = JSON.parse(content); } catch { return response(null, 400); }
        if (!deck || typeof deck.title !== 'string' || typeof deck.url !== 'string' ||
            !Array.isArray(deck.cards) || deck.cards.length !== 4 ||
            !deck.cards.every(card => Array.isArray(card?.layers) && card.layers.length <= 30)) return response(null, 400);
        await env.CARDS.prepare('INSERT OR REPLACE INTO card_deck (id,content) VALUES (1,?)').bind(content).run();
        return response(null, 204);
      }
    }
    const media = path.match(mediaPath);
    if (media) {
      const key = media[1];
      if (method === 'GET') {
        const object = await env.MEDIA.get(key);
        return object ? response(object.body, 200, {'Content-Type':object.httpMetadata.contentType}) : response(null, 404);
      }
      if (method === 'PUT') {
        const contentType = request.headers.get('Content-Type');
        if (!['image/png','image/jpeg','image/webp'].includes(contentType) ||
            (key.startsWith('png-') && contentType !== 'image/png')) return response(null, 415);
        if (Number(request.headers.get('Content-Length')) > LIMIT) return response(null, 413);
        const image = await request.arrayBuffer();
        if (!image.byteLength || image.byteLength > LIMIT) return response(null, 413);
        await env.MEDIA.put(key, image, {httpMetadata:{contentType}});
        return response(null, 204);
      }
    }
    return response(null, 404);
  }
};
