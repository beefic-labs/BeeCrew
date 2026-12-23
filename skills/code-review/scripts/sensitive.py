"""Shared checks before presenting changed content or publishing a report."""
import re

SOURCE = re.compile(r"\.(java|kt|scala|py|go|rs|[jt]sx?|[ch](pp)?|cs|rb|php|swift|vue)$", re.I)
CREDENTIAL = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bBearer[ \t]+[\w.-]+|"
    rb"://[^/\s:@]+:[^/\s@]+@|\b(?:gh[pousr]_|sk_live_|AKIA)[\w-]{16,}", re.I)
ASSIGNMENT = re.compile(
    rb"""\b[\w-]{0,48}(?:password|passwd|secret|api[_-]?key|token|authorization|private[_-]?key)"""
    rb"""["']?[ \t]*(?:=(?!=|>)|:(?!:))[ \t]*""", re.I)
REFERENCE = re.compile(
    rb"""(?:\$\{[\w.\-]+\}|\$[\w.]+|"""
    rb"""(?:process\.env\.|os\.environ\[["'])[\w.]+(?:["']\])?)""", re.I)
CONSTANT = re.compile(rb"(?:null|none|true|false|undefined|nil)", re.I)
MASK = re.compile(rb"(?:\*{3,}|\[redacted\]|<redacted>|\[masked\]|<masked>)", re.I)
TYPE = re.compile(rb"(?:string|str|bool(?:ean)?|number|int|Optional\[str\])\s*(?:\|\s*(?:null|None))?\s*(?:=(?!=)\s*|$)", re.I)
DECLARATION = re.compile(rb"\b(?:String|const|let|var|final|boolean|val)\s+$")
LOOKUP = re.compile(
    rb"""\b(?:getenv|getHeader|getAttribute|getProperty|config\.get|environ\.get)\(\s*["'][\w.-]+["']\s*\)""")
IDENTIFIER = re.compile(rb"[A-Za-z_$][\w$]*")
LEXEME = re.compile(rb"::|==|!=|&&|\|\||[().,]|[A-Za-z_$][\w$]*|[0-9]+|\s+|.", re.S)
STRING_CONVERSIONS = {b"valueof", b"tostring", b"to_string", b"string", b"str",
                      b"itoa", b"formatint", b"formatuint"}


def reference_expression(value):
    """Accept a bounded sequence of references and calls, without arbitrary literals."""
    tokens = [t for t in LEXEME.findall(value) if not t.isspace()]
    if not tokens or len(tokens) > 256:
        return False
    depth = 0
    expect_operand = True
    previous = None
    for index, token in enumerate(tokens):
        if expect_operand:
            if token == b")" and previous == b"(":
                depth -= 1
            elif token.isdigit() and previous in (b"(", b","):
                # A conversion's first argument supplies the value. Other numbers
                # can be lookup indices or a radix, including in nested calls.
                if previous == b"(" and tokens[index - 2].lower() in STRING_CONVERSIONS:
                    return False
            elif not IDENTIFIER.fullmatch(token):
                return False
            expect_operand = False
        elif token == b"(":
            if depth >= 16:
                return False
            depth += 1
            expect_operand = True
        elif token == b")" and depth:
            depth -= 1
        elif token in (b".", b"::", b"==", b"!=", b"&&", b"||") or (depth and token == b","):
            expect_operand = True
        else:
            return False
        previous = token
    return not depth and not expect_operand


def source_reference(value, declared):
    # Only remove string arguments for known lookup operations, never arbitrary calls.
    if re.fullmatch(rb"""["']Bearer ["']\s*\+\s*[\w.]+(?:\(\))?""", value):
        return True
    expression = LOOKUP.sub(b"lookup()", value)
    expression = re.sub(rb"^\([A-Z][\w.]*\)\s*", b"", expression)
    return (declared or b"(" in expression) and reference_expression(expression)


def sensitive_content(data, context):
    """Fail closed on ambiguous assignments outside recognizable source expressions."""
    if CREDENTIAL.search(data):
        return True
    for match in ASSIGNMENT.finditer(data):
        tail = data[match.end():match.end() + 1025]
        value = re.split(rb"[;\r\n]", tail, maxsplit=1)[0]
        if len(value) > 1024:
            return True
        value = value.strip().rstrip(b",").strip()
        declared = context == "source"
        if context in ("source", "report"):
            prefix = data[max(0, match.start()-64):match.start()]
            declared = declared or bool(DECLARATION.search(prefix))
            if b":" in match[0] and (annotation := TYPE.match(value)):
                if declared and b"=" not in annotation[0]:
                    continue
                if b"=" in annotation[0]:
                    value = value[annotation.end():]
            # The outer scan still checks other assignments in comments.
            value = re.split(rb"\s+(?:#|//)", value, maxsplit=1)[0].rstrip()
        literal = value
        if len(value) >= 2 and value[:1] in (b'"', b"'") and value[:1] == value[-1:]:
            literal = value[1:-1]
        if value in (b'""', b"''") or MASK.fullmatch(literal):
            continue
        if REFERENCE.fullmatch(value) or (literal.startswith(b"${") and REFERENCE.fullmatch(literal)):
            continue
        if declared and CONSTANT.fullmatch(value):
            continue
        if context in ("source", "report") and source_reference(value, declared):
            continue
        return True
    return False


def sensitive_key(key, value):
    if sensitive_content(key, "report"):
        return True
    return ASSIGNMENT.search(key + b"=") and not (isinstance(value, str) and MASK.fullmatch(value.encode()))
