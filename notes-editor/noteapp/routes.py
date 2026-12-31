import os
import threading

from flask import Blueprint, current_app, g, jsonify, request, send_file

from . import comments, markdown_blocks, tree, versions
from .auth import ROLE_AGENT
from .pathsafety import PathSecurityError, resolve_safe_path

api_bp = Blueprint('api', __name__, url_prefix='/api')

ALLOWED_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10MB

# Body saves and comment edits rewrite the same file; one must not undo the other.
_write_lock = threading.RLock()


def _is_block_list(value):
    return isinstance(value, list) and all(
        isinstance(b, dict) and _is_block_list(b.get('children', [])) for b in value)


def _safe_upload_filename(original_name):
    """Strip any directory components, keeping Unicode names intact
    (unlike werkzeug's secure_filename, which mangles non-ASCII names)."""
    name = os.path.basename(original_name or '').strip()
    if not name or name in ('.', '..') or '\x00' in name:
        return None
    return name


def _notes_root():
    return current_app.config['NOTES_ROOT']


@api_bp.errorhandler(PathSecurityError)
def handle_path_security_error(err):
    return jsonify({'error': str(err)}), 400


@api_bp.errorhandler(tree.NodeConflictError)
def handle_conflict(err):
    return jsonify({'error': str(err)}), 409


@api_bp.errorhandler(versions.VersionNotFoundError)
def handle_version_not_found(err):
    return jsonify({'error': str(err)}), 404


@api_bp.errorhandler(tree.NodeNotFoundError)
def handle_not_found(err):
    return jsonify({'error': str(err)}), 404


@api_bp.route('/tree', methods=['GET'])
def get_tree():
    return jsonify({'tree': tree.build_tree(_notes_root())})


@api_bp.route('/nodes', methods=['POST'])
def create_node_route():
    data = request.get_json(force=True, silent=True) or {}
    parent_path = data.get('parent', '') or ''
    name = (data.get('name') or '').strip()
    node_type = data.get('type')

    if not name or node_type not in ('folder', 'note'):
        return jsonify({'error': 'name and type (folder|note) are required'}), 400

    new_path = tree.create_node(_notes_root(), parent_path, name, node_type)
    return jsonify({'path': new_path}), 201


@api_bp.route('/nodes/<path:node_path>', methods=['PATCH'])
def update_node_route(node_path):
    data = request.get_json(force=True, silent=True) or {}
    target_path = data.get('target')
    if not target_path:
        return jsonify({'error': 'target is required'}), 400

    new_path = tree.move_or_rename_node(_notes_root(), node_path, target_path)
    return jsonify({'path': new_path})


@api_bp.route('/nodes/<path:node_path>', methods=['DELETE'])
def delete_node_route(node_path):
    data = request.get_json(force=True, silent=True) or {}
    images = data.get('images')
    tree.delete_node(_notes_root(), node_path, images=images)
    return '', 204


@api_bp.route('/notes/<path:note_path>', methods=['GET'])
def get_note_route(note_path):
    abs_path = resolve_safe_path(_notes_root(), note_path)
    if not os.path.isfile(abs_path):
        return jsonify({'error': 'Note not found: %r' % (note_path,)}), 404

    body, found = _read_note(abs_path)
    blocks = markdown_blocks.parse_markdown_to_blocks(body)
    return jsonify({
        'blocks': [b.to_dict() for b in blocks],
        'updated_at': os.path.getmtime(abs_path),
        'revision': comments.revision(body),
        'comments': found,
        'comments_revision': comments.comments_revision(found),
    })


@api_bp.route('/notes/<path:note_path>/meta', methods=['GET'])
def get_note_meta_route(note_path):
    """Lightweight endpoint for polling whether a note changed on disk,
    without re-reading/parsing the full content on every check."""
    abs_path = resolve_safe_path(_notes_root(), note_path)
    if not os.path.isfile(abs_path):
        return jsonify({'error': 'Note not found: %r' % (note_path,)}), 404

    body, found = _read_note(abs_path)
    return jsonify({
        'updated_at': os.path.getmtime(abs_path),
        'revision': comments.revision(body),
        'comments_revision': comments.comments_revision(found),
    })


