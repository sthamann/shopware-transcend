// Second implementation of the v2 transition semantics for admitted JSON programs.
// No package admission, I/O adapters or commit authority. Each input line is one independent invocation.
import { createHash } from 'node:crypto';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { realpathSync } from "node:fs";

const check = (test, reason) => { if (!test) throw new Error(reason); };
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const map = (obj, fn) => Object.fromEntries(Object.keys(obj).sort().map(k => [k, fn(obj[k])]));
const canonical = x => Array.isArray(x) ? x.map(canonical) : object(x) ? map(x, canonical) : x;
const encode = x => JSON.stringify(canonical(x));
const digest = x => createHash('sha256').update(encode(x)).digest('hex');
const same = (a,b) => encode(a) === encode(b);
const fits = (value, limit) => check(Buffer.byteLength(encode(value)) <= limit, 'value limit');

function type(value) {
  if (object(value)) return map(value, type);
  if (typeof value === 'boolean') return 'bool';
  if (Number.isSafeInteger(value)) return 'int';
  check(typeof value === 'string' && Buffer.byteLength(value) <= 65536, 'invalid value');
  return 'text';
}

// Include both branches even when the current invocation traverses only one.
function authorize(app, policy, action) {
  check(policy.actions.includes(action), 'unavailable');
  const seen = new Set();
  function visit(name) {
    if (seen.has(name)) return;
    seen.add(name);
    check(Object.hasOwn(app.actions, name), 'unknown action');
    walk(app.actions[name].steps);
    walk(app.actions[name].return);
  }
  function walk(x) {
    if (typeof x === 'string' && x.startsWith('$state.')) {
      check(policy.read.includes(x.split('.')[1]), 'read denied');
    } else if (object(x)) {
      Object.values(x).forEach(walk);
    } else if (Array.isArray(x)) {
      const [op,name] = x;
      if (op === 'literal') return;
      if (op === 'call') visit(name);
      if (op === 'put') check(policy.write.includes(name), 'write denied');
      if (op === 'read' || op === 'emit') check(Object.hasOwn(policy.ports, name), 'port denied');
      x.forEach(walk);
    }
  }
  visit(action);
}

const operations = {
  add: (a,b) => a+b, sub: (a,b) => a-b, mul: (a,b) => a*b,
  concat: (a,b) => a+b, lt: (a,b) => a<b, le: (a,b) => a<=b,
  eq: same, and: (a,b) => a && b, or: (a,b) => a || b, not: a => !a
};
class Suspension { constructor(request) { this.request = request; } }

export function preview({program, policy, action, input, state=program.state, version=0, answers={}}) {
  const app = canonical(program);
  check(app.schema === 'transcend.app/2', 'version');
  authorize(app,policy,action);
  check(same(type(state),type(app.state)), 'invalid state');
  fits(state,1<<20);
  state = structuredClone(state);
  const binding = digest([digest(app),policy]);
  const start = {binding, action, input, version, before:digest(state)};
  const effects = [], trace = [], reads = {};
  let fuel = 4096;
  function tick() { check(--fuel >= 0,'execution budget'); }

  function run(name,args,depth) {
    tick();
    const fn = app.actions[name];
    check(depth < 48 && same(type(args),fn.in), 'invalid invocation');
    fits(args,131072);
    trace.push(name);
    const env = {in:args,state,local:{}};
    function evaluate(node) {
      tick();
      if (typeof node === 'string' && node.startsWith('$')) {
        return node.slice(1).split('.').reduce((v,k) => {
          check(Object.hasOwn(v,k), 'unknown reference');
          return v[k];
        },env);
      }
      if (object(node)) return map(node,evaluate);
      if (!Array.isArray(node)) return node;
      const [op,a,b,c] = node;
      switch (op) {
        case 'literal': return a;
        case 'choose': return evaluate(a) ? evaluate(b) : evaluate(c);
        case 'call': return run(a,evaluate(b),depth+1);
        case 'read':
        case 'emit': {
          const request = {port:a,provider:policy.ports[a],input:evaluate(b)};
          if (op === 'emit') { effects.push(request); return {}; }
          const key = digest(request);
          if (!Object.hasOwn(answers,key)) throw new Suspension({key,...request});
          check(same(type(answers[key]),app.ports[a].out), 'invalid answer');
          reads[key] = digest(answers[key]);
          return answers[key];
        }
        default: {
          check(Object.hasOwn(operations,op), 'invalid operation');
          const result = operations[op](...node.slice(1).map(evaluate));
          type(result);
          return result;
        }
      }
    }
    function steps(rows) {
      for (const step of rows) {
        tick();
        const [op,a,b,c] = step;
        if (op === 'if') {
          const saved = env.local;
          env.local = {...saved};
          steps(evaluate(a) ? b : c);
          env.local = saved;
        } else if (op === 'require') {
          check(evaluate(a), 'precondition failed');
        } else if (op === 'emit') {
          evaluate(step);
        } else {
          check(op === 'put' || op === 'let','invalid step');
          const value = evaluate(b);
          fits(value,131072);
          (op === 'put' ? state : env.local)[a] = value;
        }
      }
    }
    steps(fn.steps);
    const result = evaluate(fn.return);
    check(same(type(result),fn.out), 'invalid result');
    return result;
  }

  try {
    const result = run(action,input,0);
    check(same(Object.keys(reads).sort(), Object.keys(answers).sort()), 'unused observations');
    const record = {...start,result,state,effects,reads,trace};
    fits(record,1<<20);
    return {status:'proposed',approval:digest(record),record};
  } catch (e) {
    if (e instanceof Suspension) return {...start,status:'suspended',request:e.request};
    throw e;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href) {
  for await (const line of createInterface({input:process.stdin})) {
    try { console.log(encode(preview(JSON.parse(line)))); }
    catch (e) { console.log(encode({status:'rejected',reason:e.message})); }
  }
}
