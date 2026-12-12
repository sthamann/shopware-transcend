// Parse in memory. Never resolve a project, read its tsconfig or execute modules.
"use strict";
const ts = require("./node_modules/typescript");
const fs = require("node:fs");
const zlib = require("node:zlib");
const out = { procedures: [], bindings: [], trees: {}, errors: [] };
const unsupported = n => { throw Error(ts.SyntaxKind[n.kind]); };
function lower(n) {
  if (ts.isIdentifier(n)) return ["local", n.text];
  if (n.kind === ts.SyntaxKind.ThisKeyword) return ["local","this"];
  if (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isNonNullExpression(n))
    return lower(n.expression);
  if (ts.isStringLiteralLike(n)) return ["literal", n.text];
  if (ts.isNumericLiteral(n) && Number.isSafeInteger(+n.text)) return ["literal", +n.text];
  if (n.kind === ts.SyntaxKind.NullKeyword) return ["literal", null];
  if (n.kind === ts.SyntaxKind.TrueKeyword || n.kind === ts.SyntaxKind.FalseKeyword)
    return ["literal", n.kind === ts.SyntaxKind.TrueKeyword];
  if (ts.isArrayLiteralExpression(n)) return ["list", n.elements.map(lower)];
  if (ts.isObjectLiteralExpression(n)) return ["object", n.properties.map(p => {
    if (!(ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) ||
        !(ts.isIdentifier(p.name) || ts.isStringLiteral(p.name))) unsupported(p);
    return [p.name.text, lower(p.initializer || p.name)];
  })];
  if (n.questionDotToken) unsupported(n);
  if (ts.isPropertyAccessExpression(n) && ts.isIdentifier(n.name))
    return ["index", lower(n.expression), ["literal",n.name.text]];
  if (ts.isElementAccessExpression(n)) return ["index",lower(n.expression),lower(n.argumentExpression)];
  if (ts.isBinaryExpression(n)) {
    const op = n.operatorToken.getText();
    if (["+","-","*","%","<",">","<=",">=","===","!==","??","&&","||"].includes(op))
      return ["binary",op,lower(n.left),lower(n.right)];
  }
  if (ts.isPrefixUnaryExpression(n) && n.operator===ts.SyntaxKind.ExclamationToken) return ["not",lower(n.operand)];
  if (ts.isConditionalExpression(n)) return ["select",lower(n.condition),lower(n.whenTrue),lower(n.whenFalse)];
  if (ts.isCallExpression(n)) {
    const args = n.arguments.map(lower);
    if (ts.isIdentifier(n.expression)) return ["import","js:function:"+n.expression.text,args];
    if (ts.isPropertyAccessExpression(n.expression) && !n.expression.questionDotToken)
      return ["import","js:method:"+n.expression.name.text,[lower(n.expression.expression),...args]];
  }
  unsupported(n);
}
function block(n) {
  if (ts.isBlock(n)) return n.statements.flatMap(block);
  if (ts.isReturnStatement(n) && n.expression) return [["return",lower(n.expression)]];
  if (ts.isVariableStatement(n)) return n.declarationList.declarations.map(d => {
    if (!ts.isIdentifier(d.name) || !d.initializer) unsupported(d);
    return ["set",d.name.text,lower(d.initializer)];
  });
  if (ts.isIfStatement(n)) return [["if",lower(n.expression),block(n.thenStatement),n.elseStatement ? block(n.elseStatement):[]]];
  if (ts.isExpressionStatement(n)) {
    const e = n.expression;
    if (ts.isBinaryExpression(e) && e.operatorToken.kind===ts.SyntaxKind.EqualsToken && ts.isIdentifier(e.left))
      return [["set",e.left.text,lower(e.right)]];
    if (ts.isCallExpression(e)) return [["eval",lower(e)]];
  }
  unsupported(n);
}

