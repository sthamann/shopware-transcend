"""What of a WordPress plugin a storefront request reaches, read without running it.

A WooCommerce extension as published is mostly not storefront code: its settings pages, notices,
dashboards, licence and update clients, bundled SDKs. In the host it runs as in a WordPress request on
the shop's storefront (`is_admin()` is false, there is no wp-admin), so only some of its code can run.
This module finds that code, statically and on the safe side (more rather than less):

- the PHP of each file: what is between `<?php` and `?>`, comments and inline HTML blanked, lines kept;
- every named function and method with its body, every class with its range;
- every hook registration (`add_action`, `add_filter`, a loader's `->add_action($hook, $object,
  'method')`, `register_activation_hook`) with its callback: a function, a method, a closure;
- from the main file's top level: the files it includes, the code they run, the hooks registered there;
  a hook the host fires (`carried`) adds its callback; a function, method or class named in reached code
  adds its body; until nothing is added. Code after `if ( ! is_admin() ) return;` and in
  `if ( is_admin() ) { ... }` is not reached.

What is called in reached code and defined neither by the extension, nor PHP, nor the runtime is what
the runtime lacks; a name the extension tests first (`function_exists`, `class_exists`, `is_callable`)
is an optional integration that is simply absent.
"""

import os
import re

_STR = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
_FN = re.compile(r"\bfunction\s+&?\s*([A-Za-z_]\w*)\s*\(")
_CLASS = re.compile(r"\b(?:abstract\s+|final\s+|readonly\s+)*(class|interface|trait|enum)\s+([A-Za-z_]\w*)")
_NAMESPACE = re.compile(r"^\s*namespace\s+([\w\\]+)\s*[;{]", re.M)
_CALL = re.compile(r"(?<![\w$>:\\])\\?([A-Za-z_]\w*)\s*\(")
_QCALL = re.compile(r"(?<![\w$>:])\\?((?:[A-Za-z_]\w*\\)+[A-Za-z_]\w*)\s*\(")
_METHOD = re.compile(r"(\$this\s*(?:->|\?->)|\b(?:self|static|parent)\s*::|\b([A-Z][\w\\]*)\s*::|->|\?->|::)\s*([A-Za-z_]\w*)\s*\(")
_CLASSREF = re.compile(r"\b(?:new|instanceof|extends|implements)\s+\\?([A-Za-z_][\w\\]*)|\\?\b([A-Z][\w\\]*)::|(?:implements|extends)\s+([\w\\ ,]+?)\s*\{")
_REGISTER = re.compile(r"(->\s*)?\b(add_action|add_filter|register_activation_hook)\s*\(")
_INCLUDE = re.compile(r"\b(?:require|include)(?:_once)?\b([^;]*);")
_GUARD = re.compile(r"\b(function_exists|class_exists|interface_exists|is_callable|method_exists)\s*\(\s*(?:\\?[\"']\\?([\w\\]+)|\\?([\w\\]+)::class)")
_KEYWORDS = {"if", "elseif", "while", "for", "foreach", "switch", "match", "return", "array", "list", "isset", "unset",
             "empty", "function", "fn", "echo", "print", "require", "require_once", "include", "include_once", "and", "or",
             "not", "new", "catch", "exit", "die", "declare", "use", "static", "self", "parent", "clone", "eval", "defined",
             "define", "instanceof", "yield", "throw", "global", "const", "case", "default", "else", "elseif", "do",
             "try", "finally", "goto", "namespace", "class", "interface", "trait", "enum", "public", "private",
             "protected", "abstract", "final", "readonly", "var", "int", "float", "string", "bool", "mixed", "void",
             "callable", "iterable", "object", "never", "null", "true", "false"}


def code(text):
    """The PHP of a file with everything else blanked: inline HTML, comments. Offsets and lines are kept."""
    out = []
    i, n, php = 0, len(text), False
    while i < n:
        if not php:
            j = text.find("<?", i)
            if j < 0:
                out.append(re.sub(r"[^\n]", " ", text[i:]))
                break
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            k = j + 5 if text.startswith("<?php", j) else j + 3 if text.startswith("<?=", j) else j + 2
            out.append(" " * (k - j))
            i, php = k, True
            continue
        c = text[i]
        if c in "'\"":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("?>", i):
            out.append("; ")
            i, php = i + 2, False
        elif text.startswith("//", i) or c == "#" and not text.startswith("#[", i):
            j = i
            while j < n and text[j] != "\n" and not text.startswith("?>", j):
                j += 1
            out.append(" " * (j - i))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            i = j
        elif text.startswith("<<<", i):
            m = re.match(r"<<<\s*['\"]?([A-Za-z_]\w*)['\"]?\n", text[i:])
            if not m:
                out.append(c)
                i += 1
                continue
            end = re.compile(r"\n[ \t]*" + m.group(1) + r"\b").search(text, i + m.end() - 1)
            j = end.end() if end else n
            out.append("''" + re.sub(r"[^\n]", " ", text[i + 2:j]))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def blank_strings(src):
    """The code with the content of its string literals blanked (a call named in a text is no call)."""
    return re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[0], src)


