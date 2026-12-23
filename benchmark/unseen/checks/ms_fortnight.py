from _node import run

run(
    "src/index.ts",
    "ms.ts",
    """
import { parse } from './ms.ts';
const week = 7 * 24 * 60 * 60 * 1000;
assert.equal(parse('1 fortnight'), 2 * week);
assert.equal(parse('2 fortnights'), 4 * week);
assert.equal(parse('1.5fortnights'), 3 * week);
assert.equal(parse('1 week'), week);
assert.equal(parse('1w'), week);
assert.equal(parse('2 days'), 2 * week / 7);
assert.ok(Number.isNaN(parse('2 fortnite')));
""",
)
