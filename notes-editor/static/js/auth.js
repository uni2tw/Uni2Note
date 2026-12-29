// Asks for the access token when the server answers 401. The server turns it
// into an HttpOnly cookie, so the token itself is never stored in the page.
window.NotesAuth = (function () {
  var pending = null; // shared by every request that hits 401 at the same time

  // Its own overlay rather than #modal-root, so it never replaces a dialog
  // that is already open.
  function showDialog(resolve) {
    var overlay = document.createElement('div');
    overlay.id = 'auth-overlay';
    overlay.innerHTML =
      '<div class="modal-backdrop">' +
      '<form class="modal-box">' +
      '<div class="modal-message">請輸入存取 token（agent.token 的內容）</div>' +
      '<input type="password" class="modal-input" autocomplete="current-password" />' +
      '<div class="auth-error"></div>' +
      '<div class="modal-actions">' +
      '<button type="submit" class="modal-btn modal-btn-ok">確定</button>' +
      '</div></form></div>';
    document.body.appendChild(overlay);

    var input = overlay.querySelector('.modal-input');
    var error = overlay.querySelector('.auth-error');
    // Keep keystrokes away from the editor's document-level shortcuts.
    overlay.addEventListener('keydown', function (e) {
      e.stopPropagation();
    });
    overlay.querySelector('form').addEventListener('submit', function (e) {
      e.preventDefault();
      var token = input.value.trim();
      if (!token) {
        return;
      }
      fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: token }),
      }).then(function (res) {
        if (res.ok) {
          overlay.remove();
          resolve();
          return;
        }
        error.textContent = res.status === 429 ? '嘗試次數過多，請 5 分鐘後再試' : 'token 不正確';
        input.select();
      }).catch(function () {
        error.textContent = '無法連線到伺服器';
      });
    });
    setTimeout(function () { input.focus(); }, 0);
  }

  function login() {
    if (!pending) {
      pending = new Promise(showDialog).then(function () {
        pending = null;
      });
    }
    return pending;
  }

  return { login: login };
})();