def block_end(bare, open_at):
    """The offset after the `}` that closes the `{` at open_at (strings blanked in bare)."""
    depth, i, n = 0, open_at, len(bare)
    while i < n:
        c = bare[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _enclosing_end(bare, at):
    depth, i, n = 0, at, len(bare)
    while i < n:
        c = bare[i]
        if c == "{":
            depth += 1
        elif c == "}":
            if depth == 0:
                return i
            depth -= 1
        i += 1
    return n


def _paren_end(bare, open_at):
    depth, i, n = 0, open_at, len(bare)
    while i < n:
        c = bare[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def args(src, bare, open_at):
    """The arguments of the call whose `(` is at open_at: [(text, start, end)] at the top level."""
    close = _paren_end(bare, open_at)
    out, depth, start = [], 0, open_at + 1
    for i in range(open_at + 1, close - 1):
        c = bare[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            out.append((src[start:i].strip(), start, i))
            start = i + 1
    if src[start:close - 1].strip():
        out.append((src[start:close - 1].strip(), start, close - 1))
    return out


def literal(text):
    m = re.match(r"^\s*" + _STR + r"\s*$", text or "", re.S)
    return (m.group(1) if m.group(1) is not None else m.group(2)) if m else None


def admin_ranges(bare):
    """What only runs in wp-admin: the block of `if ( is_admin() ) { ... }`, and what follows
    `if ( ! is_admin() ) return;` in its block."""
    out = []
    for m in re.finditer(r"\bif\s*\(\s*is_admin\s*\(\s*\)\s*\)\s*\{", bare):
        out.append((m.end(), block_end(bare, m.end() - 1) - 1))
    for m in re.finditer(r"\bif\s*\(\s*!\s*is_admin\s*\(\s*\)\s*\)\s*(?:\{\s*)?return\b[^;]*;\s*\}?", bare):
        out.append((m.end(), _enclosing_end(bare, m.end())))
    return out


def _blank(text, ranges, offset=0):
    chars = list(text)
    for a, b in ranges:
        a, b = max(0, a - offset), min(len(chars), b - offset)
        if a < b:
            chars[a:b] = re.sub(r"[^\n]", " ", text[a:b])
    return "".join(chars)


class Source:
    """One PHP file: its code, functions, classes, hook registrations, includes."""

    def __init__(self, path, text):
        self.path = path
        self.src = code(text)
        self.bare = blank_strings(self.src)
        self.admin = admin_ranges(self.bare)
        ns = _NAMESPACE.search(self.bare)
        self.namespace = ns.group(1) if ns else ""
        self.classes = []          # (name, kind, start, end)
        for m in _CLASS.finditer(self.bare):
            if re.search(r"(?:new|::)\s*$", self.bare[max(0, m.start() - 8):m.start()]):
                continue
            brace = self.bare.find("{", m.end())
            if brace < 0:
                continue
            self.classes.append((m.group(2), m.group(1), m.start(), block_end(self.bare, brace)))
        self.functions = []        # (name, class or None, start of body, end of body)
        for m in _FN.finditer(self.bare):
            close = _paren_end(self.bare, m.end() - 1)
            rest = re.match(r"\s*(?::\s*\??[\w\\|&?]+\s*)?([{;])", self.bare[close:])
            if not rest or rest.group(1) == ";":
                continue
            brace = close + rest.start(1)
            owner = next((c[0] for c in self.classes if c[2] <= m.start() < c[3]), None)
            self.functions.append((m.group(1), owner, brace, block_end(self.bare, brace)))
        self.registrations = []    # dicts
        for m in _REGISTER.finditer(self.bare):
            open_at = m.end() - 1
            a = args(self.src, self.bare, open_at)
            if m.group(2) == "register_activation_hook":
                if len(a) >= 2:
                    self.registrations.append({"hook": "activate", "kind": "activation", "at": m.start(),
                                               "callback": a[1], "priority": 10, "args": 1})
                continue
            if not a:
                continue
            hook = literal(a[0][0])
            if hook is None:
                continue
            if m.group(1) and len(a) >= 3 and re.match(r"^\$\w+$", a[1][0]) and a[1][0] != "$this" and literal(a[2][0]) is not None:
                # a loader: $this->loader->add_action( $hook, $component, 'method', $priority, $args )
                cb, rest = (a[1][0] + "|" + a[2][0], a[1][1], a[2][2]), a[3:]
            else:
                cb, rest = (a[1] if len(a) > 1 else ("", m.end(), m.end())), a[2:]
            self.registrations.append({"hook": hook, "kind": m.group(2)[4:], "at": m.start(), "callback": cb,
                                       "priority": _number(rest[0][0]) if rest else 10,
                                       "args": int(_number(rest[1][0])) if len(rest) > 1 else 1})
        self.includes = []         # (offset, suffix)
        for m in _INCLUDE.finditer(self.bare):
            strs = re.findall(_STR, self.src[m.start():m.end()])
            if strs:
                last = [x[0] or x[1] for x in strs][-1]
                if last.endswith(".php"):
                    self.includes.append((m.start(), last))
        self.guards = {(a or b).split("\\")[-1] for _, a, b in _GUARD.findall(self.src)}

    def line(self, at):
        return self.src.count("\n", 0, at) + 1

    def top_level(self):
        """Ranges of the file's code outside its classes and named functions."""
        cut = sorted([(f[2], f[3]) for f in self.functions if f[1] is None] + [(c[2], c[3]) for c in self.classes])
        out, at = [], 0
        for s, e in cut:
            if s < at:
                continue
            out.append((at, s))
            at = e
        out.append((at, len(self.bare)))
        return out


def _number(text):
    t = (text or "").strip()
    if "PHP_INT_MAX" in t:
        return 2 ** 31 - (1 if "-" in t else 0)
    if "PHP_INT_MIN" in t:
        return -2 ** 31
    m = re.match(r"^-?\d+$", t)
    return int(t) if m else 10


def callback(reg):
    """What a registration's callback names: ('function', name) | ('method', name) | ('closure', start, end) | None."""
    text, start, end = reg["callback"]
    if "|" in text and text.startswith("$"):
        return ("method", literal(text.split("|", 1)[1]))
    name = literal(text)
    if name is not None:
        return ("method", name.split("::")[-1]) if "::" in name else ("function", name.lstrip("\\"))
    m = re.match(r"^(?:array\s*\(|\[)(.*)(?:\)|\])$", text, re.S)
    if m:
        parts = [p.strip() for p in re.split(r",(?![^()\[\]]*[)\]])", m.group(1)) if p.strip()]
        if len(parts) == 2 and literal(parts[1]) is not None:
            return ("method", literal(parts[1]))
    if re.match(r"^(static\s+)?(function|fn)\b", text):
        return ("closure", start, end)
    return None


class Reach:
    """The code of the extension a storefront request reaches, from the main file and the hooks carried."""

    def __init__(self, files, main, carried):
        self.sources = {p: Source(p, files[p].decode("utf-8", "replace")) for p in sorted(files) if p.endswith(".php")}
        self.functions, self.methods, self.classes, self.owned = {}, {}, {}, {}
        for s in self.sources.values():
            for name, owner, b, e in s.functions:
                (self.methods if owner else self.functions).setdefault(name.lower(), []).append((s.path, b, e))
                if owner:
                    self.owned.setdefault((owner.lower(), name.lower()), []).append((s.path, b, e))
            for name, kind, b, e in s.classes:
                self.classes.setdefault(name.lower(), []).append((s.path, b, e))
        self.defined_functions = {n for n in self.functions}
        self.defined_classes = {n for n in self.classes}
        self.guards = set().union(*(s.guards for s in self.sources.values())) if self.sources else set()
        self.carried = carried
        self.units = set()      # (path, start, end)
        self.files = set()      # files whose top level runs
        self.roots = []         # registrations whose site is reached
        self._run(main)

    def _add(self, path, start, end, todo):
        key = (path, start, end)
        if key not in self.units:
            self.units.add(key)
            todo.append(key)

    def _file(self, path, todo):
        if path in self.files or path not in self.sources:
            return
        self.files.add(path)
        for s, e in self.sources[path].top_level():
            self._add(path, s, e, todo)

    def _run(self, main):
        todo = []
        self._file(main, todo)
        seen_regs = set()
        while todo:
            path, start, end = todo.pop()
            s = self.sources[path]
            # wp-admin code, and the callbacks of hooks the host does not fire, are not reached through this range
            skip = list(s.admin)
            for r in s.registrations:
                if start <= r["at"] < end and not self.carried(r["hook"]):
                    skip.append((r["callback"][1], r["callback"][2]))
            text = _blank(s.bare[start:end], skip, start)
            src = _blank(s.src[start:end], skip, start)
            for r in s.registrations:
                if start <= r["at"] < end and text[r["at"] - start:r["at"] - start + 1].strip():
                    rid = (path, r["at"])
                    if rid not in seen_regs:
                        seen_regs.add(rid)
                        self.roots.append((s, r))
                    if self.carried(r["hook"]):
                        self._callback(s, r, todo)
            for m in _CALL.finditer(text):
                for unit in self.functions.get(m.group(1).lower(), []):
                    self._add(*unit, todo)
            for m in _QCALL.finditer(text):
                for unit in self.functions.get(m.group(1).split("\\")[-1].lower(), []):
                    self._add(*unit, todo)
            owner = next((c[0] for c in s.classes if c[2] <= start < c[3]), None)
            for m in _METHOD.finditer(text):
                name = m.group(3).lower()
                cls = owner if m.group(1).startswith(("$this", "self", "static", "parent")) else m.group(2)
                units = self.owned.get(((cls or "").split("\\")[-1].lower(), name)) if cls else None
                for unit in units or self.methods.get(name, []):
                    self._add(*unit, todo)
            if re.search(r"\bnew\s+(self|static)\b", text):
                owner = next((c for c in s.classes if c[2] <= start < c[3]), None)
                if owner:
                    for unit in self.methods.get("__construct", []):
                        if unit[0] == path and owner[2] <= unit[1] < owner[3]:
                            self._add(*unit, todo)
            for m in _CLASSREF.finditer(text):
                names = [m.group(1) or m.group(2)] if (m.group(1) or m.group(2)) else re.split(r"\s*,\s*", m.group(3) or "")
                for name in names:
                    short = name.strip().split("\\")[-1].lower()
                    for p, b, e in self.classes.get(short, []):
                        self._file(p, todo)
                        for unit in self.methods.get("__construct", []):
                            if unit[0] == p and b <= unit[1] < e:
                                self._add(*unit, todo)
            # string callbacks: a literal that names a function, or a method of the extension
            for lit in re.findall(_STR, src):
                name = (lit[0] or lit[1]).split("::")[-1]
                if re.match(r"^[A-Za-z_]\w*$", name):
                    for unit in self.functions.get(name.lower(), []) + self.methods.get(name.lower(), []):
                        self._add(*unit, todo)
            for at, suffix in s.includes:
                if start <= at < end and text[at - start:at - start + 1].strip():
                    for p in self._resolve(path, suffix):
                        self._file(p, todo)

    def _callback(self, s, r, todo):
        cb = callback(r)
        if cb is None:
            return
        if cb[0] == "closure":
            self._add(s.path, cb[1], cb[2], todo)
        else:
            pool = self.functions if cb[0] == "function" else self.methods
            for unit in pool.get((cb[1] or "").lower(), []) + (self.methods.get((cb[1] or "").lower(), []) if cb[0] == "function" else []):
                self._add(*unit, todo)

    def _resolve(self, path, suffix):
        suffix = suffix.replace("\\", "/")
        here = os.path.dirname(path)
        direct = os.path.normpath(os.path.join(here, suffix.lstrip("/"))).replace(os.sep, "/")
        if direct in self.sources:
            return [direct]
        tail = suffix.lstrip("./")
        return [p for p in self.sources if p == tail or p.endswith("/" + tail)]

    def reached(self, path, at):
        src = self.sources.get(path)
        if src is None or any(a <= at < b for a, b in src.admin):
            return False
        return any(p == path and s <= at < e for p, s, e in self.units)

    def code(self):
        """(path, reached text) per unit."""
        for path, s, e in sorted(self.units):
            yield path, self.sources[path], s, e

    def stats(self):
        total = sum(len(s.functions) for s in self.sources.values())
        reached = {(p, b) for p, b, e in self.units for s in [self.sources[p]] for f in s.functions if f[2] == b}
        return {"files": len(self.sources), "filesRun": len(self.files), "functions": total, "functionsReached": len(reached)}