@api_bp.route('/notes/<path:note_path>', methods=['PUT'])
def save_note_route(note_path):
    abs_path = resolve_safe_path(_notes_root(), note_path)
    if not os.path.isfile(abs_path):
        return jsonify({'error': 'Note not found: %r' % (note_path,)}), 404

    data = request.get_json(force=True, silent=True)
    # A malformed body must never be read as "no blocks": that empties the note.
    if not isinstance(data, dict) or not _is_block_list(data.get('blocks')):
        return jsonify({'error': 'body must be JSON with a "blocks" list'}), 400

    new_body = comments.split(_text_from_blocks(data['blocks']))[0]
    with _write_lock:
        body, found = _read_note(abs_path)
        current_mtime = os.path.getmtime(abs_path)
        expected_revision = data.get('expected_revision')
        expected_updated_at = data.get('expected_updated_at')
        if ((expected_revision is not None and expected_revision != comments.revision(body))
                or (expected_updated_at is not None and expected_updated_at != current_mtime)):
            return jsonify({'error': 'conflict', 'updated_at': current_mtime}), 409

        try:
            _write_note(abs_path, new_body, found)
        except OSError as e:
            return jsonify({'error': 'Failed to save note: %s' % (e,)}), 500

        return jsonify({'ok': True, 'updated_at': os.path.getmtime(abs_path),
                        'revision': comments.revision(new_body)})


@api_bp.route('/notes/<path:note_path>/markdown', methods=['GET'])
def get_note_markdown_route(note_path):
    """The note's raw Markdown, for agents and scripts."""
    abs_path = _existing_note_abs(note_path)
    response = current_app.response_class(
        _read_note_text(abs_path), content_type='text/markdown; charset=utf-8')
    # An opaque token of the body only, so that new comments cause no conflict.
    response.headers['X-Updated-At'] = comments.revision(_read_note(abs_path)[0])
    return response


@api_bp.route('/notes/<path:note_path>/markdown', methods=['PUT'])
def save_note_markdown_route(note_path):
    """Replace the note with the request body (UTF-8 Markdown). Send the
    X-Updated-At value from GET as X-Expected-Updated-At to get a 409 instead
    of overwriting a change made in the meantime. Comments are kept as they are
    on disk; they only change through the comment routes."""
    abs_path = _existing_note_abs(note_path)
    expected = request.headers.get('X-Expected-Updated-At')
    # An agent must prove it read the current content before replacing it.
    if expected is None and g.role == ROLE_AGENT:
        return jsonify({'error': 'X-Expected-Updated-At header is required'}), 428
    try:
        text = request.get_data().decode('utf-8-sig')
    except UnicodeDecodeError:
        return jsonify({'error': 'body must be UTF-8 text'}), 400

    new_body = comments.split(text.replace('\r\n', '\n').replace('\r', '\n'))[0]
    with _write_lock:
        body, found = _read_note(abs_path)
        if expected is not None and expected != comments.revision(body):
            return jsonify({'error': 'conflict', 'updated_at': os.path.getmtime(abs_path)}), 409
        if g.role == ROLE_AGENT:
            versions.backup_before_agent_write(_notes_root(), note_path, body, new_body)
        _write_note(abs_path, new_body, found)
        return jsonify({'ok': True, 'updated_at': os.path.getmtime(abs_path)})


