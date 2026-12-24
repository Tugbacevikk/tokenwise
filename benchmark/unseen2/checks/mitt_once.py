from _tools import node

node(
    """
import mitt from './src/index.ts';
const seen = [];
const e = mitt();
e.on('a', (v) => seen.push(['on', v]));
e.once('a', (v) => seen.push(['once', v]));
e.once('b', (v) => seen.push(['b', v]));
e.emit('a', 1);
e.emit('a', 2);
assert.deepEqual(seen, [['on', 1], ['once', 1], ['on', 2]]);
e.emit('b', 3);
e.emit('b', 4);
assert.deepEqual(seen.slice(3), [['b', 3]]);
assert.equal(e.all.get('a').length, 1);
""",
    module=True,
)
