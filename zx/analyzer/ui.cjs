// Parse in memory. Never resolve a project, read its tsconfig or execute modules.
"use strict";
const ts = require("./node_modules/typescript");
const fs = require("node:fs");
const zlib = require("node:zlib");
const out = { procedures: [], bindings: [], trees: {}, errors: [] };
// Only regenerated linked modules opt in. Keep legacy capsule syntax and IDs stable.
const project = process.argv.includes("--project");
const unsupported = n => { throw Error(ts.SyntaxKind[n.kind]); };
function collection(n) {
  const prop = n.expression;
  const name = prop.name.text;
  const reduce = name === "reduce";
  if (!["filter","map","some","every","reduce","forEach","findIndex"].includes(name) ||
      n.arguments.length !== (reduce ? 2 : 1) || !ts.isArrowFunction(n.arguments[0])) return null;
  const callback = n.arguments[0];
  if (ts.getCombinedModifierFlags(callback)&ts.ModifierFlags.Async ||
      callback.parameters.length > (reduce ? 3 : 2)) unsupported(callback);
  const params = callback.parameters.map(a => {
    if (!ts.isIdentifier(a.name) || a.initializer || a.dotDotDotToken) unsupported(a);
    return a.name.text;
  });
  let expression = callback.body;
  if (ts.isBlock(expression)) {
    if (expression.statements.length!==1 || !ts.isReturnStatement(expression.statements[0]) ||
        !expression.statements[0].expression) {
      const locals=new Set();
      function declarations(node){
        if (ts.isFunctionLike(node))return;
        if(ts.isVariableDeclaration(node)){
          if(!ts.isIdentifier(node.name)||locals.has(node.name.text)||params.includes(node.name.text))unsupported(node);
          locals.add(node.name.text);
        }
        ts.forEachChild(node,declarations);
      }
      declarations(expression);
      return ["sequence",name,lower(prop.expression),params,["callback",[...locals],block(expression)],reduce?lower(n.arguments[1]):null];
    }
    expression = expression.statements[0].expression;
  }
  return ["sequence",name,lower(prop.expression),params,lower(expression),reduce?lower(n.arguments[1]):null];
}
function unpack(name, value) {
  if (ts.isIdentifier(name)) return [["set",name.text,value]];
  if (!ts.isObjectBindingPattern(name) && !ts.isArrayBindingPattern(name)) unsupported(name);
  return name.elements.flatMap((e,i)=>{
    if (ts.isOmittedExpression(e)) return [];
    if (e.dotDotDotToken || e.initializer) unsupported(e);
    const property=e.propertyName||e.name;
    if (ts.isObjectBindingPattern(name) && !(ts.isIdentifier(property)||ts.isStringLiteral(property))) unsupported(e);
    const k=ts.isArrayBindingPattern(name)?i:property.text;
    return unpack(e.name,["index",value,["literal",k]]);
  });
}
// Identify the source container, without constructing a Vue instance or running data().
function receiver(n,span){
  if(ts.isArrowFunction(n))return;
  let obj=ts.isPropertyAssignment(n.parent)?n.parent.parent:n.parent;
  if(ts.isClassLike(obj))return {key:"class@"+span(obj)[0],kind:"class"};
  if(!ts.isObjectLiteralExpression(obj))return;
  let kind="method";
  if(ts.isPropertyAssignment(obj.parent)&&ts.isObjectLiteralExpression(obj.parent.parent)&&
    ["methods","computed"].includes(obj.parent.name.getText())){
    if(obj.parent.name.getText()==="computed")kind="computed";
    obj=obj.parent.parent;
  }
  return {key:"object@"+span(obj)[0],kind};
}