@api_bp.route('/notes/<path:note_path>/images', methods=['POST'])
def upload_image_route(note_path):
    note_abs = resolve_safe_path(_notes_root(), note_path)
    if not os.path.isfile(note_abs):
        return jsonify({'error': 'Note not found: %r' % (note_path,)}), 404

    file = request.files.get('file')
    if file is None or not file.filename:
        return jsonify({'error': 'file is required'}), 400

    filename = _safe_upload_filename(file.filename)
    ext = os.path.splitext(filename or '')[1].lower()
    if not filename or ext not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({'error': 'Unsupported image type: %r' % (file.filename,)}), 400

    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > MAX_IMAGE_SIZE:
        return jsonify({'error': 'Image exceeds the 10MB limit'}), 400

    note_dir = os.path.dirname(note_path)
    dest_rel = (note_dir + '/' + filename) if note_dir else filename
    dest_abs = resolve_safe_path(_notes_root(), dest_rel)

    file.save(dest_abs)
    return jsonify({'filename': filename}), 201


@api_bp.route('/files/<path:rel_path>', methods=['GET'])
def get_file_route(rel_path):
    abs_path = resolve_safe_path(_notes_root(), rel_path)
    if not os.path.isfile(abs_path):
        return jsonify({'error': 'File not found: %r' % (rel_path,)}), 404
    return send_file(abs_path)


def _existing_note_abs(note_path):
    abs_path = resolve_safe_path(_notes_root(), note_path)
    if not os.path.isfile(abs_path):
        raise tree.NodeNotFoundError('Note not found: %r' % (note_path,))
    return abs_path


def _read_note_text(abs_path):
    with open(abs_path, 'r', encoding='utf-8') as f:
        return f.read()


def _read_note(abs_path):
    """(body, comments) of a note."""
    return comments.split(_read_note_text(abs_path))


def _write_note(abs_path, body, found):
    with open(abs_path, 'w', encoding='utf-8') as f:
        f.write(comments.join(body, found))


def _text_from_blocks(raw_blocks):
    blocks = [markdown_blocks.Block.from_dict(b) for b in raw_blocks]
    return markdown_blocks.blocks_to_markdown(blocks)


@api_bp.route('/notes/<path:note_path>/versions', methods=['GET'])
def list_versions_route(note_path):
    _existing_note_abs(note_path)
    return jsonify({'versions': versions.list_versions(_notes_root(), note_path)})


@api_bp.route('/notes/<path:note_path>/versions', methods=['POST'])
def create_version_route(note_path):
    """Freeze the note as a manual version. `blocks` (the editor's current,
    possibly not yet autosaved content) wins over the file on disk."""
    abs_path = _existing_note_abs(note_path)
    data = request.get_json(force=True, silent=True) or {}
    label = (data.get('label') or '').strip()
    if 'blocks' in data:
        if not _is_block_list(data['blocks']):
            return jsonify({'error': '"blocks" must be a list of blocks'}), 400
        text = _text_from_blocks(data['blocks'])
    else:
        text = _read_note(abs_path)[0]
    version = versions.create_version(_notes_root(), note_path, text, label=label)
    return jsonify({'version': version}), 201


@api_bp.route('/notes/<path:note_path>/versions/<version_id>', methods=['GET'])
def get_version_route(note_path, version_id):
    _existing_note_abs(note_path)
    version = versions.read_version(_notes_root(), note_path, version_id)
    parsed = markdown_blocks.parse_markdown_to_blocks(version.pop('text'))
    version['blocks'] = [b.to_dict() for b in parsed]
    return jsonify(version)


@api_bp.route('/notes/<path:note_path>/versions/<version_id>/markdown', methods=['GET'])
def get_version_markdown_route(note_path, version_id):
    _existing_note_abs(note_path)
    version = versions.read_version(_notes_root(), note_path, version_id)
    return current_app.response_class(version['text'], content_type='text/markdown; charset=utf-8')


@api_bp.route('/notes/<path:note_path>/versions/<version_id>', methods=['DELETE'])
def delete_version_route(note_path, version_id):
    _existing_note_abs(note_path)
    versions.delete_version(_notes_root(), note_path, version_id)
    return '', 204