// Ambient DOM objects and imported SDKs must be supplied by a host.
function bindNames(p) {
  const names = new Set(["this", ...p.params]);
  function walk(x, collect) {
    if (!Array.isArray(x)) return;
    if (collect && x[0]==="set") names.add(x[1]);
    if (!collect && x.length===2 && x[0]==="local" && typeof x[1]==="string" && !names.has(x[1])) {
      x.splice(0,2,"import","js:global:"+x[1],[]);
      return;
    }
    for (const child of x) walk(child,collect);
  }
  walk(p.body,true);
  walk(p.body,false);
}
function parse(path, code) {
  const segments = [];
  if (/\.vue$/i.test(path)) {
    for (const match of code.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi))
      segments.push([match.index + match[0].indexOf(">") + 1, match[1]]);
  } else segments.push([0,code]);
  const trees = [];
  // Offsets on the wire refer to the original UTF8 bytes, including Vue markup.
  const offsets = new Uint32Array(code.length+1);
  let byte=0, pos=0;
  for (const ch of code) { byte+=Buffer.byteLength(ch); pos+=ch.length; offsets[pos]=byte; }
  for (const [prefix, text] of segments) {
    const kind = /\.tsx$/i.test(path) ? ts.ScriptKind.TSX : /\.(vue|[cm]?ts)$/i.test(path) ? ts.ScriptKind.TS : ts.ScriptKind.JSX;
    const file = ts.createSourceFile(path,text,ts.ScriptTarget.Latest,true,kind);
    const lineOffset = code.slice(0,prefix).split("\n").length;
    const line = n => lineOffset+file.getLineAndCharacterOfPosition(n.getStart(file)).line;
    const span = n => [offsets[prefix+n.getStart(file)],offsets[prefix+n.end]];
    if (file.parseDiagnostics.length) {
      out.errors.push({file:path,message:"UI syntax diagnostic TS"+file.parseDiagnostics[0].code});
      continue;
    }
    function visit(n) {
      if ((ts.isFunctionDeclaration(n) || ts.isMethodDeclaration(n) || ts.isArrowFunction(n)
        || ts.isFunctionExpression(n) || ts.isGetAccessorDeclaration(n) || ts.isSetAccessorDeclaration(n))
        && n.body) {
        const name = n.name || n.parent.name;
        const label = name ? name.getText(file).slice(0,125) : "callback@"+span(n)[0];
        const owner = ts.isClassLike(n.parent) && n.parent.name ? n.parent.name.text+"::":"";
        const visible = !(name && ts.isPrivateIdentifier(name)) && !(ts.getCombinedModifierFlags(n) & (ts.ModifierFlags.Private | ts.ModifierFlags.Protected));
        const p = {file:path,language:"javascript",line:line(n),range:span(n),symbol:owner+label,
          params:[],public:visible && !!name};
        try {
          if (n.asteriskToken || ts.getCombinedModifierFlags(n)&ts.ModifierFlags.Async) unsupported(n);
          for (const a of n.parameters) {
            if (!ts.isIdentifier(a.name) || a.initializer || a.dotDotDotToken) unsupported(a);
            p.params.push(a.name.text);
          }
          p.body = ts.isBlock(n.body) ? block(n.body) : [["return", lower(n.body)]];
          bindNames(p);
        } catch (e) { delete p.body; p.hostReason = e.message; }
        out.procedures.push(p);
      }
      if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && n.arguments.length &&
          /^(register|override|extend|addEventListener|on|subscribe|dispatch|mount|use|addAction|addFilter|registerBlockType)$/.test(n.expression.name.text)) {
        const arg = n.arguments[0], handler = n.arguments[1];
        out.bindings.push({file:path,line:line(n),kind:n.expression.name.text,
          event:ts.isStringLiteralLike(arg)?arg.text:null,
          handler:handler && ts.isIdentifier(handler)?handler.text:null});
      }
      const node = {type:ts.SyntaxKind[n.kind],range:span(n)};
      const children=[];
      ts.forEachChild(n,c=>{children.push(visit(c));});
      if (children.length) node.children=children;
      return node;
    }
    trees.push(visit(file));
  }
  out.trees[path]=zlib.gzipSync(JSON.stringify(trees)).toString("base64");
}

for (const [path, data] of Object.entries(JSON.parse(fs.readFileSync(0,"utf8")))) {
  try { parse(path,new TextDecoder("utf8",{fatal:true,ignoreBOM:true}).decode(Buffer.from(data,"base64"))); }
  catch { out.errors.push({file:path,message:"UI parser limit or invalid encoding"}); }
}
process.stdout.write(JSON.stringify(out));
