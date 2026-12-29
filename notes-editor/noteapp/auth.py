"""Token authentication for every /api request, localhost included.

The token lives in `agent.token` next to the project (never inside the notes
folder); it is generated on first startup. Delete the file and restart to
rotate it, which also invalidates every browser session.

Agents send `Authorization: Bearer <token>`. Browsers exchange the token once
(POST /api/auth/login) for a signed HttpOnly cookie. The caller's IP is never
consulted: behind a reverse proxy every request comes from 127.0.0.1.
"""
import hashlib
import hmac
import os
import secrets
import time

from flask import current_app, jsonify, request

COOKIE_NAME = 'uni2note_session'
SESSION_SECONDS = 90 * 24 * 60 * 60
CSRF_HEADER = 'X-Requested-With'
CSRF_VALUE = 'uni2note'
LOGIN_PATH = '/api/auth/login'
MAX_FAILURES = 10
FAILURE_WINDOW_SECONDS = 5 * 60

_SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


def default_token_path():
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.environ.get('AGENT_TOKEN_FILE') or os.path.join(project_dir, 'agent.token')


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
    app.config['AGENT_TOKEN'] = load_or_create_token(app.config['AGENT_TOKEN_FILE'])
    failures = {}  # remote address -> timestamps of recent failed logins

    @app.before_request
    def require_auth():
        if not request.path.startswith('/api/') or request.path == LOGIN_PATH:
            return None
        token = current_app.config['AGENT_TOKEN']

        header = request.headers.get('Authorization', '')
        if header:
            scheme, _, supplied = header.partition(' ')
            if scheme.lower() == 'bearer' and _equals(supplied.strip(), token):
                return None
            return jsonify({'error': 'unauthorized'}), 401

        if not _valid_cookie(token, request.cookies.get(COOKIE_NAME)):
            return jsonify({'error': 'unauthorized'}), 401
        # A cookie is sent automatically by the browser, so writes also need a
        # header that another site cannot add without a CORS preflight.
        if request.method not in _SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return jsonify({'error': 'missing %s header' % (CSRF_HEADER,)}), 403
        return None

    @app.route(LOGIN_PATH, methods=['POST'])
    def login():
        now = time.time()
        recent = [t for t in failures.get(request.remote_addr, []) if now - t < FAILURE_WINDOW_SECONDS]
        failures[request.remote_addr] = recent
        if len(recent) >= MAX_FAILURES:
            return jsonify({'error': 'too many attempts'}), 429

        data = request.get_json(silent=True) or {}
        token = current_app.config['AGENT_TOKEN']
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
