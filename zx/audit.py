"""Security and correctness review of an extension: findings a reviewer can act on.

Read without running the extension, over its PHP and its storefront templates:

  sql      SQL built from request input: Doctrine DBAL, its query builder, WordPress's $wpdb
  code     input that reaches unserialize, eval, a shell, a function name or a file path
  output   input written into a response unescaped (reflected XSS), redirects to an address from the
           request (open redirect); `|raw` in storefront templates
  access   Admin API routes without an ACL; WordPress AJAX, admin-post and REST handlers that change
           data without a capability or nonce check

Input is what a request carries: `$_GET` and its siblings, a Symfony `Request` or `RequestDataBag`
parameter, a route placeholder (`/compare/{id}` gives `$id`), a WordPress REST request. It is followed
through assignments and `foreach` inside a function, and into the parameters of the extension's own
functions and methods it is passed to (summaries, to a fixed point). A sanitizer on the way ends it for
the sinks it protects: `(int)` and `intval` for all, `->quote()` and `$wpdb->prepare()` for SQL,
`esc_html` and `htmlspecialchars` for output, `basename` for paths, and so on.

What this does not see: values kept in properties (`$this->x`) and read in another method, callbacks
passed around as values, code generated at run time. A finding is a place to look at, with the line and
the reason; a reviewer decides. For a WooCommerce extension each finding also says whether a storefront
request reaches its code in TRANSCEND (zx/wpreach.py): code that only runs in wp-admin, in AJAX or REST
handlers is not carried into the shop.

The findings become Lean statements (`lean_section`): `zxSqlFindings = []` and its siblings, proved by
`rfl` when there is no finding, left open (`sorry`) when there is one.
"""
from __future__ import annotations

import functools
import hashlib
import re

from . import phpscan, wpreach

SEVERITIES = ("high", "medium", "low")
RULES = (
    ("sql", "SQL built from input"),
    ("code", "Code, commands and files from input"),
    ("output", "Unescaped output and redirects"),
    ("access", "Access control"),
)
SKIP_DIRS = ("vendor", "node_modules", "tests", "Tests", "test", "Test", "freemius", "build", "dist")

# -- input, sanitizers, sinks -----------------------------------------------
_REQUEST_TYPES = ("Request", "RequestDataBag", "QueryDataBag", "DataBag", "ParameterBag", "InputBag",
                  "WP_REST_Request")
_REQUEST_READ = ("get|all|getContent|toArray|getQueryString|getRequestUri|getUri|getPathInfo|query|request|"
                 "cookies|headers|files|get_param|get_params|get_json_params|get_body_params|get_query_params|"
                 "get_body|get_url_params|get_file_params")
_GLOBAL_INPUT = (r"\$_(?:GET|POST|REQUEST|COOKIE|FILES)\b|\$_SERVER\s*\[\s*['\"](?:QUERY_STRING|REQUEST_URI|PATH_INFO|"
                 r"PHP_SELF|HTTP_[A-Z_]+)['\"]|\bget_query_var\s*\(|\bfilter_input\s*\(")
_GETS_REQUEST = re.compile(r"(\$\w+)\s*=\s*\$[\w>\s-]*->\s*(?:getCurrentRequest|getMainRequest|getMasterRequest|getRequest)\s*\(")

_CLEAN_ALL = ("intval", "floatval", "boolval", "absint", "count", "sizeof", "strlen", "mb_strlen", "isset", "empty",
              "is_numeric", "is_int", "is_string", "is_array", "in_array", "array_key_exists", "md5", "sha1", "hash",
              "crc32", "number_format", "round", "floor", "ceil", "abs", "min", "max", "strtotime", "checkdate",
              "Uuid::fromHexToBytes", "Uuid::randomHex", "Uuid::isValid", "wp_verify_nonce", "wc_format_decimal",
              "array_fill", "wp_hash", "password_hash", "bin2hex", "base64_encode", "->getId", "->search", "->searchIds",
              "->aggregate", "->render", "->renderView", "->renderStorefront", "->getPathname", "->getRealPath")
_CLEAN = {
    "sql": ("esc_sql", "->quote", "->quoteIdentifier", "->quoteSingleIdentifier", "sanitize_key", "sanitize_sql_orderby",
            "->prepare", "EntityDefinitionQueryHelper::escape", "sanitize_title", "wc_get_product_id_by_sku"),
    "output": ("htmlspecialchars", "htmlentities", "esc_html", "esc_attr", "esc_url", "esc_js", "esc_textarea",
               "esc_html__", "esc_attr__", "esc_html_e", "esc_attr_e", "wp_kses", "wp_kses_post", "wp_kses_data",
               "strip_tags", "wp_strip_all_tags", "sanitize_text_field", "sanitize_textarea_field", "sanitize_email",
               "sanitize_title", "sanitize_key", "urlencode", "rawurlencode", "http_build_query", "json_encode",
               "wp_json_encode", "esc_url_raw"),
    "code": ("escapeshellarg", "escapeshellcmd", "basename", "sanitize_file_name", "sanitize_key"),
    "redirect": ("wp_validate_redirect", "->generate", "->generateUrl", "admin_url", "home_url"),
}
_CLEAN["file"] = _CLEAN["code"]
_CAST = re.compile(r"\(\s*(?:int|integer|float|double|bool|boolean)\s*\)\s*(?:\$\w+(?:\s*(?:->|\?->)\s*\w+(?:\s*\([^()]*\))?|\s*\[[^\]]*\])*|[\w:\\]+\s*\([^()]*\))")
_MAP_CLEAN = re.compile(r"\barray_map\s*\(\s*['\"](?:intval|absint|floatval|esc_sql|sanitize_key)['\"]")

_SINKS = (
    # kind, regex on code without string contents, arguments to check (None: the statement)
    ("sql", re.compile(r"->\s*(?:executeStatement|executeQuery|executeUpdate|fetchAllAssociative|fetchAllAssociativeIndexed|"
                       r"fetchAssociative|fetchOne|fetchFirstColumn|fetchAllKeyValue|fetchAllNumeric|fetchNumeric|"
                       r"iterateAssociative|iterateNumeric|fetchAll|fetchColumn|fetchAssoc)\s*\("), (0,)),
    ("sql", re.compile(r"\$(?:this\s*->\s*)?(?:connection|conn|db|dbal|database|wpdb)\s*->\s*(?:query|exec|prepare|"
                       r"get_results|get_row|get_var|get_col)\s*\("), (0,)),
    ("sql", re.compile(r"->\s*(?:where|andWhere|orWhere|having|andHaving|orHaving|orderBy|addOrderBy|groupBy|addGroupBy)\s*\("), (0,)),
    ("code", re.compile(r"(?<![\w>:$\\])(?:unserialize|maybe_unserialize|eval|assert|create_function|system|exec|shell_exec|"
                        r"passthru|popen|proc_open|pcntl_exec|call_user_func|call_user_func_array)\s*\("), (0,)),
    ("file", re.compile(r"(?<![\w>:$\\])(?:file_get_contents|file_put_contents|fopen|readfile|unlink|copy|rename|file|"
                        r"fpassthru|move_uploaded_file|simplexml_load_file|parse_ini_file|include|include_once|require|"
                        r"require_once)\s*\("), (0,)),
    ("output", re.compile(r"(?<![\w>:$\\])(?:echo|print)\b(?!\s*\()"), None),
    ("output", re.compile(r"(?<![\w>:$\\])(?:print|printf|wp_die|die|exit)\s*\("), (0,)),
    ("output", re.compile(r"\bnew\s+\\?(?:Symfony\\Component\\HttpFoundation\\)?Response\s*\("), (0,)),
    ("output", re.compile(r"->\s*setContent\s*\("), (0,)),
    ("redirect", re.compile(r"\bnew\s+\\?(?:[\w\\]*\\)?RedirectResponse\s*\("), (0,)),
    ("redirect", re.compile(r"(?<![\w>:$\\])wp_redirect\s*\("), (0,)),
    ("redirect", re.compile(r"\$this\s*->\s*redirect\s*\("), (0,)),
)