function jsx(n){
  if(ts.isJsxText(n))return ["literal",n.text];
  if(ts.isJsxExpression(n))return n.expression?lower(n.expression):["literal",null];
  const attributes=ts.isJsxElement(n)?n.openingElement:n;
  const children=["list",(n.children||[]).map(jsx)];
  if(ts.isJsxFragment(n))return children;
  const props=attributes.attributes.properties.map(p=>{
    if(!ts.isJsxAttribute(p)||!ts.isIdentifier(p.name))unsupported(p);
    const val=p.initializer;
    return [p.name.text,!val?["literal",true]:ts.isJsxExpression(val)?jsx(val):lower(val)];
  });
  const name=attributes.tagName.getText();
  if(!/^[a-z][a-z0-9-]*$/.test(name))return ["import","js:component:"+name,[["object",props],children]];
  return ["object",[["tag",["literal",name]],["props",["object",props]],["children",children]]];
}
function lower(n) {
  if(project && (ts.isJsxElement(n)||ts.isJsxFragment(n)||ts.isJsxSelfClosingElement(n)))return jsx(n);
  if (project && ts.isTemplateExpression(n)) {
    return ["template",[["literal",n.head.text],...n.templateSpans.flatMap(x=>[lower(x.expression),["literal",x.literal.text]])]];
  }
  if (project && ts.isNewExpression(n) && ts.isIdentifier(n.expression))
    return ["import","js:new:"+n.expression.text,(n.arguments||[]).map(lower)];
  if (project && ts.isPrefixUnaryExpression(n) && n.operator===ts.SyntaxKind.MinusToken)
    return ["binary","-",["literal",0],lower(n.operand)];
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
    if (project && ts.isPropertyAccessExpression(n.expression) && !n.expression.questionDotToken) {
      const sequence=collection(n);
      if (sequence) return sequence;
    }
    const args = n.arguments.map(lower);
    if (ts.isIdentifier(n.expression)) return ["import","js:function:"+n.expression.text,args];
    if (ts.isPropertyAccessExpression(n.expression) && !n.expression.questionDotToken)
      return ["import","js:method:"+n.expression.name.text,[lower(n.expression.expression),...args]];
  }
  unsupported(n);
}
function block(n) {
  if (ts.isBlock(n)) return n.statements.flatMap(block);
  if (project && ts.isReturnStatement(n) && !n.expression) return [["return",["literal",null]]];
  if (project && ts.isForOfStatement(n) && !n.awaitModifier && ts.isVariableDeclarationList(n.initializer) && n.initializer.declarations.length===1){
    const it=n.initializer.declarations[0].name;
    if(ts.isIdentifier(it))return [["each",it.text,lower(n.expression),block(n.statement)]];
  }
  if (ts.isReturnStatement(n) && n.expression) return [["return",lower(n.expression)]];
  if (project && ts.isVariableStatement(n)) return n.declarationList.declarations.flatMap(d => {
    if (!d.initializer) unsupported(d);
    if (ts.isIdentifier(d.name)) return [["set",d.name.text,lower(d.initializer)]];
    const temp="@binding"+d.pos;
    return [["set",temp,lower(d.initializer)],...unpack(d.name,["local",temp])];
  });
  if (ts.isVariableStatement(n)) return n.declarationList.declarations.map(d => {
    if (!ts.isIdentifier(d.name) || !d.initializer) unsupported(d);
    return ["set",d.name.text,lower(d.initializer)];
  });
  if (ts.isIfStatement(n)) return [["if",lower(n.expression),block(n.thenStatement),n.elseStatement ? block(n.elseStatement):[]]];
  if (ts.isExpressionStatement(n)) {
    const e = n.expression;
    if (project && ts.isBinaryExpression(e) && ["=","+=","-=","*="].includes(e.operatorToken.getText())) {
      const op=e.operatorToken.getText();
      const prop=ts.isPropertyAccessExpression(e.left) && e.left.expression.kind===ts.SyntaxKind.ThisKeyword &&
        ts.isIdentifier(e.left.name) && !e.left.questionDotToken;
      if (prop || (ts.isIdentifier(e.left) && op!=="=")) {
        const value=op==="="?lower(e.right):["binary",op[0],lower(e.left),lower(e.right)];
        if (prop) return [["eval",["write","this",[["literal",e.left.name.text]],value]]];
        return [["set",e.left.text,value]];
      }
    }
    if (ts.isBinaryExpression(e) && e.operatorToken.kind===ts.SyntaxKind.EqualsToken && ts.isIdentifier(e.left))
      return [["set",e.left.text,lower(e.right)]];
    if(project && (ts.isPostfixUnaryExpression(e)||ts.isPrefixUnaryExpression(e)) &&
       [ts.SyntaxKind.PlusPlusToken,ts.SyntaxKind.MinusMinusToken].includes(e.operator)){
       const val=["binary",e.operator===ts.SyntaxKind.PlusPlusToken?"+":"-",lower(e.operand),["literal",1]];
       if(ts.isIdentifier(e.operand))return [["set",e.operand.text,val]];
       if(ts.isPropertyAccessExpression(e.operand)&&e.operand.expression.kind===ts.SyntaxKind.ThisKeyword)
          return [["eval",["write","this",[["literal",e.operand.name.text]],val]]];
    }
    if (ts.isCallExpression(e)) return [["eval",lower(e)]];
  }
  unsupported(n);
}

// Ambient DOM objects and imported SDKs must be supplied by a host.
function bindNames(p) {
  const names = new Set(["this", ...p.params]);
  function walk(x, collect, bound=new Set()) {
    if (!Array.isArray(x)) return;
    if (project && x[0]==="sequence" && x.length===6) {
      walk(x[2],collect,bound);
      walk(x[4],collect,new Set([...bound,...x[3]]));
      walk(x[5],collect,bound);
      return;
    }
    if (collect && x[0]==="set") names.add(x[1]);
    if (!collect && x.length===2 && x[0]==="local" && typeof x[1]==="string" && !names.has(x[1]) && !bound.has(x[1])) {
      x.splice(0,2,"import","js:global:"+x[1],[]);
      return;
    }
    for (const child of x) walk(child,collect,bound);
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
          if(project)p.receiver=receiver(n,span);
          const prelude=[];
          for (const a of n.parameters) {
            if (project && !a.dotDotDotToken && !a.initializer && !ts.isIdentifier(a.name)) {
              const key="@arg"+p.params.length;
              p.params.push(key);
              prelude.push(...unpack(a.name,["local",key]));
              continue;
            }
            if (!ts.isIdentifier(a.name) || a.initializer || a.dotDotDotToken) unsupported(a);
            p.params.push(a.name.text);
          }
          p.body = ts.isBlock(n.body) ? block(n.body) : [["return", lower(n.body)]];
          if (prelude.length) p.body.unshift(...prelude);
          bindNames(p);
        } catch (e) { delete p.body; p.hostReason = e.message; }
        if (!project || p.body?.length) out.procedures.push(p);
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
  if (!project) out.trees[path]=zlib.gzipSync(JSON.stringify(trees)).toString("base64");
}

for (const [path, data] of Object.entries(JSON.parse(fs.readFileSync(0,"utf8")))) {
  try { parse(path,new TextDecoder("utf8",{fatal:true,ignoreBOM:true}).decode(Buffer.from(data,"base64"))); }
  catch { out.errors.push({file:path,message:"UI parser limit or invalid encoding"}); }
}
process.stdout.write(JSON.stringify(out));
