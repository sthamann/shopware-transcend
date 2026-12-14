// Independent evaluator for pure UCIR scalar expressions. Never evaluate guest text.
export function evaluate(image, owner, event, payload) {
  function check(ok) {
    if (!ok) throw Error('Outside scalar profile');
  }
  function scalar(v) {
    check(typeof v === 'boolean' || typeof v === 'string' || Number.isSafeInteger(v));
    return v;
  }
  function select(obj, pointers) {
    return pointers.map(p => {
      check(/^\/[a-zA-Z0-9._-]+$/.test(p) && Object.hasOwn(obj,p.slice(1)));
      return scalar(obj[p.slice(1)]);
    });
  }
  let remaining = 512;
  const pkg = image.packages[owner];
  function invoke(id, args) {
    check(--remaining > 0 && Object.hasOwn(pkg.module.procedures,id));
    const proc = pkg.module.procedures[id];
    check(proc.public === true && proc.params.length === args.length);
    check(proc.body.length === 1 && proc.body[0][0] === 'return');
    const locals = new Map(proc.params.map((p,i) => [p,args[i]]));
    function expr(node) {
      check(--remaining > 0 && Array.isArray(node));
      const [op,name,left,right] = node;
      if (op === 'local') return scalar(locals.get(name));
      if (op === 'literal') return scalar(name);
      if (op === 'import') {
        check(Object.hasOwn(pkg.providers ?? {},name));
        const provider = pkg.providers[name];
        check(provider.owner === owner);
        return invoke(provider.entry,select(left.map(expr),provider.inputs));
      }
      check(op === 'binary');
      const a = expr(left);
      if (name === '&&' || name === '||') {
        check(typeof a === 'boolean');
        if (a === (name === '||')) return a;
        const b = expr(right);
        check(typeof b === 'boolean');
        return b;
      }
      const b = expr(right);
      check(Number.isSafeInteger(a) && Number.isSafeInteger(b));
      switch (name) {
        case '+': return scalar(a+b);
        case '-': return scalar(a-b);
        case '*': return scalar(a*b);
        case '<': return a<b;
        case '>': return a>b;
        case '<=': return a<=b;
        case '>=': return a>=b;
        default: throw Error('Unsupported operator');
      }
    }
    return expr(proc.body[0][1]);
  }
  const handlers = image.events[event];
  check(handlers.length === 1 && !handlers[0].filter && handlers[0].owner === owner);
  return invoke(handlers[0].entry, select(payload,handlers[0].inputs));
}
