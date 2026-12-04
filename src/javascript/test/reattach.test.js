'use strict';
// A reader follows a SHM removed and made again by another process (a pipeline restart).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const dao = require('..');

const name = `jsReattach${process.pid}`;
const file = path.join(os.tmpdir(), `${name}.im.shm`);
const sleep = (ms) => Promise.resolve().then(() => execFileSync('sleep', [String(ms / 1000)]));

// the writer: another process, as the pipeline; exits leaving the SHM file
function write(shape, value) {
    const code = `const d = require(${JSON.stringify(path.join(__dirname, '..'))});
                  d.create(${JSON.stringify(file)}, ${JSON.stringify(shape)}, 'float32',
                           { data: new Float32Array(${shape.reduce((a, b) => a * b)}).fill(${value}) });`;
    execFileSync(process.execPath, ['-e', code]);
}
function wipe() {                    // what ramaStop does: the file and its semaphores
    fs.rmSync(file, { force: true });
    for (const f of fs.readdirSync('/dev/shm'))
        if (f.startsWith(`sem.${name}_`)) fs.rmSync(path.join('/dev/shm', f), { force: true });
}
test.after(wipe);

test('a reader follows a restart', async () => {
    wipe();
    write([4, 4], 1);
    const d0 = dao.open(file);                // off by default: stays on the SHM it opened
    assert.strictEqual(d0.autoReattach, false);
    const r = dao.open(file, { autoReattach: true });
    assert.strictEqual(r.autoReattach, true);
    assert.strictEqual(r.getData()[0], 1);
    assert.strictEqual(r.isStale(), false);

    wipe();
    assert.strictEqual(r.isStale(), false, 'absent: not stale');
    assert.strictEqual(r.getData()[0], 1, 'old mapping kept meanwhile');

    write([2, 3], 7);
    assert.strictEqual(r.isStale(), true);
    await sleep(1100);                    // checked at most once per second
    const d = r.getData();
    assert.strictEqual(d.length, 6);
    assert.strictEqual(d[0], 7);
    assert.deepStrictEqual(r.shape, [2, 3]);
    assert.strictEqual(r.generation, 1);
    assert.strictEqual(d0.getData().length, 16, 'default: stays on the old SHM');
    assert.strictEqual(d0.generation, 0);
    d0.close();

    // setData from a reader handle lands in the new SHM
    wipe();
    write([2, 3], 0);
    await sleep(1100);
    r.setData(new Float32Array(6).fill(5));
    assert.strictEqual(dao.open(file, { autoReattach: false }).getData()[0], 5);

    // a wait after a restart waits on the new SHM's semaphore
    wipe();
    write([2, 3], 0);
    await sleep(1100);
    const posted = r.wait(3000);              // re-opens first, then waits on the new SHM
    assert.strictEqual(r.generation, 3);
    await sleep(200);                         // the wait is on its semaphore by now
    execFileSync(process.execPath, ['-e',     // another process publishes a frame
        `require(${JSON.stringify(path.join(__dirname, '..'))}).open(${JSON.stringify(file)}, { autoReattach: false })
             .setData(new Float32Array(6).fill(4));`]);
    assert.strictEqual(await posted, true, 'woken by the new SHM');
    assert.strictEqual(r.getData()[0], 4);
    r.close();
});

test('opt-out, explicit reattach, the writer never follows', async () => {
    wipe();
    write([1, 2], 1);
    const off = dao.open(file, { autoReattach: false });
    wipe();
    write([1, 3], 9);
    await sleep(1100);
    assert.strictEqual(off.getData().length, 2, 'opted out: still the old one');
    assert.strictEqual(off.reattach(), true);
    assert.deepStrictEqual(Array.from(off.getData()), [9, 9, 9]);
    assert.strictEqual(off.generation, 1);

    const w = dao.create(path.join(os.tmpdir(), `${name}w.im.shm`), [2], 'float32');
    assert.strictEqual(w.autoReattach, false);
    w.close();
    fs.rmSync(path.join(os.tmpdir(), `${name}w.im.shm`), { force: true });

    const env = { ...process.env, DAO_SHM_AUTO_REATTACH: '1' };
    const out = execFileSync(process.execPath, ['-e',
        `console.log(require(${JSON.stringify(path.join(__dirname, '..'))}).open(${JSON.stringify(file)}).autoReattach)`],
        { env }).toString().trim();
    assert.strictEqual(out.split('\n').pop(), 'true', 'DAO_SHM_AUTO_REATTACH=1: on');
});
