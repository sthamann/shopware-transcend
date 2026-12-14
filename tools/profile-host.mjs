// Independent consumer of the pure scalar event subset. All paths and digests come
// from the operator. The caller supplies only the action name and the input values.
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { tmpdir } from 'node:os';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import assert from 'node:assert/strict';
import {evaluate} from './portable-core.mjs';

function checked(path, expected) {
  const bytes = readFileSync(path);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), expected, 'Digest mismatch');
  return bytes;
}
function scalar(v, t) {
  if (t === 'integer') return Number.isSafeInteger(v);
  return ['boolean', 'string'].includes(t) && typeof v === t;
}
function preview(root,[path, appPin, policyPath, policyPin, name]) {
  const bundle = join(root, 'bundle.zip');
  writeFileSync(bundle, checked(resolve(path),appPin));
  function member(file) {
    const data = spawnSync('unzip',['-p',bundle,file],{timeout:10000,maxBuffer:64*1024*1024});
    assert.equal(data.status,0);
    return data.stdout;
  }
  const manifest = JSON.parse(member('app.json'));
  assert.equal(manifest.schema,'transcend.app/1');
  assert.equal(manifest.contract.schema,'transcend.contract/1');
  assert(Object.hasOwn(manifest.contract.actions,name));
  const cap = manifest.contract.actions[name];
  const bytes = member('profile.json');
  assert.equal(createHash('sha256').update(bytes).digest('hex'),manifest.files['profile.json']);
  const profile = JSON.parse(bytes);
  const policy = JSON.parse(checked(policyPath, policyPin));
  const raw = member('application.json');
  assert.equal(createHash('sha256').update(raw).digest('hex'),profile.artifacts['application.json']);
  const image = JSON.parse(raw);
  assert.equal(image.tenant,profile.tenant);
  assert.equal(profile.schema, 'transcend.profile/1');
  assert.equal(profile.activation, 'blocked');
  assert.equal(policy.tenant, profile.tenant);
  assert(Object.hasOwn(policy.actions, name));
  const action = policy.actions[name];
  assert.deepEqual(action.inputs,cap.inputs);
  assert(!cap.stateful && cap.events.includes(action.event) && cap.output===action.output);
  assert(Object.keys(action).every(k => ['event','inputs','output','context'].includes(k)));
  assert(Object.hasOwn(profile.events, action.event));
  const handlers = profile.events[action.event];
  assert(handlers.length === 1 && !handlers[0].filter);
  const owner = handlers[0].owner;
  assert(policy.grants[owner].events.includes(action.event));
  assert(Object.values(profile.packages).every(p => p.gaps.every(g => g.event !== action.event)));
  const input = readFileSync(0);
  assert(input.length <= 65536);
  const data = JSON.parse(input);
  assert(data && typeof data === 'object' && !Array.isArray(data));
  assert.deepEqual(Object.keys(data).sort(), Object.keys(action.inputs).sort());
  const payload = Object.create(null);
  for (const [k,t] of Object.entries(action.inputs)) {
    assert(scalar(data[k], t));
    payload[k] = data[k];
  }
  for (const k of action.context ?? []) {
    assert(!Object.hasOwn(payload, k) && Object.hasOwn(policy.context,k));
    payload[k] = policy.context[k];
  }
  const value = evaluate(image,owner,action.event,payload);
  assert(scalar(value,action.output));
  return {value,state:{},effects:[]};
}
const root=mkdtempSync(join(tmpdir(),'transcend-'));
try {
  console.log(JSON.stringify(preview(root, process.argv.slice(2))));
} catch {
  console.error('Profile rejected or outside pure event subset');
  process.exitCode = 2;
} finally {
  rmSync(root,{recursive:true,force:true});
}
