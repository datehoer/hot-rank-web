// Exercise the deployed routing logic without loading any Cloudflare identity or network.
import {readFileSync} from 'node:fs';
import {strict as assert} from 'node:assert';
import test from 'node:test';
const script = readFileSync(new URL('../deploy/press/mail-worker.mjs', import.meta.url), 'utf8')
    .replace("import { EmailMessage } from 'cloudflare:email';",
             'class EmailMessage {constructor(from,to,raw){Object.assign(this,{from,to,raw})}}');
const {default: worker} = await import('data:text/javascript;base64,' + Buffer.from(script).toString('base64'));
test('14 scheduled issues, recipient, expiry, authorization and dry run', async t => {
  const start = Date.parse('2026-12-28T19:00:00+08:00');
  const from = 'newsletter@email.hotday.uk', to = 'test@example.org';
  const sends = [];
  const env = {SENDER:from, RECIPIENT:to, TRIAL_KEY:'unit',
    EMAIL:{send:async message => {sends.push(message);return {messageId:'test'}}}};
  let when = start;
  t.mock.method(Date, 'now', () => when);
  const submit = (n, recipient=to, key='unit', proof=false, messageNumber=n) => {
    const body = 'From: HotDay <' + from + '>\r\nTo: ' + recipient +
      '\r\nMessage-ID: <123.hotday-' + messageNumber + '@email.hotday.uk>\r\nContent-Type: multipart/mixed\r\n\r\n';
    return worker.fetch(new Request('https://test.invalid/' + (proof?'proof':'send/'+n), {
      method:proof?'PUT':'POST', body, headers:{Authorization:'Bearer '+key,
      'Content-Type':'message/rfc822','Content-Length':String(body.length)}}),env);
  };
  when = start - 1;
  assert.equal((await submit('024')).status,404);
  when = start;
  assert.equal((await submit('024',to,'unit',true)).status,200);
  assert.equal((await submit('024',to,'wrong')).status,404);
  assert.equal((await submit('024','other@example.org')).status,400);
  assert.equal((await submit('024',to,'unit',false,'023')).status,400);
  assert.equal((await submit('023')).status,404);
  assert.equal((await submit('025')).status,404);
  assert.equal(sends.length,0);
  for (let i=0;i<14;i++){
    const n=String(24+i).padStart(3,'0');
    const opens = start + i * 12 * 3600000;
    when = opens + 15 * 60000;
    assert.deepEqual(await (await submit(n)).json(),{id:'test'});
    when = opens + 5 * 3600000;
    assert.equal((await submit(n)).status,404);
  }
  assert.equal(when, Date.parse('2027-01-04T12:00:00+08:00'));
  assert.equal((await submit('037',to,'unit',true)).status,404);
  when = Date.parse('2027-01-04T19:00:00+08:00');
  assert.equal((await submit('038')).status,404);
  assert.equal(sends.length,14);
  assert(sends.every(s=>s.from===from && s.to===to));
});