_TEXT = {
    "sql": ("high", "sql", "SQL is built from request input",
            "Text from the request becomes part of an SQL statement. Whoever sends the request can change the "
            "statement: read other tables, change or delete rows.",
            "Pass the value as a parameter (`executeStatement($sql, ['id' => $id])`, `$wpdb->prepare()`), or cast "
            "it (`(int)`, `Uuid::fromHexToBytes`) before it reaches the statement."),
    "code": ("high", "code", "Request input reaches code execution",
             "Text from the request reaches unserialize, eval, a shell command or a function name. That can run "
             "code of the sender's choice on the server.",
             "Do not pass request input there. Use `json_decode` instead of `unserialize`, a fixed list of allowed "
             "values instead of a function name, `escapeshellarg` for a command argument."),
    "file": ("high", "code", "A file path or URL comes from the request",
             "Text from the request decides which file is read or written, or which address is fetched. That can "
             "read files outside the plugin (`../../.env`) or make the server call internal addresses.",
             "Take only a file name (`basename`) from a fixed folder, or look the path up in a list of allowed "
             "values."),
    "output": ("high", "output", "Request input is written into the page unescaped",
               "Text from the request goes into the HTML answer as it is. A link with a script in it runs that "
               "script in the visitor's browser (reflected XSS), with the visitor's session.",
               "Escape it for HTML (`htmlspecialchars`, `esc_html`, Twig's default escaping), or answer with "
               "`JsonResponse`."),
    "redirect": ("medium", "output", "Redirect to an address from the request",
                 "The request decides where the visitor is sent next. A link to the shop can forward to a "
                 "phishing page (open redirect).",
                 "Redirect to a route of the shop (`redirectToRoute`), or check the address against the shop's "
                 "own host (`wp_validate_redirect`)."),
}


# -- reading PHP -------------------------------------------------------------
_HEREDOC = re.compile(r"<<<[ \t]*(['\"]?)([A-Za-z_]\w*)\1[ \t]*\r?\n(.*?)\r?\n([ \t]*)\2\b", re.S)


def _heredocs(text):
    """Heredocs and nowdocs as quoted strings of the same length: offsets and lines stay."""
    def repl(m):
        q = "'" if m.group(1) == "'" else '"'
        body = m.group(3).replace(q, "'" if q == '"' else '"')
        head = m.group(0)[:m.start(3) - m.start()]
        tail = m.group(0)[m.end(3) - m.start():]
        return q + re.sub(r"[^\n]", " ", head[1:]) + body + re.sub(r"[^\n]", " ", tail[:-1]) + q
    return _HEREDOC.sub(repl, text)


