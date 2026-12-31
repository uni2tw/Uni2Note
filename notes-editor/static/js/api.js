window.NotesApi = (function () {
  function request(url, options) {
    // Required by the server on cookie-authenticated writes (CSRF protection).
    options.headers = Object.assign({ 'X-Requested-With': 'uni2note' }, options.headers);
    return fetch(url, options).then(function (res) {
      if (res.status === 401) {
        return window.NotesAuth.login().then(function () {
          return request(url, options);
        });
      }
      if (res.status === 204) {
        return null;
      }
      return res.json().catch(function () {
        return {};
      }).then(function (body) {
        if (!res.ok) {
          var err = new Error((body && body.error) || ('Request failed: ' + res.status));
          err.status = res.status;
          throw err;
        }
        return body;
      });
    });
  }

  function getTree() {
    return request('api/tree', { method: 'GET' });
  }

  function createNode(parent, name, type) {
    return request('api/nodes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ parent: parent, name: name, type: type }),
    });
  }

  function updateNode(path, target) {
    return request('api/nodes/' + encodeURI(path), {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target: target }),
    });
  }

  function deleteNode(path, images) {
    var options = { method: 'DELETE' };
    if (images && images.length) {
      options.headers = { 'Content-Type': 'application/json' };
      options.body = JSON.stringify({ images: images });
    }
    return request('api/nodes/' + encodeURI(path), options);
  }

  function getNote(path) {
    return request('api/notes/' + encodeURI(path), { method: 'GET' });
  }

  function getNoteMeta(path) {
    return request('api/notes/' + encodeURI(path) + '/meta', { method: 'GET' });
  }

  function saveNote(path, blocks, expectedRevision) {
    return request('api/notes/' + encodeURI(path), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ blocks: blocks, expected_revision: expectedRevision }),
    });
  }

  function commentsUrl(path) {
    return 'api/notes/' + encodeURI(path) + '/comments';
  }

  function listComments(path) {
    return request(commentsUrl(path), { method: 'GET' });
  }

  function addComment(path, quote, prefix, text) {
    return request(commentsUrl(path), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quote: quote, prefix: prefix, text: text }),
    });
  }

  function updateComment(path, commentId, text) {
    return request(commentsUrl(path) + '/' + encodeURIComponent(commentId), {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text }),
    });
  }

  function deleteComment(path, commentId) {
    return request(commentsUrl(path) + '/' + encodeURIComponent(commentId), { method: 'DELETE' });
  }

  function versionsUrl(path) {
    return 'api/notes/' + encodeURI(path) + '/versions';
  }

  function listVersions(path) {
    return request(versionsUrl(path), { method: 'GET' });
  }

  function createVersion(path, label, blocks) {
    return request(versionsUrl(path), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ label: label, blocks: blocks }),
    });
  }

  function getVersion(path, versionId) {
    return request(versionsUrl(path) + '/' + encodeURIComponent(versionId), { method: 'GET' });
  }

  function deleteVersion(path, versionId) {
    return request(versionsUrl(path) + '/' + encodeURIComponent(versionId), { method: 'DELETE' });
  }

  function restoreVersion(path, versionId, blocks) {
    return request(versionsUrl(path) + '/' + encodeURIComponent(versionId) + '/restore', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ blocks: blocks }),
    });
  }

  function uploadImage(notePath, file) {
    var formData = new FormData();
    formData.append('file', file);
    return request('api/notes/' + encodeURI(notePath) + '/images', {
      method: 'POST',
      body: formData,
    });
  }

  function fileUrl(relPath) {
    return 'api/files/' + relPath.split('/').map(encodeURIComponent).join('/');
  }

  return {
    getTree: getTree,
    createNode: createNode,
    updateNode: updateNode,
    deleteNode: deleteNode,
    getNote: getNote,
    getNoteMeta: getNoteMeta,
    saveNote: saveNote,
    listComments: listComments,
    addComment: addComment,
    updateComment: updateComment,
    deleteComment: deleteComment,
    listVersions: listVersions,
    createVersion: createVersion,
    getVersion: getVersion,
    deleteVersion: deleteVersion,
    restoreVersion: restoreVersion,
    uploadImage: uploadImage,
    fileUrl: fileUrl,
  };
})();
