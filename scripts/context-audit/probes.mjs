import assert from 'node:assert/strict';
import * as built from './built.mjs';
import { TextRetainer as Reference } from './baseline.mjs';

const Candidate = built.TextRetainer;
const head = maxBytes => ({ kind: 'head', maxBytes });
const tail = maxBytes => ({ kind: 'tail', maxBytes });
const both = (headBytes, tailBytes) => ({ kind: 'headTail', headBytes, tailBytes });
const results = {};
function probe(name, run) {
  try { run(); results[name] = { pass: true }; }
  catch (error) { results[name] = { pass: false, reason: String(error.message).slice(0, 250) }; }
}

// The reference consumes a private snapshot of every byte chunk. Assertions run again
// after mutation and after every subsequent push, including non-consuming finish().
function compare(strategy, chunks) {
  const candidate = new Candidate(strategy);
  const reference = new Reference(strategy);
  for (const chunk of chunks) {
    const snapshot = typeof chunk === 'string' ? chunk : Uint8Array.from(chunk);
    assert.deepEqual(candidate.push(chunk), reference.push(snapshot));
    if (typeof chunk !== 'string') chunk.fill(33);
    assert.deepEqual(candidate.finish(), reference.finish());
  }
}
probe('exports', () => assert.deepEqual(Object.keys(built).sort(),
  ['TextRetainer', 'ItemRetainer', 'describeOmitted', 'formatRetentionNotice', 'truncateWithoutSplittingSurrogatePair'].sort()));
probe('head_tail', () => {
  for (const mode of [head(3), tail(3)]) compare(mode, [new Uint8Array([97, 98, 99, 100]), Uint8Array.of(101)]);
});
probe('buffer_view', () => {
  for (const mode of [head(2), tail(2), both(2, 2)]) {
    const buf = Buffer.from('xabcdz');
    compare(mode, [buf.subarray(1, 5)]);
  }
});
probe('rolling', () => compare(both(2, 3), ['a', 'bc', Uint8Array.of(100,101), 'fgh', 'i']));
probe('utf8', () => {
  const bytes = new TextEncoder().encode('aé🌱界z');
  for (const mode of [head(4), tail(3), both(2, 2), both(5, 99)]) {
    compare(mode, Array.from(bytes, n => Uint8Array.of(n)));
  }
});
probe('empty_tiny', () => {
  for (const mode of [head(0), tail(0), both(0,0), both(1,0), tail(1)]) {
    compare(mode, ['', new Uint8Array(0), 'a', '', 'bc', new Uint8Array(0)]);
  }
});
probe('seeded_stress', () => {
  let state = 98971;
  const random = n => ((state = (Math.imul(state,1664525) + 1013904223) >>> 0) >>> 8) % n;
  for (let trial=0; trial<96; trial++) {
    const a=random(31), b=random(29);
    const mode=[head(a),tail(b),both(a,b)][trial%3];
    const backing = new Uint8Array(89);
    function* input() {
      for(let step=0;step<30;step++) {
        if(step%7===0){ yield 'é🌱'; continue; }
        for(let i=0;i<backing.length;i++) backing[i]=32+random(90);
        yield backing.subarray(random(15), 15+random(74));
      }
    }
    compare(mode,input());
  }
});
probe('retained_backings', () => {
  const live = [];
  function feed(i) {
    const source = new Uint8Array(1024*1024);
    source[10] = 65;
    const r = new Candidate([head(8),tail(8),both(4,4)][i%3]);
    r.push(i%2 ? source : source.subarray(10, 19));
    live.push(r);
  }
  global.gc(); global.gc();
  const start = process.memoryUsage().arrayBuffers;
  for(let i=0;i<64;i++) feed(i);
  global.gc(); global.gc();
  const retained = process.memoryUsage().arrayBuffers - start;
  assert(retained < 4*1024*1024, `retained ${retained} bytes`);
  assert.equal(live.map(r=>r.finish()).length,64);
});
console.log(JSON.stringify(results));
