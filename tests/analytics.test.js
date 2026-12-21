const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync('site/analytics.js', 'utf8');

function load(umami) {
  const window = {
    location: {href: 'https://openknowledgegraphs.com/?tab=ontologies', hostname: 'openknowledgegraphs.com', pathname: '/'},
    umami,
  };
  vm.runInNewContext(source, {URL, window, document: {}});
  return window;
}

test('okgTrack forwards name and payload to the tracker', () => {
  const calls = [];
  const w = load({track: (...args) => calls.push(args)});
  w.okgTrack('download_click', {file: 'x'});
  assert.equal(JSON.stringify(calls), JSON.stringify([["download_click", {file: "x"}]]));
});

test('okgTrack is a no-op when the tracker is missing and swallows errors', () => {
  assert.doesNotThrow(() => load(undefined).okgTrack('a', {}));
  assert.doesNotThrow(() => load({track: 5}).okgTrack('a', {}));
  assert.doesNotThrow(() => load({track() { throw new Error('blocked'); }}).okgTrack('a', {}));
});

test('url q values are masked; empty q, key order and other params are kept', () => {
  const w = load();
  const out = w.okgBeforeSend('event', {url: '/?tab=jobs&q=secret%20words&page=2#top', name: 'x'});
  assert.equal(out.url, '/?tab=jobs&q=_&page=2#top');
  assert.equal(w.okgBeforeSend('event', {url: '/?q=&tab=a'}).url, '/?q=&tab=a');
  assert.equal(w.okgBeforeSend('event', {url: '/?tab=a'}).url, '/?tab=a');
  assert.equal(w.okgBeforeSend('event', {url: '/?aq=keep&q=gone'}).url, '/?aq=keep&q=_');
  assert.ok(!JSON.stringify(out).includes('secret'));
});

test('same-site referrers are masked, off-site referrers are unchanged', () => {
  const w = load();
  for (const host of ['openknowledgegraphs.com', 'www.openknowledgegraphs.com']) {
    assert.equal(w.okgBeforeSend('event', {referrer: `https://${host}/?q=abc&tab=x`}).referrer, `https://${host}/?q=_&tab=x`);
  }
  const off = 'https://search.example/?q=abc';
  assert.equal(w.okgBeforeSend('event', {referrer: off}).referrer, off);
  assert.equal(w.okgBeforeSend('event', {referrer: ''}).referrer, '');
});

test('error payloads: url, message and stack are cleaned and the stack is cut', () => {
  const w = load();
  const stack = 'Error at https://openknowledgegraphs.com/?q=private%20text:1:2\n' + 'x'.repeat(5000);
  const out = w.okgBeforeSend('error', {name: 'TypeError', message: 'bad /?q=private', stack, handled: false, url: '/?q=private'});
  assert.equal(out.url, '/?q=_');
  assert.equal(out.message, 'bad /?q=_');
  assert.ok(out.stack.length <= 2000);
  assert.ok(!JSON.stringify(out).includes('private'));
  assert.equal(out.name, 'TypeError');
  assert.equal(out.handled, false);
});

test('non-error types leave message and stack alone; payload is returned unchanged otherwise', () => {
  const w = load();
  const payload = {website: 'w', name: 'outbound_link_click', data: {tab: 'kept'}, message: 'q=a', stack: 's'};
  const out = w.okgBeforeSend('event', payload);
  assert.equal(JSON.stringify(out), JSON.stringify(payload));
  assert.equal(w.okgBeforeSend('event', null), null);
  assert.equal(w.okgBeforeSend('event', undefined), undefined);
});

test('url and same-site referrer mask the whole q value, including parentheses and quotes', () => {
  const w = load();
  const out = w.okgBeforeSend('event', {url: "/?q=aa(bb)c'd\"e&tab=x#frag", referrer: 'https://openknowledgegraphs.com/?tab=y&q=aa)bb'});
  assert.equal(out.url, '/?q=_&tab=x#frag');
  assert.equal(out.referrer, 'https://openknowledgegraphs.com/?tab=y&q=_');
  assert.ok(!JSON.stringify(out).includes('bb'));
});

test('error message and stack mask the whole q value, including spaces and apostrophes', () => {
  const w = load();
  const out = w.okgBeforeSend('error', {
    message: "Failed to load /?q=bob's knowledge graph tools",
    stack: "Error: /?q=two words here\n    at x (https://openknowledgegraphs.com/app.js:1:2)",
  });
  assert.equal(out.message, 'Failed to load /?q=_');
  assert.equal(out.stack, 'Error: /?q=_\n    at x (https://openknowledgegraphs.com/app.js:1:2)');
  for (const word of ['bob', 'tools', 'two', 'words', 'here']) assert.ok(!JSON.stringify(out).includes(word), word);
});

test('input payload is not mutated', () => {
  const w = load();
  const payload = {url: '/?q=abc'};
  w.okgBeforeSend('event', payload);
  assert.equal(payload.url, '/?q=abc');
});
