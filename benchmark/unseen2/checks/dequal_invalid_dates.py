from _tools import node

node(
    """
import { copyFileSync } from 'node:fs';
for (const name of ['index', 'lite']) {
  copyFileSync(`src/${name}.js`, `unseen_${name}.mjs`);
  const { dequal } = await import(`./unseen_${name}.mjs`);
  const bad = () => new Date(NaN);
  assert.equal(dequal(bad(), bad()), true, name);
  assert.equal(dequal({ a: [bad()] }, { a: [bad()] }), true, name);
  assert.equal(dequal(bad(), new Date(0)), false, name);
  assert.equal(dequal(new Date(0), bad()), false, name);
  assert.equal(dequal(new Date(5), new Date(5)), true, name);
  assert.equal(dequal(new Date(5), new Date(6)), false, name);
  assert.equal(dequal(NaN, NaN), true, name);
}
""",
    module=True,
)
