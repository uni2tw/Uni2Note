"""Comments stored inside the note's own Markdown file.

Each comment is one HTML comment line, kept at the end of the file:

    <!--note {"id": "...", "by": "owner", "at": 1798700000, "quote": "...", "prefix": "", "text": "..."} -->

Other Markdown tools do not render them. `split` takes these lines out before
the note body reaches the block parser, and `join` puts them back on save, so
neither the parser nor the editor ever sees them. `quote` is the visible text
being commented on (no Markdown markers); `prefix` is the text just before it,
to tell repeated quotes apart.
"""
import hashlib
import json
import re
import secrets
import time

_LINE_RE = re.compile(r'^<!--note (\{.*\}) -->\s*$')
_FENCE_RE = re.compile(r'^```(\w*)\s*$')
_STRING_FIELDS = ('id', 'by', 'quote', 'text')

MAX_QUOTE = 500
MAX_PREFIX = 50
MAX_TEXT = 5000


def _parse_line(line):
    match = _LINE_RE.match(line)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in _STRING_FIELDS):
        return None
    return data


def _scan(text):
    """(body lines, comments, whether a code fence is left open)."""
    lines = []
    found = []
    in_fence = False
    for line in text.split('\n'):
        stripped = line.strip()
        if in_fence:
            in_fence = stripped != '```'
        elif _FENCE_RE.match(stripped):
            in_fence = True
        else:
            comment = _parse_line(line)
            if comment is not None:
                found.append(comment)
                continue
        lines.append(line)
    return lines, found, in_fence


def split(text):
    """Return (body, comments). Text without comments is returned unchanged;
    otherwise the body ends with exactly one newline (or is empty)."""
    lines, found, _ = _scan(text)
    if not found:
        return text, found
    body = '\n'.join(lines).rstrip('\n')
    return (body + '\n' if body else ''), found


def _format_line(comment):
    # "<" and ">" are escaped so the text can never end the HTML comment early.
    data = json.dumps(comment, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
    return '<!--note %s -->' % (data,)


def join(body, comments):
    if not comments:
        return body
    body = body.rstrip('\n')
    if _scan(body)[2]:
        body += '\n```'  # otherwise the comments would become part of the code
    block = '\n'.join(_format_line(c) for c in comments) + '\n'
    return body + '\n\n' + block if body else block


def revision(body):
    """Conflict-detection token for the note body; comments do not affect it."""
    return hashlib.sha256(body.rstrip('\n').encode('utf-8')).hexdigest()[:16]


def comments_revision(comments):
    data = json.dumps(comments, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()[:16]


def new_comment(by, quote, prefix, text):
    return {'id': secrets.token_hex(6), 'by': by, 'at': int(time.time()),
            'quote': quote, 'prefix': prefix, 'text': text}