def _statement_end(bare, at):
    depth, i, n = 0, at, len(bare)
    while i < n:
        c = bare[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return i
        elif c == ";" and depth == 0:
            return i
        i += 1
    return n


def _vars(expr):
    """Variables an expression uses, in code and inside double-quoted strings; not in single quotes."""
    out, i, n = set(), 0, len(expr)
    while i < n:
        c = expr[i]
        if c == "'":
            j = i + 1
            while j < n and expr[j] != "'":
                j += 2 if expr[j] == "\\" else 1
            i = j + 1
        elif c == '"':
            j = i + 1
            while j < n and expr[j] != '"':
                j += 2 if expr[j] == "\\" else 1
            out |= set(re.findall(r"\$(\w+)", expr[i:j]))
            i = j + 1
        elif c == "$":
            m = re.match(r"\$(\w+)", expr[i:])
            if m:
                out.add(m.group(1))
                i += len(m.group(0))
            else:
                i += 1
        else:
            i += 1
    out.discard("this")
    return out


def _pattern(name):
    pat = re.escape(name.replace("->", "\0").replace("::", "\1"))
    pat = pat.replace("\0", r"\s*->\s*").replace("\1", r"\s*::\s*")
    return re.compile((r"(?<![\w$])" if name[0].isalpha() else "") + pat + r"\s*\(")


_PATTERNS = {}
_RECEIVER = re.compile(r"\$\w+(?:\s*(?:->|\?->)\s*\w+(?:\s*\([^()]*\))?|\s*\[[^\]]*\])*\s*$")
_TYPED_GET = re.compile(r"\$\w+(?:\s*->\s*\w+)*\s*->\s*(?:getInt|getBoolean|getDigits|getAlpha|getAlnum|getEnum)\s*\(")


def _blank_range(e, bare, a, b):
    pad = " " * (b - a)
    return e[:a] + pad + e[b:], bare[:a] + pad + bare[b:]


@functools.lru_cache(maxsize=200000)
def _clean(expr, kind):
    """The expression with its sanitized parts blanked."""
    names = _CLEAN_ALL + _CLEAN.get(kind, ())
    e = _MAP_CLEAN.sub(lambda m: "intval(", expr)
    if kind == "redirect":
        e = _REFERER.sub(lambda m: " " * len(m.group(0)), e)
    e = _CAST.sub(lambda m: " " * len(m.group(0)), e)
    bare = wpreach.blank_strings(e)
    # $request->query->getInt('page'), getBoolean, ...: typed, the whole chain is clean
    for m in reversed(list(_TYPED_GET.finditer(bare))):
        end = wpreach._paren_end(bare, m.end() - 1)
        e, bare = _blank_range(e, bare, m.start(), end)
    # match ($x) { 'a' => 'col_a', default => throw ... }: every arm a literal, so the result is one of them
    for m in reversed(list(re.finditer(r"\bmatch\s*\(", bare))):
        close = wpreach._paren_end(bare, m.end() - 1)
        brace = bare.find("{", close)
        if brace < 0 or bare[close:brace].strip():
            continue
        end = wpreach.block_end(bare, brace)
        arms = [a for a in re.split(r",", e[brace + 1:end - 1]) if a.strip()]
        values = [a.split("=>", 1)[1].strip() if "=>" in a else "" for a in arms]
        if values and all(re.match(r"^(?:'[^']*'|\"[^\"$]*\"|-?\d[\d.]*|true|false|null|[A-Z_][\w\\]*(?:::[A-Z_]\w*)?|throw\b.*)$", v, re.S)
                          for v in values):
            e, bare = _blank_range(e, bare, m.start(), end)
    for name in names:
        if name.split("::")[-1].lstrip("->") not in bare:
            continue
        if name not in _PATTERNS:
            _PATTERNS[name] = _pattern(name)
        for m in reversed(list(_PATTERNS[name].finditer(bare))):
            end = wpreach._paren_end(bare, m.end() - 1)
            start = m.start()
            if name.startswith("->"):         # $file->getPathname(): the receiver goes with it
                recv = _RECEIVER.search(bare[:start])
                start = recv.start() if recv else start
            e, bare = _blank_range(e, bare, start, end)
    return e


class Unit:
    """A function or method, or the top level of a file."""

    def __init__(self, f, name, owner, start, end, params=(), header=""):
        self.file, self.name, self.owner, self.start, self.end = f, name, owner, start, end
        self.params = list(params)            # [(type, name)]
        self.header = header                  # attributes and doc block before it
        self.src, self.bare = f.src[start:end], f.bare[start:end]
        self.assigns = []                     # (target, expr)
        for m in re.finditer(r"(?<![\w$>])\$(\w+)\s*(?:\[[^\]\n;]*\]\s*)*(\.=|\?\?=|=)(?![=>])", self.bare):
            stop = _statement_end(self.bare, m.end())
            self.assigns.append((m.group(1), self.src[m.end():stop]))
        for m in re.finditer(r"\bforeach\s*\(", self.bare):
            close = wpreach._paren_end(self.bare, m.end() - 1)
            inner_bare = self.bare[m.end():close - 1]
            cut = re.search(r"\bas\b", inner_bare)
            if cut:
                expr = self.src[m.end():m.end() + cut.start()]
                for v in re.findall(r"\$(\w+)", inner_bare[cut.end():]):
                    self.assigns.append((v, expr))
        # preg_match($re, $subject, $m) and parse_str($s, $out) fill their last argument from the subject
        for m in re.finditer(r"(?<![\w>:$])(?:preg_match(?:_all)?|parse_str|sscanf)\s*\(", self.bare):
            a = wpreach.args(self.src, self.bare, m.end() - 1)
            name = self.bare[m.start():m.end()].split("(")[0].strip()
            subject, out = (a[0], a[1]) if name == "parse_str" and len(a) > 1 else (a[1], a[2]) if len(a) > 2 else (None, None)
            if out and re.match(r"^&?\$(\w+)$", out[0].strip()):
                self.assigns.append((out[0].strip().lstrip("&$"), subject[0]))
        reqvars = {n for t, n in self.params if t.split("\\")[-1] in _REQUEST_TYPES}
        reqvars |= {m.group(1)[1:] for m in _GETS_REQUEST.finditer(self.src)}
        self.input = re.compile(_GLOBAL_INPUT + ("|\\$(?:%s)\\s*(?:->\\s*(?:%s)\\b|\\[)" % ("|".join(sorted(reqvars)), _REQUEST_READ)
                                                 if reqvars else ""))
        # the request handed on whole, to a function of the extension that hands its data back
        self.whole = re.compile(r"\$(?:%s)\b(?!\s*(?:->|\?->|\[))" % "|".join(sorted(reqvars))) if reqvars else None
        self.route_params = set()
        for path in re.findall(r"Route\(\s*(?:path\s*:\s*)?['\"]([^'\"]+)['\"]", header):
            self.route_params |= set(re.findall(r"\{(\w+)", path))
        self.route_params &= {n for t, n in self.params if t.split("\\")[-1].lower() not in ("int", "float", "bool")}

        # if (!in_array($x, [...], true)) { throw ... }: after such a check $x is one of the allowed values
        self.guarded = set()
        for m in _GUARD.finditer(self.bare):
            close = wpreach._paren_end(self.bare, m.end() - 1)
            a = wpreach.args(self.src, self.bare, m.end() - 1)
            pick = 1 if m.group(1).lower() == "preg_match" else 0
            if len(a) <= pick:
                continue
            rest = self.bare[close:close + 200]
            cond_end = re.match(r"\s*\)\s*(?:\{\s*)?(?:throw|return|continue|break|exit|die|wp_die)\b", rest)
            if cond_end:
                self.guarded |= _vars(a[pick][0]) if pick or m.group(1).lower() != "array_key_exists" else _vars(a[0][0])
        self.passes = None                    # set by php_review: own function name -> kinds it hands input on for
        self.reads = None                     # set by php_review: own functions that build their result from a request passed in

    def ref(self):
        return "%s%s" % (self.owner + "::" if self.owner else "", self.name)

    def dirty(self, expr, tainted, kind, seeded_input=True):
        if self.passes:
            bare = wpreach.blank_strings(expr)
            for m in reversed(list(re.finditer(r"(?<![\w$])([A-Za-z_]\w*)\s*\(", bare))):
                got = self.passes.get(m.group(1).lower())
                if got is not None and kind not in got:
                    end = wpreach._paren_end(bare, m.end() - 1)
                    start = m.start()
                    if re.search(r"(?:->|\?->|::)\s*$", bare[:start]):
                        recv = _RECEIVER.search(re.sub(r"(?:->|\?->|::)\s*$", "", bare[:start]))
                        if recv:
                            root = re.match(r"\$(\w+)", recv.group(0)).group(1)
                            # a getter of the input itself ($request->headers->get()) is not the own method `get`
                            if root in tainted or self.input.search(expr[recv.start():m.end()]):
                                continue
                            start = recv.start()
                    expr, bare = _blank_range(expr, bare, start, end)
        e = self.values(_clean(self.formats(expr), kind), tainted, kind)
        if seeded_input and self.input.pattern and self.input.search(e):
            return True
        if seeded_input and self.whole is not None and self.reads:
            for m in self.whole.finditer(e):
                depth, i = 0, m.start() - 1
                while i >= 0:
                    if e[i] == ")":
                        depth += 1
                    elif e[i] == "(":
                        if depth == 0:
                            break
                        depth -= 1
                    i -= 1
                call = re.search(r"(\w+)\s*$", e[:max(i, 0)])
                if i >= 0 and call and call.group(1).lower() in self.reads:
                    return True
        return bool(_vars(e) & tainted)

    def formats(self, e):
        """sprintf('... %d ...', $x): an argument printed as a number is a number."""
        bare = wpreach.blank_strings(e)
        for m in reversed(list(re.finditer(r"(?<![\w$>:])\\?(?:sprintf|vsprintf)\s*\(", bare))):
            a = wpreach.args(e, bare, m.end() - 1)
            if len(a) < 2:
                continue
            fmt = wpreach.literal(a[0][0])
            if fmt is None and re.match(r"^\$\w+$", a[0][0]):
                found = [x for t, x in self.assigns if t == a[0][0][1:]]
                fmt = wpreach.literal(found[0].strip()) if len(found) == 1 else None
            if fmt is None:
                continue
            specs = re.findall(r"%(?:\d+\$)?[-+ 0']*\d*(?:\.\d+)?([bcdeEfFgGosuxX%])", fmt)
            specs = [x for x in specs if x != "%"]
            for i, (text, start, end) in enumerate(a[1:]):
                if i < len(specs) and specs[i] in "bcdeEfFgGuxXo":
                    e, bare = _blank_range(e, bare, start, end)
        return e

    def values(self, e, tainted, kind):
        """Blank the arguments of calls whose result is not the value passed in: a service or API call
        (`$repo->search($criteria)`, `$api->getTransaction($id)`) answers with its own data. Values pass
        through string and array functions, getters of the input itself and the extension's own functions
        that hand a parameter back."""
        bare = wpreach.blank_strings(e)
        for m in reversed(list(re.finditer(r"(?<![\w$])([A-Za-z_]\w*)\s*\(", bare))):
            name = m.group(1)
            low = name.lower()
            before = bare[max(0, m.start() - 160):m.start()]
            if re.search(r"\b(?:function|fn|new|array|list|isset|empty|if|elseif|while|for|foreach|switch|match|return|echo|print)\s*$", before) \
                    or low in ("array", "list", "isset", "empty"):
                continue
            method = re.search(r"(\$\w+(?:\s*(?:->|\?->)\s*\w+(?:\s*\([^()]*\))?|\s*\[[^\]]*\])*)\s*(?:->|\?->)\s*$", before)
            if method:
                root = re.match(r"\$(\w+)", method.group(1)).group(1)
                if root in tainted or (self.input.pattern and self.input.search(e[m.start() - len(before) + method.start():m.end()])):
                    continue
            elif re.search(r"::\s*$", before):
                pass
            elif low in _PASS:
                continue
            if method and low in _PASS_METHODS:
                continue
            own = self.passes.get(low) if self.passes else None
            if own is not None and kind in own:
                end = wpreach._paren_end(bare, m.end() - 1)
                used = _vars(e[m.end():end - 1]) & tainted
                # a lookup by id (getPaymentByTransactionId($transactionId)) answers with the shop's or the
                # provider's data: what it returns is not the id that went in
                if not (kind in _OBJECT_KINDS and used and all(_ID_NAME.search(v) for v in used)):
                    continue
            end = wpreach._paren_end(bare, m.end() - 1)
            if end - m.end() > 1:
                e, bare = _blank_range(e, bare, m.end(), end - 1)
        return e

    def taint(self, seeds, kind, with_input=True):
        tainted = set(seeds)
        for _ in range(4):
            before = len(tainted)
            for target, expr in self.assigns:
                if target not in tainted and target not in self.guarded and target != "this" \
                        and self.dirty(expr, tainted, kind, with_input):
                    tainted.add(target)
            if len(tainted) == before:
                break
        return tainted - self.guarded

    def returns(self, tainted, kind, seeded_input=False):
        """Does a return statement hand out something tainted?"""
        for m in re.finditer(r"\breturn\b", self.bare):
            stop = _statement_end(self.bare, m.end())
            if self.dirty(self.src[m.end():stop], tainted, kind, seeded_input):
                return True
        return False


_PASS = set("""trim ltrim rtrim chop sprintf vsprintf implode join explode str_replace str_ireplace substr mb_substr
strtolower strtoupper mb_strtolower mb_strtoupper ucfirst lcfirst ucwords urldecode rawurldecode base64_decode json_decode
stripslashes stripcslashes wp_unslash html_entity_decode htmlspecialchars_decode preg_replace preg_replace_callback str_pad
strrev array_merge array_merge_recursive array_values array_keys array_map array_filter array_slice array_splice
array_combine array_column array_unique array_reverse array_pad array_replace current reset end next prev key array_shift
array_pop compact strval print_r var_export serialize maybe_serialize wc_clean addslashes addcslashes strtr str_repeat
substr_replace mb_convert_case wordwrap str_split mb_str_split parse_url parse_str pathinfo dirname nl2br
sanitize_text_field sanitize_textarea_field sanitize_email sanitize_title esc_url_raw""".split())
# query builder expressions put their arguments into the SQL as they are
_PASS_METHODS = {"or", "and", "orx", "andx", "eq", "neq", "lt", "lte", "gt", "gte", "like", "notlike", "in", "notin",
                 "isnull", "isnotnull", "comparison", "literal", "add", "addmultiple", "with"}
_REFERER = re.compile(r"\$\w+\s*->\s*headers\s*->\s*get\s*\(\s*['\"]referer['\"]\s*\)", re.I)


_GUARD = re.compile(r"\bif\s*\(\s*!\s*\\?(in_array|array_key_exists|isset|Uuid::isValid|preg_match|ctype_\w+|is_numeric|"
                    r"str_starts_with|filter_var|validate_file)\s*\(")


class PhpFile:
    def __init__(self, path, text):
        self.path, self.text = path, text
        self.src = wpreach.code(_heredocs(text))
        self.bare = wpreach.blank_strings(self.src)
        self.units, covered = [], []
        classes = []
        self.props = {}                       # (class, property) -> declared type
        for m in re.finditer(r"\b(?:abstract\s+|final\s+|readonly\s+)*(?:class|trait|interface|enum)\s+([A-Za-z_]\w*)", self.bare):
            brace = self.bare.find("{", m.end())
            if brace > 0 and not re.search(r"(?:new|::)\s*$", self.bare[max(0, m.start() - 8):m.start()]):
                classes.append((m.group(1), m.start(), wpreach.block_end(self.bare, brace)))
        for m in re.finditer(r"\b(?:public|protected|private)\s+(?:readonly\s+)?\??([A-Za-z_][\w\\]*)\s+\$(\w+)", self.bare):
            owner = next((c[0] for c in classes if c[1] <= m.start() < c[2]), None)
            if owner:
                self.props[(owner, m.group(2))] = m.group(1)
        for m in re.finditer(r"\bfunction\s+&?\s*([A-Za-z_]\w*)\s*\(", self.bare):
            close = wpreach._paren_end(self.bare, m.end() - 1)
            rest = re.match(r"\s*(?::\s*\??[\w\\|&?]+\s*)?([{;])", self.bare[close:])
            if not rest or rest.group(1) == ";":
                continue
            brace = close + rest.start(1)
            end = wpreach.block_end(self.bare, brace)
            owner = next((c[0] for c in classes if c[1] <= m.start() < c[2]), None)
            params = []
            for p in wpreach.args(self.src, self.bare, m.end() - 1):
                pm = re.match(r"^(?:#\[.*?\]\s*)?(?:(?:public|private|protected|readonly)\s+)*(\??[\w\\|]+\s+)?&?(?:\.\.\.)?\$(\w+)", p[0], re.S)
                if pm:
                    params.append(((pm.group(1) or "").strip().lstrip("?"), pm.group(2)))
            prev = max(self.bare.rfind(";", 0, m.start()), self.bare.rfind("}", 0, m.start()), self.bare.rfind("{", 0, m.start()))
            self.units.append(Unit(self, m.group(1), owner, brace, end, params, self.text[prev + 1:m.start()]))
            covered.append((m.start(), end))
        at, top = 0, []
        for s, e in sorted(covered):
            if s >= at:
                top.append((at, s))
                at = e
        top.append((at, len(self.src)))
        for s, e in top:
            if self.bare[s:e].strip():
                self.units.append(Unit(self, "(file)", None, s, e))

    def line(self, at):
        return self.text.count("\n", 0, at) + 1

    def code_line(self, at):
        """The statement at `at`, up to its `;` and at most six lines, dedented."""
        ln = self.line(at)
        lines = self.text.split("\n")
        if ln - 1 >= len(lines):
            return ""
        out = []
        for line in lines[ln - 1:ln + 5]:
            out.append(line.rstrip())
            if re.search(r"[;{]\s*(?://.*)?$", line):
                break
        pad = min(len(x) - len(x.lstrip()) for x in out if x.strip())
        return "\n".join(x[pad:][:220] for x in out)


_OBJECT_KINDS = ("output", "redirect", "file")
_ID_NAME = re.compile(r"(?i)(?:id|ids|number|token|uuid|hash)$")


def _carries(text, kind):
    """Does an argument carry its input into the callee? A value object built at the call
    (`new GeneratedImage(b64Json: $b64)`) is read field by field there, which the review does not follow."""
    return not (kind in _OBJECT_KINDS and re.match(r"\s*new\b", text))


def _sinks(unit):
    """-> [(kind, offset in file, [argument text])] of the unit."""
    out = []
    for kind, rx, which in _SINKS:
        for m in rx.finditer(unit.bare):
            at = unit.start + m.start()
            if which is None:
                stop = _statement_end(unit.bare, m.end())
                out.append((kind, at, [unit.src[m.end():stop]]))
                continue
            a = wpreach.args(unit.src, unit.bare, m.end() - 1)
            texts = [a[i][0] for i in which if i < len(a)]
            if kind == "file" and len(a) > 1 and re.search(r"(?:copy|rename)\s*\($", unit.bare[:m.end()]):
                texts.append(a[1][0])
            if kind == "output" and len(a) > 2 and re.search(r"Content-Type['\"]\s*=>\s*['\"](?!text/html)", a[2][0]):
                continue
            if kind == "output" and "Response" in m.group(0) and re.search(
                    r"headers\s*->\s*set\s*\(\s*['\"]Content-(?:Type|Disposition)['\"]", unit.src[m.end():m.end() + 1200]):
                continue
            if kind == "code" and re.match(r"(?:unserialize|maybe_unserialize)", unit.bare[m.start():]) and len(a) > 1 \
                    and re.search(r"allowed_classes['\"]?\s*=>\s*false", a[1][0]):
                continue
            if texts:
                out.append((kind, at, texts))
    return out


def _calls(unit, by_name):
    """-> [(callee units, offset, [argument text])] for calls of the extension's own functions and methods.
    `$this->m()` and `self::m()` are the unit's own class; `$x->m()` a method of another class whose name
    is rare enough to say which; `m()` a function."""
    out = []
    for m in re.finditer(r"(?<![\w$])([A-Za-z_]\w*)\s*\(", unit.bare):
        name = m.group(1).lower()
        if name not in by_name or name.startswith("__") \
                or re.search(r"\bfunction\s+&?\s*$", unit.bare[max(0, m.start() - 12):m.start()]):
            continue
        before = unit.bare[max(0, m.start() - 60):m.start()]
        if re.search(r"(?:\$this\s*(?:->|\?->)|\b(?:self|static|parent)\s*::)\s*$", before):
            callees = [c for c in by_name[name] if c.owner and c.owner == unit.owner]
        elif re.search(r"(?:->|\?->)\s*$", before):
            # the receiver's type: a typed property ($this->repo->m()) or a typed parameter ($repo->m())
            prop = re.search(r"\$this\s*->\s*(\w+)\s*(?:->|\?->)\s*$", before)
            var = re.search(r"\$(\w+)\s*(?:->|\?->)\s*$", before)
            typ = unit.file.props.get((unit.owner, prop.group(1))) if prop else \
                dict((n, t) for t, n in unit.params).get(var.group(1)) if var else None
            typ = typ.split("\\")[-1] if typ else None
            others = [c for c in by_name[name] if c.owner and c.owner != unit.owner]
            if typ and any(c.owner == typ for c in others):
                callees = [c for c in others if c.owner == typ]
            else:
                callees = others if len(others) == 1 and not typ else []
        elif re.search(r"::\s*$", before):
            cls = re.search(r"([A-Za-z_]\w*)\s*::\s*$", before)
            callees = [c for c in by_name[name] if c.owner and cls and c.owner == cls.group(1)]
        else:
            callees = [c for c in by_name[name] if not c.owner]
        if callees:
            out.append((callees, unit.start + m.start(), [a[0] for a in wpreach.args(unit.src, unit.bare, m.end() - 1)]))
    return out


# -- the analysis ------------------------------------------------------------
def _skipped(path):
    parts = path.split("/")
    return any(p in SKIP_DIRS for p in parts[:-1]) or path.endswith((".min.js", ".phar"))


def _fid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


def _finding(kind, f, at, via=(), detail=None):
    sev, rule, title, why, fix = _TEXT[kind]
    out = {"id": _fid(kind, f.path, f.line(at)), "rule": rule, "kind": kind, "severity": sev, "title": title,
           "file": f.path, "line": f.line(at), "code": f.code_line(at), "why": why, "fix": fix, "via": list(via)}
    if detail:
        out["detail"] = detail
    return out


def php_review(php_files, reach=None):
    """-> (findings, stats) for {path: text} of PHP files."""
    files = [PhpFile(p, t) for p, t in sorted(php_files.items())]
    units = [u for f in files for u in f.units]
    by_name = {}
    for u in units:
        if u.name != "(file)":
            by_name.setdefault(u.name.lower(), []).append(u)
    kinds = ("sql", "code", "file", "output", "redirect")

    # which own functions hand a parameter back out, per kind of sink: a validator that returns null for a bad
    # value does not, `h($s)` around htmlspecialchars does not for output
    passes = {}
    for u in units:
        u.passes = passes
    for _ in range(3):
        now = {}
        for name, us in by_name.items():
            now[name] = {k for k in kinds for u in us
                         if not re.search(r"\breturn\b", u.bare) or u.returns(u.taint({p for _, p in u.params}, k, with_input=False), k)}
        if now == passes:
            break
        passes.clear()
        passes.update(now)

    # FinishUrls::fromRequest($request): returns what it read from the request it was given
    reads = set()
    for u in units:
        u.reads = reads
    for name, us in by_name.items():
        if any(u.whole is not None and any(t.split("\\")[-1] in _REQUEST_TYPES for t, _ in u.params)
               and u.returns(set(), "redirect", True) for u in us):
            reads.add(name)

    # summaries: which parameter of which function reaches which sink, to a fixed point
    summary = {}       # id(unit) -> {(param index, kind): (sink file, sink offset, via)}
    for _ in range(4):
        changed = False
        for u in units:
            if not u.params:
                continue
            got = summary.setdefault(id(u), {})
            for i, (ptype, pname) in enumerate(u.params):
                if ptype.split("\\")[-1].lower() in ("int", "float", "bool", "callable") or pname == "this":
                    continue
                for kind in kinds:
                    if (i, kind) in got:
                        continue
                    tainted = u.taint({pname}, kind, with_input=False)
                    hit = None
                    for k, at, texts in _sinks(u):
                        if k == kind and any(u.dirty(t, tainted, kind, False) for t in texts):
                            hit = (u.file, at, ())
                            break
                    if hit is None:
                        for callees, at, texts in _calls(u, by_name):
                            for callee in callees:
                                for (j, k2), deeper in summary.get(id(callee), {}).items():
                                    if k2 == kind and j < len(texts) and _carries(texts[j], kind) and u.dirty(texts[j], tainted, kind, False):
                                        hit = (deeper[0], deeper[1], ("%s:%d %s()" % (u.file.path, u.file.line(at), callee.ref()),) + deeper[2])
                                        break
                                if hit:
                                    break
                            if hit:
                                break
                    if hit:
                        got[(i, kind)] = hit
                        changed = True
        if not changed:
            break

    findings, seen = [], set()
    stats = {"phpFiles": len(files), "functions": sum(1 for u in units if u.name != "(file)"), "sqlCalls": 0,
             "sqlDynamic": 0, "sinks": 0}
    for u in units:
        seeds = set(u.route_params)
        tainted_by = {k: u.taint(seeds, k) for k in kinds}
        for kind, at, texts in _sinks(u):
            stats["sinks"] += 1
            if kind == "sql":
                stats["sqlCalls"] += 1
                if any(_vars(t) or re.search(r"\.\s*\$|\$\w", t) for t in texts):
                    stats["sqlDynamic"] += 1
            if any(u.dirty(t, tainted_by[kind], kind) for t in texts):
                key = (kind, u.file.path, u.file.line(at))
                if key not in seen:
                    seen.add(key)
                    findings.append(_finding(kind, u.file, at, detail="in %s" % u.ref()))
        for callees, at, texts in _calls(u, by_name):
            for callee in callees:
                for (j, kind), (sf, sat, via) in summary.get(id(callee), {}).items():
                    if j < len(texts) and _carries(texts[j], kind) and u.dirty(texts[j], tainted_by[kind], kind):
                        key = (kind, sf.path, sf.line(sat))
                        if key not in seen:
                            seen.add(key)
                            chain = ("%s:%d %s() receives it" % (u.file.path, u.file.line(at), callee.ref()),) + tuple(via)
                            findings.append(_finding(kind, sf, sat, chain, "input enters in %s" % u.ref()))
        # unserialize of anything without allowed_classes: an object injection if the data can be changed
        for kind, at, texts in _sinks(u):
            if kind == "code" and re.match(r"(?:maybe_)?unserialize", u.file.bare[at:at + 20]):
                key = ("unserialize", u.file.path, u.file.line(at))
                if key not in seen and ("code", u.file.path, u.file.line(at)) not in seen:
                    seen.add(key)
                    findings.append({"id": _fid("unserialize", u.file.path, u.file.line(at)), "rule": "code",
                                     "kind": "unserialize", "severity": "low",
                                     "title": "unserialize without allowed_classes", "file": u.file.path,
                                     "line": u.file.line(at), "code": u.file.code_line(at), "via": [],
                                     "why": "unserialize builds the objects the data names. If someone can change "
                                            "the stored data, that can start code in classes the shop loads "
                                            "(object injection). Here the data does not come from the request directly.",
                                     "fix": "Store JSON and use json_decode, or pass ['allowed_classes' => false]."})
    if reach is not None:
        for fnd in findings:
            f = next(x for x in files if x.path == fnd["file"])
            off = sum(len(l) + 1 for l in f.text.split("\n")[:fnd["line"] - 1])
            line_end = off + len(f.text.split("\n")[fnd["line"] - 1])
            fnd["reached"] = any(reach.reached(f.path, a) for a in range(off, line_end + 1, max(1, (line_end - off) // 4 or 1)))
    return findings, stats


# -- Shopware routes ---------------------------------------------------------
_ACL_CALL = re.compile(r"->\s*isAllowed\s*\(|AclValidator|denyAccessUnlessGranted\s*\(|->\s*isGranted\s*\(")


def route_review(php_files):
    """Admin API routes (scope api) without `_acl`: any administration user or integration may call them."""
    findings, count = [], 0
    for path, text in sorted(php_files.items()):
        if "Route" not in text:
            continue
        try:
            f = phpscan.scan(text)
        except Exception:
            continue
        for cls in f.classes:
            for r in phpscan.routes_of(cls):
                p = r.get("path") or ""
                if not ("api" in (r.get("scope") or []) or p.startswith("/api/")):
                    continue
                count += 1
                if (r.get("defaults") or {}).get("_acl"):
                    continue
                m = re.search(r"function\s+" + re.escape(r["method"]) + r"\s*\(", text)
                # an ACL given as a constant (FroshToolsPrivileges::CACHE_READ) is not a literal phpscan keeps
                c = re.search(r"\b(?:class|trait)\s+" + re.escape(cls.name) + r"\b", text)
                cls_head = text[max(text.rfind(";", 0, c.start()), 0):c.start()] if c else ""
                meth_head = ""
                if m:
                    meth_head = text[max(text.rfind(";", 0, m.start()), text.rfind("}", 0, m.start()), text.rfind("{", 0, m.start())):m.start()]
                if re.search(r"_acl|ATTRIBUTE_ACL", cls_head + meth_head):
                    continue
                head = cls_head + meth_head
                # a public endpoint (a provider's webhook) authenticates itself; another scope is not the Admin API
                if re.search(r"auth_required['\"]?\s*=>\s*false", head):
                    continue
                if not r.get("scope") and re.search(r"_routeScope|ROUTE_SCOPE", head) \
                        and not re.search(r"ApiRouteScope|['\"]api['\"]", head):
                    continue
                body = ""
                if m:
                    brace = text.find("{", m.end())
                    body = text[brace:wpreach.block_end(wpreach.blank_strings(wpreach.code(text)), brace)] if brace > 0 else ""
                if _ACL_CALL.search(body):
                    continue
                methods = [x.upper() for x in r.get("methods") or []]
                writes = not methods or any(x in ("POST", "PUT", "PATCH", "DELETE") for x in methods)
                own_user = bool(re.search(r"AdminApiSource|getUserId\s*\(", text))
                line = text.count("\n", 0, m.start()) + 1 if m else 1
                findings.append({
                    "id": _fid("acl", path, line), "rule": "access", "kind": "acl", "severity": "medium" if writes and not own_user else "low",
                    "title": "Admin API route without ACL", "file": path, "line": line,
                    "code": "%s %s" % ("|".join(methods) or "ANY", p), "via": [],
                    "detail": "%s::%s" % (cls.name, r["method"]),
                    "why": "Shopware checks a route's `_acl` against the role of the administration user or the "
                           "integration. Without it every user and every integration with API access can call "
                           "the route, also one whose role should not reach this data%s." % (
                               "; it accepts writing methods" if writes else "") + (
                               " The controller reads the calling user from the token (AdminApiSource), so it may "
                               "act only on that user's own data; check that it does." if own_user else ""),
                    "fix": "Add `defaults: ['_acl' => ['<entity>:read']]` (or `:update`, `:delete`) to the route, "
                           "with the privilege the action needs."})
    return findings, count


# -- WordPress handlers ------------------------------------------------------
_WP_WRITES = re.compile(r"\b(?:update_option|add_option|delete_option|update_post_meta|add_post_meta|delete_post_meta|"
                        r"update_user_meta|delete_user_meta|wp_insert_\w+|wp_update_\w+|wp_delete_\w+|set_transient|"
                        r"delete_transient|wc_update_\w+|wc_delete_\w+)\s*\(|\$wpdb\s*->\s*(?:insert|update|delete|replace|query)\s*\(|"
                        r"->\s*(?:save|delete|set_props|update_status)\s*\(")
_WP_NONCE = re.compile(r"\b(?:check_ajax_referer|wp_verify_nonce|check_admin_referer)\s*\(")
_WP_CAP = re.compile(r"\bcurrent_user_can\s*\(|\bis_super_admin\s*\(")


def wp_review(reach):
    """AJAX, admin-post and REST handlers that change data without the check their audience needs."""
    findings, count = [], 0
    for path, s in sorted(reach.sources.items()):
        handlers = []
        for r in s.registrations:
            hook = r["hook"]
            if hook.startswith(("wp_ajax_", "admin_post_")):
                handlers.append((r, hook))
        for m in re.finditer(r"\bregister_rest_route\s*\(", s.bare):
            a = wpreach.args(s.src, s.bare, m.end() - 1)
            if len(a) >= 3 and re.search(r"permission_callback['\"]?\s*=>\s*['\"]__return_true['\"]", a[2][0]):
                cb = re.search(r"['\"]callback['\"]\s*=>\s*(.+?)(?:,\s*['\"]\w+['\"]\s*=>|\)?\s*\]?\s*$)", a[2][0], re.S)
                handlers.append(({"callback": (cb.group(1).strip() if cb else "", a[2][1], a[2][2]), "at": m.start()},
                                 "rest:" + (wpreach.literal(a[1][0]) or "?")))
        for r, hook in handlers:
            count += 1
            cb = wpreach.callback(r)
            bodies = []
            if cb and cb[0] == "closure":
                bodies.append((path, s.src[cb[1]:cb[2]]))
            elif cb:
                for p, b, e in reach.functions.get((cb[1] or "").lower(), []) + reach.methods.get((cb[1] or "").lower(), []):
                    bodies.append((p, reach.sources[p].src[b:e]))
            if not bodies:
                continue
            body = "\n".join(b for _, b in bodies)
            if not _WP_WRITES.search(body):
                continue
            public = hook.startswith(("wp_ajax_nopriv_", "admin_post_nopriv_", "rest:"))
            if public and _WP_NONCE.search(body):
                continue
            if not public and _WP_CAP.search(body):
                continue
            line = s.line(r["at"])
            who = "anyone, also visitors who are not logged in" if public else \
                  "every logged-in user, in a WooCommerce shop also every customer account"
            findings.append({
                "id": _fid("wp", path, line, hook), "rule": "access", "kind": "wp-handler", "severity": "medium",
                "title": "Handler changes data without a %s check" % ("nonce" if public else "capability"),
                "file": path, "line": line, "code": s.src.split("\n")[line - 1].strip()[:220], "via": [],
                "detail": hook, "reached": False,
                "why": "The handler `%s` writes options, posts or orders and can be called by %s. Without a check "
                       "of %s a forged request or the wrong account can change that data." % (
                           hook, who, "a nonce" if public else "`current_user_can()`"),
                "fix": "Check `current_user_can('manage_woocommerce')` (or the capability the action needs) and "
                       "a nonce (`check_ajax_referer`) before writing."})
    return findings, count


# -- Twig --------------------------------------------------------------------
_TWIG_OUT = re.compile(r"\{\{(.*?)\}\}", re.S)
_TWIG_SAFE = re.compile(r"\|\s*(?:trans|sw_sanitize|escape|e\b|striptags|sw_icon|abs|round|number_format|currency|"
                        r"length|date|format_date)")
_TWIG_INPUT = re.compile(r"app\.request|searchTerm|\bcustomer\b|\baddress\b|\breview|\bcomment|\bquery\b|\brequest\b|"
                         r"formViolations|customerComment|\bguest|\bmessage\b|\bdata\.get\(")


def twig_review(templates):
    """`|raw` in storefront templates: unescaped HTML. -> (findings, number of templates, number of |raw)."""
    findings, raws = [], 0
    for path, text in sorted(templates.items()):
        for m in _TWIG_OUT.finditer(text):
            expr = m.group(1)
            if not re.search(r"\|\s*raw\b", expr):
                continue
            raws += 1
            head = re.split(r"\|\s*raw\b", expr)[0]
            if _TWIG_SAFE.search(head) or re.match(r"^\s*['\"]", head) or "block(" in head or "source(" in head:
                continue
            line = text.count("\n", 0, m.start()) + 1
            from_input = bool(_TWIG_INPUT.search(head))
            findings.append({
                "id": _fid("raw", path, line), "rule": "output", "kind": "twig-raw",
                "severity": "high" if from_input else "low",
                "title": "Customer or request data printed with |raw" if from_input else "Shop data printed with |raw",
                "file": path, "line": line, "code": m.group(0).strip()[:220], "via": [],
                "why": ("`|raw` switches off Twig's escaping. The value comes from the request or from a customer "
                        "(search term, name, address, review): a script in it runs in the browser of everyone who "
                        "sees the page (XSS).") if from_input else
                       ("`|raw` switches off Twig's escaping. The value is maintained in the administration or the "
                        "configuration, so it is HTML on purpose; it becomes a risk only when someone who should not "
                        "write HTML can edit it."),
                "fix": "Drop `|raw`, or use `|sw_sanitize` to allow only safe HTML."})
        for m in re.finditer(r"\{%-?\s*autoescape\s+false\s*-?%\}", text):
            line = text.count("\n", 0, m.start()) + 1
            findings.append({"id": _fid("autoescape", path, line), "rule": "output", "kind": "twig-raw",
                             "severity": "low", "title": "Escaping switched off for a block", "file": path,
                             "line": line, "code": m.group(0), "via": [],
                             "why": "Inside `{% autoescape false %}` every value is printed as HTML.",
                             "fix": "Escape the values that are not HTML on purpose, or use `|sw_sanitize`."})
    return findings, len(templates), raws


# -- secrets -----------------------------------------------------------------
_SECRET = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bsk_live_[0-9a-zA-Z]{16,}|\bAKIA[0-9A-Z]{16}\b|"
                     r"\bxox[bpa]-[0-9A-Za-z-]{20,}|\bghp_[0-9A-Za-z]{30,}")


def secret_review(files):
    out = []
    for path, data in sorted(files.items()):
        if not path.endswith((".php", ".js", ".json", ".xml", ".yml", ".yaml", ".env", ".twig", ".txt")) or _skipped(path):
            continue
        text = data.decode("utf-8", "replace")
        for m in _SECRET.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append({"id": _fid("secret", path, line), "rule": "access", "kind": "secret", "severity": "high",
                        "title": "A key or token in the package", "file": path, "line": line,
                        "code": m.group(0)[:12] + "…", "via": [],
                        "why": "Everyone who downloads the extension has this key.",
                        "fix": "Revoke the key and read it from the configuration instead."})
    return out


# -- one extension -----------------------------------------------------------
def review(files, kind, reach=None):
    """-> {"findings": [...], "stats": {...}} for the files of a package (bytes by path)."""
    php = {p: d.decode("utf-8", "replace") for p, d in files.items() if p.endswith(".php") and not _skipped(p)}
    minified = sorted(p for p, t in php.items() if t.count("\n") < len(t) / 400 or max(map(len, t.split("\n"))) > 3000)
    for p in minified:
        del php[p]
    skipped = sorted({"/".join(p.split("/")[:p.split("/").index(next(x for x in p.split("/") if x in SKIP_DIRS)) + 1])
                      for p in files if p.endswith(".php") and _skipped(p) and any(x in SKIP_DIRS for x in p.split("/"))})
    templates = {p: d.decode("utf-8", "replace") for p, d in files.items()
                 if p.endswith(".twig") and "/views/" in "/" + p and not _skipped(p)}
    findings, stats = php_review(php, reach)
    if kind == "woocommerce":
        wp, handlers = wp_review(reach)
        findings += wp
        stats["wpHandlers"] = handlers
        stats["reachedFunctions"] = reach.stats()["functionsReached"]
    else:
        acl, routes = route_review(php)
        findings += acl
        stats["adminRoutes"] = routes
    tw, count, raws = twig_review(templates)
    findings += tw
    findings += secret_review(files)
    stats.update({"templates": count, "rawOutputs": raws, "skipped": skipped + minified})
    order = {s: i for i, s in enumerate(SEVERITIES)}
    findings.sort(key=lambda f: (order[f["severity"]], f["rule"], f["file"], f["line"]))
    return {"findings": findings, "stats": stats}


def counts(findings, applicable=True):
    out = dict((s, 0) for s in SEVERITIES)
    for f in findings:
        if not applicable or f.get("reached", True):
            out[f["severity"]] += 1
    return out


# -- Lean --------------------------------------------------------------------
STATEMENTS = (
    ("no_sql_from_input", "zxSqlFindings", ("sql",),
     "No SQL statement of the extension is built from request input."),
    ("no_code_or_paths_from_input", "zxCodeFindings", ("code", "file"),
     "No request input reaches unserialize, eval, a shell, a function name, a file path or a URL."),
    ("no_unescaped_input_in_output", "zxOutputFindings", ("output", "redirect", "twig-raw"),
     "No request or customer input is written into a page unescaped, and no redirect goes to an address "
     "from the request."),
    ("access_is_checked", "zxAccessFindings", ("acl", "wp-handler", "secret"),
     "Every Admin API route checks a privilege, every handler that changes data checks who calls it, and "
     "the package holds no key."),
)


def obligations(findings):
    """-> [(theorem, list name, [finding refs], text)]: high and medium findings that apply in the shop."""
    out = []
    for name, list_name, kinds, text in STATEMENTS:
        refs = ["%s:%d" % (f["file"], f["line"]) for f in findings
                if f["kind"] in kinds and f["severity"] in ("high", "medium") and f.get("reached", True)]
        out.append((name, list_name, sorted(set(refs)), text))
    return out


def _lstr(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def lean_section(doc, findings, nid):
    """Add the review to a SpecGraph: one list of findings per statement, one theorem per list."""
    xs = [n.get("x", 0) + n.get("width", 240) for n in doc["nodes"]]
    x0 = (max(xs) if xs else 0) + 200
    nodes, edges = [], doc["edges"]
    group = {"id": nid("group/review"), "category": "organization", "kind": "group", "name": "Review: security and correctness",
             "x": x0, "y": 40, "width": 600, "height": 160 + len(STATEMENTS) * 260, "color": "#de294c"}
    nodes.append(group)
    for i, (name, list_name, refs, text) in enumerate(obligations(findings)):
        did = nid("review/" + list_name)
        body = "[]" if not refs else "[\n%s\n]" % ",\n".join("  " + _lstr(r) for r in refs)
        nodes.append({"id": did, "name": list_name, "x": x0 + 40, "y": 110 + i * 260, "category": "lean",
                      "kind": "lean_def", "declKind": "def", "params": "", "returnType": "List String", "body": body,
                      "docComment": "Findings of the review that a statement below forbids (file:line)."})
        tid = nid("review/" + name)
        nodes.append({"id": tid, "name": name, "x": x0 + 320, "y": 110 + i * 260, "category": "lean",
                      "kind": "lean_theorem", "declKind": "theorem", "params": "", "statement": "%s = []" % list_name,
                      "proofMode": "tactic", "tactics": "rfl" if not refs else "sorry",
                      "description": text if not refs else "OPEN. " + text})
        edges.append({"id": "e%d" % (len(edges) + 1), "fromNode": did, "fromPort": "fn", "toNode": tid, "toPort": "deps"})
    doc["nodes"] += nodes
    return doc


# -- what the extension is, for people ---------------------------------------
_AREAS = (
    # node kind, area, what one or more of them do (n is the count)
    ("php.cart-processor", "Checkout", "changes the cart ({n} cart processor{s})"),
    ("php.payment-handler", "Checkout", "adds payment methods ({n} payment handler{s})"),
    ("app.payment-method", "Checkout", "adds payment methods"),
    ("app.shipping-method", "Checkout", "adds shipping methods"),
    ("app.tax-provider", "Checkout", "calculates taxes"),
    ("php.rule", "Checkout", "adds rule conditions for the Rule Builder"),
    ("app.rule-condition", "Checkout", "adds rule conditions for the Rule Builder"),
    ("storefront.template", "Storefront", "changes {n} storefront template{s}"),
    ("app.cms-block", "Storefront", "adds Shopping Experiences blocks"),
    ("php.cms-resolver", "Storefront", "adds Shopping Experiences elements"),
    ("app.cookie", "Storefront", "adds cookies to the consent manager"),
    ("php.twig-extension", "Storefront", "adds Twig functions"),
    ("php.controller", "Routes", "answers its own URLs ({n} controller{s})"),
    ("php.subscriber", "Events", "reacts to shop events ({n} subscriber{s})"),
    ("php.decorator", "Events", "replaces or wraps {n} service{s} of Shopware"),
    ("app.webhook", "Events", "receives webhooks"),
    ("php.entity-definition", "Data", "keeps its own data ({n} table{s})"),
    ("php.entity-extension", "Data", "adds fields to Shopware entities"),
    ("app.custom-entity", "Data", "keeps its own data (custom entities)"),
    ("app.custom-field-set", "Data", "adds custom fields"),
    ("php.migration", "Data", "changes the database on install ({n} migration{s})"),
    ("config.card", "Settings", "has settings ({n} card{s})"),
    ("admin.bundle", "Administration", "adds to the administration"),
    ("app.admin-module", "Administration", "adds an administration module"),
    ("app.action-button", "Administration", "adds action buttons"),
    ("php.flow-action", "Automation", "adds Flow Builder actions"),
    ("app.flow-action", "Automation", "adds Flow Builder actions"),
    ("app.flow-trigger", "Automation", "adds Flow Builder triggers"),
    ("php.scheduled-task", "Automation", "runs scheduled tasks ({n})"),
    ("php.message-handler", "Automation", "handles queued messages"),
    ("php.command", "Automation", "adds console commands ({n})"),
    ("app.script", "Automation", "runs app scripts"),
)


def _label(v, lang="en-GB"):
    if isinstance(v, dict):
        return v.get(lang) or v.get("default") or v.get("en-GB") or next(iter(v.values()), "")
    if isinstance(v, list):
        plain = [x for x in v if isinstance(x, str)]
        return plain[0] if plain else ""
    return v or ""


def describe(g, kind, files=None):
    """-> {title, description, version, does: [(area, sentence)], settings: [card]} from the capability graph."""
    meta = (g.by_kind("plugin.meta") or g.by_kind("app.meta") or [None])[0]
    cfg = meta.config if meta else {}
    extra = cfg.get("extra") or {}
    title = _label(extra.get("label")) or _label(cfg.get("label")) or g.meta.get("name") or ""
    desc = _label(extra.get("description")) or _label(cfg.get("description")) or ""
    if kind == "magento" and files is not None:
        from . import magento
        try:
            mf = magento.module_files(files)
            title = magento.module_name(mf).replace("_", " ")
            comp = magento.namespaces(mf, "")[1]
            desc = comp.get("description") or desc
            cfg = dict(cfg, version=comp.get("version") or magento._module_version(mf))
        except Exception:
            pass
    if kind == "woocommerce" and files is not None:
        from . import woo
        try:
            head = woo.header(files[woo.main_file(files)].decode("utf-8", "replace"))
            title = head.get("Plugin Name") or title
            desc = head.get("Description") or desc
            cfg = dict(cfg, version=head.get("Version") or cfg.get("version"))
        except Exception:
            pass
    counts = {}
    for n in g.nodes.values():
        counts[n.kind] = counts.get(n.kind, 0) + 1
    does = []
    for k, area, text in _AREAS:
        if counts.get(k):
            sentence = text.format(n=counts[k], s="" if counts[k] == 1 else "s")
            if (area, sentence) not in does:
                does.append((area, sentence))
    settings = []
    for n in g.by_kind("config.card"):
        fields = []
        for f in n.config.get("input-field") or n.config.get("component") or []:
            if not isinstance(f, dict):
                continue
            opts = (f.get("options") or {}).get("option") if isinstance(f.get("options"), dict) else None
            fields.append({"name": f.get("name"), "type": f.get("type") or f.get("@name") or "text",
                           "label": _label(f.get("label")) or f.get("name"), "default": f.get("defaultValue"),
                           "help": _label(f.get("helpText")),
                           "options": [{"id": o.get("id"), "name": _label(o.get("name"))} for o in (opts if isinstance(opts, list) else [opts] if opts else []) if isinstance(o, dict)]})
        settings.append({"title": _label(n.config.get("title")) or "Settings", "fields": fields})
    return {"title": title, "description": desc, "version": cfg.get("version") or g.meta.get("version") or "",
            "does": [{"area": a, "text": t} for a, t in does], "settings": settings}
