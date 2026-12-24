from _tools import node

node("""
const parse = require('./index.js');
const args = ['--a=1', '--b', '2', '-c3', '-d', '4', '5', 'x', '--no-e', '--f'];
assert.deepEqual(parse(args, { numbers: false }),
  { _: ['5', 'x'], a: '1', b: '2', c: '3', d: '4', e: false, f: true });
const converted = { _: [5, 'x'], a: 1, b: 2, c: 3, d: 4, e: false, f: true };
assert.deepEqual(parse(args), converted);
assert.deepEqual(parse(args, {}), converted);
assert.deepEqual(parse(args, { numbers: true }), converted);
assert.deepEqual(parse(['--n', '007'], { numbers: false, alias: { n: 'num' } }),
  { _: [], n: '007', num: '007' });
assert.deepEqual(parse(['--s', '1', '2'], { string: ['s', '_'] }), { _: ['2'], s: '1' });
""")
