import { EmailMessage } from 'cloudflare:email';

// Narrow relay for the 14 scheduled editions. PUT validates MIME without calling send().
const start = Date.parse('2026-12-28T19:00:00+08:00');
const interval = 12 * 3600000;
const end = start + 13 * interval + 5 * 3600000;
const missing = () => new Response(null, { status: 404 });
export default {
  async fetch(request, env) {
    const now = Date.now();
    if (now >= end || !env.TRIAL_KEY ||
        request.headers.get('Authorization') !== 'Bearer ' + env.TRIAL_KEY) return missing();
    const path = new URL(request.url).pathname;
    if (request.method === 'GET' && path === '/health') {
      return Response.json({ ready: !!env.EMAIL, from: env.SENDER, to: env.RECIPIENT, end });
    }
    const proof = request.method === 'PUT' && path === '/proof';
    const slot = Math.floor((now - start) / interval);
    const number = String(24 + slot).padStart(3, '0');
    if (!proof && (request.method !== 'POST' || slot < 0 || slot >= 14 ||
        path !== '/send/' + number || (now - start) % interval >= 5 * 3600000)) return missing();
    const length = Number(request.headers.get('content-length'));
    if (request.headers.get('content-type') !== 'message/rfc822' ||
        !length || length > 25 * 1024 * 1024) return new Response(null, { status: 413 });
    const body = await request.arrayBuffer();
    const head = new TextDecoder().decode(body.slice(0, 16384)).split('\r\n\r\n')[0].replace(/\r\n[ \t]+/g, ' ');
    const fields = name => head.split('\r\n').filter(l => l.toLowerCase().startsWith(name + ':'));
    if (fields('from').length !== 1 || !fields('from')[0].endsWith('<' + env.SENDER + '>') ||
        fields('to').length !== 1 || fields('to')[0] !== 'To: ' + env.RECIPIENT ||
        fields('cc').length || fields('bcc').length ||
        !head.includes('multipart/mixed') || body.byteLength !== length ||
        (!proof && !fields('message-id')[0]?.includes('.hotday-' + number + '@email.hotday.uk>'))) {
      return new Response(null, {status: 400});
    }
    if (proof) return Response.json({preview: true, bytes: length});
    const message = new EmailMessage(env.SENDER, env.RECIPIENT, new Response(body).body);
    const result = await env.EMAIL.send(message);
    return Response.json({id: result.messageId});
  }
};
