// Runs the bookmark (tools/browser-refresh.js) on a pretend page. No network, no key.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '../tools/browser-refresh.js'), 'utf8');

function clickOn(hostname) {
  const box = { style: {}, innerHTML: '' };
  vm.runInNewContext(SOURCE, {
    window: {}, location: { hostname },
    document: { body: { appendChild() {} }, getElementById: () => null, createElement: () => box },
    fetch: () => assert.fail('it must not read or send anything here'),
  });
  return box.innerHTML;
}

// micro1's member area opens jobs in an overlay, so there is no job page to go to by hand.
for (const host of ['talent.micro1.ai', 'www.micro1.ai']) {
  test(`on ${host} the bookmark links to a page where it works`, () => {
    assert.match(clickOn(host), /href="https:\/\/jobs\.micro1\.ai\/post\/[0-9a-f-]{36}"/);
  });
}
