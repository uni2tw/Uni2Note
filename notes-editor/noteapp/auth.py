"""Token authentication for every /api request, localhost included.

Two tokens live next to the project (never inside the notes folder) and are
generated on first startup; delete a file and restart to rotate it:

- `owner.token`: full access. Browsers exchange it once (POST /api/auth/login)
  for a signed HttpOnly cookie; scripts may also send it as a Bearer header.
- `agent.token`: Bearer header only, and only the requests in AGENT_ALLOWED.
  Everything else is refused, so new routes are closed to agents by default.

The caller's IP is never consulted: behind a reverse proxy every request comes
from 127.0.0.1.
"""
import hashlib
import hmac
import os
import secrets
import time

from flask import current_app, g, jsonify, request

COOKIE_NAME = 'uni2note_session'
SESSION_SECONDS = 90 * 24 * 60 * 60
CSRF_HEADER = 'X-Requested-With'
CSRF_VALUE = 'uni2note'
LOGIN_PATH = '/api/auth/login'
MAX_FAILURES = 10
FAILURE_WINDOW_SECONDS = 5 * 60

_SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')

ROLE_OWNER = 'owner'
ROLE_AGENT = 'agent'
AGENT_ALLOWED = frozenset([
    ('GET', 'api.get_tree'),
    ('GET', 'api.get_note_markdown_route'),
    ('PUT', 'api.save_note_markdown_route'),
    ('POST', 'api.create_node_route'),
    ('GET', 'api.list_versions_route'),
    ('GET', 'api.get_version_markdown_route'),
    ('POST', 'api.create_version_route'),
    ('GET', 'api.list_comments_route'),
    ('POST', 'api.create_comment_route'),
    # Limited to the agent's own comments by the route itself.
    ('PATCH', 'api.update_comment_route'),
    ('DELETE', 'api.delete_comment_route'),
])


def default_token_path(role):
    """`owner.token` / `agent.token` next to the project, unless overridden by
    OWNER_TOKEN_FILE / AGENT_TOKEN_FILE."""
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return (os.environ.get(role.upper() + '_TOKEN_FILE')
            or os.path.join(project_dir, role + '.token'))


def load_or_create_token(path):
    """Return the token stored at `path`, creating it if missing or empty."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            token = f.read().strip()
        if token:
            return token
    except FileNotFoundError:
        pass
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(token + '\n')
    return token


def _equals(a, b):
    return hmac.compare_digest(a.encode('utf-8'), b.encode('utf-8'))


def _sign(token, expires):
    return hmac.new(token.encode('utf-8'), str(expires).encode('ascii'), hashlib.sha256).hexdigest()


def _valid_cookie(token, value):
    expires, _, signature = (value or '').partition('.')
    if not (expires.isascii() and expires.isdigit()) or int(expires) < time.time():
        return False
    return _equals(signature, _sign(token, int(expires)))


def init_auth(app):
    app.config['OWNER_TOKEN'] = load_or_create_token(app.config['OWNER_TOKEN_FILE'])
    app.config['AGENT_TOKEN'] = load_or_create_token(app.config['AGENT_TOKEN_FILE'])
    failures = {}  # remote address -> timestamps of recent failed logins

    @app.before_request
    def require_auth():
        if not request.path.startswith('/api/') or request.path == LOGIN_PATH:
            return None
        token = current_app.config['OWNER_TOKEN']

        header = request.headers.get('Authorization', '')
        if header:
            scheme, _, supplied = header.partition(' ')
            supplied = supplied.strip()
            if scheme.lower() != 'bearer':
                return jsonify({'error': 'unauthorized'}), 401
            if _equals(supplied, token):
                g.role = ROLE_OWNER
                return None
            if _equals(supplied, current_app.config['AGENT_TOKEN']):
                if (request.method, request.endpoint) not in AGENT_ALLOWED:
                    return jsonify({'error': 'not allowed for the agent token'}), 403
                g.role = ROLE_AGENT
                return None
            return jsonify({'error': 'unauthorized'}), 401

        if not _valid_cookie(token, request.cookies.get(COOKIE_NAME)):
            return jsonify({'error': 'unauthorized'}), 401
        # A cookie is sent automatically by the browser, so writes also need a
        # header that another site cannot add without a CORS preflight.
        if request.method not in _SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return jsonify({'error': 'missing %s header' % (CSRF_HEADER,)}), 403
        g.role = ROLE_OWNER
        return None

    @app.route(LOGIN_PATH, methods=['POST'])
    def login():
        now = time.time()
        recent = [t for t in failures.get(request.remote_addr, []) if now - t < FAILURE_WINDOW_SECONDS]
        failures[request.remote_addr] = recent
        if len(recent) >= MAX_FAILURES:
            return jsonify({'error': 'too many attempts'}), 429

        data = request.get_json(silent=True) or {}
        token = current_app.config['OWNER_TOKEN']
        supplied = data.get('token')
        if not isinstance(supplied, str) or not _equals(supplied.strip(), token):
            recent.append(now)
            return jsonify({'error': 'invalid token'}), 401

        failures.pop(request.remote_addr, None)
        expires = int(now) + SESSION_SECONDS
        response = jsonify({'ok': True})
        secure = request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https'
        response.set_cookie(COOKIE_NAME, '%d.%s' % (expires, _sign(token, expires)),
                            max_age=SESSION_SECONDS, httponly=True, secure=secure,
                            samesite='Strict')
        return response
