from _node import run

run(
    "src/index.js",
    "clsx.mjs",
    """
import { clsx } from './clsx.mjs';
assert.equal(clsx(new Map([['a', true], ['b', 0], ['c', 'x']])), 'a c');
assert.equal(clsx('z', new Map([['a', 1]]), { d: true, e: false }), 'z a d');
assert.equal(clsx([new Map([['a', 1]]), 'b']), 'a b');
assert.equal(clsx(new Map()), '');
assert.equal(clsx({ a: true, b: false }, ['c', ['d']]), 'a c d');
""",
)
