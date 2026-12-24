from _tools import node

node("""
const clean = require('./functions/clean');
for (const bad of [null, undefined, 5, {}, [], true]) assert.equal(clean(bad), null);
assert.equal(clean('  =v1.2.3 '), '1.2.3');
assert.equal(clean('nope'), null);
assert.equal(clean('1.2.3foo', { loose: true }), '1.2.3-foo');
assert.equal(require('./index').clean(null), null);
""")