@api_bp.route('/notes/<path:note_path>/versions/<version_id>/restore', methods=['POST'])
def restore_version_route(note_path, version_id):
    """Overwrite the note with a version. The note's current content (the
    editor's `blocks` if sent, else the file on disk) is first saved as a
    "backup" version so the restore can itself be undone."""
    abs_path = _existing_note_abs(note_path)
    root = _notes_root()
    version = versions.read_version(root, note_path, version_id)
    data = request.get_json(force=True, silent=True) or {}
    if 'blocks' in data and not _is_block_list(data['blocks']):
        return jsonify({'error': '"blocks" must be a list of blocks'}), 400
    with _write_lock:
        current_body, found = _read_note(abs_path)
        if 'blocks' in data:
            current_body = _text_from_blocks(data['blocks'])
        backup = versions.create_version(
            root, note_path, current_body,
            label='還原前自動備份', kind=versions.KIND_BACKUP)
        try:
            # Versions hold the body only; today's comments stay.
            _write_note(abs_path, comments.split(version['text'])[0], found)
        except OSError as e:
            return jsonify({'error': 'Failed to restore note: %s' % (e,)}), 500
        return jsonify({'ok': True, 'backup': backup, 'updated_at': os.path.getmtime(abs_path)})


def _comment_field(data, name, limit, required=True):
    value = data.get(name, '')
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        return None
    return value.replace('\r\n', '\n').replace('\r', '\n')


@api_bp.route('/notes/<path:note_path>/comments', methods=['GET'])
def list_comments_route(note_path):
    found = _read_note(_existing_note_abs(note_path))[1]
    return jsonify({'comments': found, 'comments_revision': comments.comments_revision(found)})


@api_bp.route('/notes/<path:note_path>/comments', methods=['POST'])
def create_comment_route(note_path):
    abs_path = _existing_note_abs(note_path)
    data = request.get_json(force=True, silent=True)
    data = data if isinstance(data, dict) else {}
    quote = _comment_field(data, 'quote', comments.MAX_QUOTE)
    prefix = _comment_field(data, 'prefix', comments.MAX_PREFIX, required=False)
    text = _comment_field(data, 'text', comments.MAX_TEXT)
    if quote is None or prefix is None or text is None:
        return jsonify({'error': '"quote" and "text" are required strings within the length limits'}), 400
    comment = comments.new_comment(g.role, quote, prefix, text)
    with _write_lock:
        body, found = _read_note(abs_path)
        _write_note(abs_path, body, found + [comment])
    return jsonify({'comment': comment}), 201


def _change_comment(note_path, comment_id, change):
    """Apply `change(list, index)` to one comment. The agent token may only
    touch comments written by an agent."""
    abs_path = _existing_note_abs(note_path)
    with _write_lock:
        body, found = _read_note(abs_path)
        for index, comment in enumerate(found):
            if comment['id'] == comment_id:
                break
        else:
            return jsonify({'error': 'Comment not found: %r' % (comment_id,)}), 404
        if g.role == ROLE_AGENT and found[index]['by'] != ROLE_AGENT:
            return jsonify({'error': 'agents may only change their own comments'}), 403
        response = change(found, index)
        _write_note(abs_path, body, found)
    return response


@api_bp.route('/notes/<path:note_path>/comments/<comment_id>', methods=['PATCH'])
def update_comment_route(note_path, comment_id):
    data = request.get_json(force=True, silent=True)
    text = _comment_field(data if isinstance(data, dict) else {}, 'text', comments.MAX_TEXT)
    if text is None:
        return jsonify({'error': '"text" is required'}), 400

    def change(found, index):
        found[index]['text'] = text
        return jsonify({'comment': found[index]})

    return _change_comment(note_path, comment_id, change)


@api_bp.route('/notes/<path:note_path>/comments/<comment_id>', methods=['DELETE'])
def delete_comment_route(note_path, comment_id):
    def change(found, index):
        del found[index]
        return '', 204

    return _change_comment(note_path, comment_id, change)
