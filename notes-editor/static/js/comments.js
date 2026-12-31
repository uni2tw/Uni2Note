// Comments on note text. Underlines are drawn with the CSS Custom Highlight API,
// so the editable content is never modified; browsers without it still get the
// comment list.
window.NotesComments = (function () {
  var HIGHLIGHT_NAME = 'note-comment';
  var AUTHORS = { owner: '我', agent: 'Agent' };
  var SHOW_KEY = 'uni2note-show-comments';

  var editorEl = null;
  var buttonEl = null;
  var panelEl = null;
  var path = null;
  var comments = [];
  var revisionValue = null;
  var ranges = {}; // comment id -> Range, only for comments found on screen
  var bubble = null; // { el, ids, draft, range }
  var scheduled = false;

  function canHighlight() {
    return !!(window.CSS && window.CSS.highlights && window.Highlight);
  }

  function shown() {
    return window.localStorage.getItem(SHOW_KEY) !== '0';
  }

  function normalize(s) {
    return s.replace(/\u00a0/g, ' ');
  }

  // -- Locating commented text ------------------------------------------

  function textIndex(el) {
    var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    var nodes = [];
    var text = '';
    var node;
    while ((node = walker.nextNode())) {
      nodes.push({ node: node, start: text.length });
      text += node.nodeValue;
    }
    return { nodes: nodes, text: normalize(text) };
  }

  function rangeAt(index, start, end) {
    var range = document.createRange();
    var started = false;
    for (var i = 0; i < index.nodes.length; i++) {
      var n = index.nodes[i];
      var stop = n.start + n.node.nodeValue.length;
      if (!started && start < stop) {
        range.setStart(n.node, start - n.start);
        started = true;
      }
      if (started && end <= stop) {
        range.setEnd(n.node, end - n.start);
        return range;
      }
    }
    return null;
  }

  // The first block containing prefix + quote, else the first containing quote.
  function locate(indexes, comment) {
    var quote = normalize(comment.quote);
    var needles = [normalize(comment.prefix || '') + quote, quote];
    for (var n = 0; n < needles.length; n++) {
      for (var i = 0; i < indexes.length; i++) {
        var at = indexes[i].text.indexOf(needles[n]);
        if (at !== -1) {
          var start = at + needles[n].length - quote.length;
          return rangeAt(indexes[i], start, start + quote.length);
        }
      }
    }
    return null;
  }

  function relocate() {
    ranges = {};
    if (comments.length) {
      var indexes = Array.prototype.map.call(editorEl.querySelectorAll('.block-text'), textIndex);
      comments.forEach(function (c) {
        var range = locate(indexes, c);
        if (range) {
          ranges[c.id] = range;
        }
      });
    }
    if (canHighlight()) {
      window.CSS.highlights.delete(HIGHLIGHT_NAME);
      var found = Object.keys(ranges).map(function (id) { return ranges[id]; });
      if (found.length && shown()) {
        var highlight = new window.Highlight();
        found.forEach(function (r) { highlight.add(r); });
        window.CSS.highlights.set(HIGHLIGHT_NAME, highlight);
      }
    }
  }

  function scheduleRelocate() {
    if (scheduled) {
      return;
    }
    scheduled = true;
    window.requestAnimationFrame(function () {
      scheduled = false;
      relocate();
    });
  }

  // -- Loading ------------------------------------------------------------

  function setComments(list, rev) {
    comments = list || [];
    revisionValue = rev || null;
    buttonEl.querySelector('.btn-label').textContent = comments.length ? '註解 (' + comments.length + ')' : '註解';
    relocate();
    if (!panelEl.hidden) {
      renderPanel();
    }
  }

  function load(notePath, list, rev) {
    closeBubble();
    path = notePath;
    buttonEl.disabled = false;
    setComments(list, rev);
  }

  function clear() {
    closeBubble();
    panelEl.hidden = true;
    path = null;
    buttonEl.disabled = true;
    setComments([], null);
  }

  function setPath(notePath) {
    if (path) {
      path = notePath;
    }
  }

  function refresh() {
    var requested = path;
    if (!requested) {
      return Promise.resolve();
    }
    return window.NotesApi.listComments(requested).then(function (data) {
      if (path === requested) {
        setComments(data.comments, data.comments_revision);
      }
    });
  }

  function fail(prefix) {
    return function (err) {
      window.alert(prefix + '：' + err.message);
    };
  }

  // -- Speech bubble ------------------------------------------------------

  function element(tag, className, text) {
    var el = document.createElement(tag);
    if (className) {
      el.className = className;
    }
    if (text != null) {
      el.textContent = text;
    }
    return el;
  }

  function button(text, onClick, className) {
    var btn = element('button', className, text);
    btn.type = 'button';
    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      onClick();
    });
    return btn;
  }

  function closeBubble() {
    if (bubble) {
      bubble.el.remove();
      bubble = null;
    }
  }

  function placeBubble() {
    if (!bubble || !bubble.range) {
      return;
    }
    var rect = bubble.range.getBoundingClientRect();
    var el = bubble.el;
    var left = Math.max(8, Math.min(rect.left, window.innerWidth - el.offsetWidth - 8));
    var top = rect.bottom + 10;
    var above = top + el.offsetHeight > window.innerHeight - 8 && rect.top - 10 - el.offsetHeight > 8;
    if (above) {
      top = rect.top - 10 - el.offsetHeight;
    }
    el.classList.toggle('is-above', above);
    el.style.left = left + 'px';
    el.style.top = top + 'px';
    el.style.setProperty('--tail-left', Math.max(12, Math.min(rect.left - left + 12, el.offsetWidth - 24)) + 'px');
  }

  function openBubble(range) {
    closeBubble();
    var el = element('div', 'comment-bubble');
    // Keep editor-wide shortcuts (undo, block selection...) out of the bubble.
    el.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Escape') {
        closeBubble();
      }
    });
    document.body.appendChild(el);
    bubble = { el: el, range: range, draft: null };
    return bubble;
  }

  // A textarea with save / cancel. `save(text)` returns a promise.
  function makeForm(initial, save, cancel) {
    var form = element('div', 'comment-form');
    var input = element('textarea');
    input.rows = 3;
    input.maxLength = 5000;
    input.placeholder = '輸入註解（Ctrl+Enter 儲存）';
    input.value = initial;
    var submit = function () {
      var text = input.value.trim();
      if (!text) {
        input.focus();
        return;
      }
      save(text).then(function () {
        closeBubble();
        return refresh();
      }).catch(fail('儲存註解失敗'));
    };
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        submit();
      }
    });
    var actions = element('div', 'comment-actions');
    actions.appendChild(button('取消', cancel));
    actions.appendChild(button('儲存', submit, 'primary'));
    form.appendChild(input);
    form.appendChild(actions);
    bubble.draft = { input: input, initial: initial };
    setTimeout(function () { input.focus(); }, 0);
    return form;
  }

  function formatTime(epochSeconds) {
    var d = new Date(epochSeconds * 1000);
    var pad = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '/' + pad(d.getMonth() + 1) + '/' + pad(d.getDate())
      + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function commentHead(c) {
    var head = element('div', 'comment-head');
    head.appendChild(element('span', 'comment-author is-' + c.by, AUTHORS[c.by] || c.by));
    head.appendChild(element('span', 'comment-time', c.at ? formatTime(c.at) : ''));
    return head;
  }

  function showThread(list, range) {
    openBubble(range);
    list.forEach(function (c) {
      var item = element('div', 'comment-item');
      var body = element('div', 'comment-text', c.text);
      var head = commentHead(c);
      head.appendChild(button('修改', function () {
        item.replaceChild(makeForm(c.text, function (text) {
          return window.NotesApi.updateComment(path, c.id, text);
        }, function () {
          showThread(list, range);
        }), body);
        placeBubble();
      }));
      head.appendChild(button('刪除', function () {
        var notePath = path;
        closeBubble();
        window.NotesModal.confirm('確定刪除這則註解？此動作無法復原。').then(function (ok) {
          if (ok && path === notePath) {
            return window.NotesApi.deleteComment(notePath, c.id).then(refresh);
          }
        }).catch(fail('刪除註解失敗'));
      }));
      item.appendChild(head);
      item.appendChild(body);
      bubble.el.appendChild(item);
    });
    var first = list[0];
    bubble.el.appendChild(button('＋ 再加一則', function () {
      showNew(first.quote, first.prefix || '', range);
    }, 'comment-add'));
    placeBubble();
  }

  function showNew(quote, prefix, range) {
    var notePath = path;
    openBubble(range);
    bubble.el.appendChild(element('div', 'comment-quote', quote));
    bubble.el.appendChild(makeForm('', function (text) {
      return window.NotesApi.addComment(notePath, quote, prefix, text);
    }, closeBubble));
    placeBubble();
  }

  // Called by the editor's floating toolbar with the current selection.
  function startNew(range, textEl) {
    if (!path) {
      return;
    }
    var quote = range.toString();
    if (!textEl.classList.contains('block-text') || !quote.trim()) {
      window.alert('目前只能註解段落、清單、標題、引用內的文字。');
      return;
    }
    if (quote.length > 500) {
      window.alert('選取的文字太長，註解範圍最多 500 字。');
      return;
    }
    var before = document.createRange();
    before.setStart(textEl, 0);
    before.setEnd(range.startContainer, range.startOffset);
    showNew(quote, before.toString().slice(-20), range.cloneRange());
  }

  function commentsAt(x, y) {
    return comments.filter(function (c) {
      var range = ranges[c.id];
      return range && Array.prototype.some.call(range.getClientRects(), function (r) {
        return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
      });
    });
  }

  function onEditorClick(e) {
    if (!shown() || !window.getSelection().isCollapsed) {
      return;
    }
    var hits = commentsAt(e.clientX, e.clientY);
    if (hits.length) {
      showThread(hits, ranges[hits[0].id]);
    }
  }

  // -- Comment list panel -------------------------------------------------

  function openFromList(c) {
    panelEl.hidden = true;
    var range = ranges[c.id];
    if (range) {
      range.startContainer.parentElement.scrollIntoView({ block: 'center' });
      var sameQuote = comments.filter(function (o) {
        return o.quote === c.quote && (o.prefix || '') === (c.prefix || '');
      });
      showThread(sameQuote, range);
    } else {
      showThread([c], buttonEl); // no text to point at: hang it under the button
    }
  }

  function renderPanel() {
    panelEl.innerHTML = '';
    var head = element('div', 'versions-head');
    head.appendChild(element('span', null, '註解（' + comments.length + '）'));
    var toggle = element('label', 'comments-toggle');
    var box = element('input');
    box.type = 'checkbox';
    box.checked = shown();
    box.addEventListener('change', function () {
      window.localStorage.setItem(SHOW_KEY, box.checked ? '1' : '0');
      relocate();
    });
    toggle.appendChild(box);
    toggle.appendChild(document.createTextNode('在文章中標示'));
    head.appendChild(toggle);
    panelEl.appendChild(head);

    if (!comments.length) {
      panelEl.appendChild(element('div', 'versions-empty', '還沒有註解。選取文字後，按浮動工具列的註解按鈕。'));
      return;
    }
    comments.forEach(function (c) {
      var item = element('div', 'comment-list-item');
      item.appendChild(commentHead(c));
      item.appendChild(element('div', 'comment-quote', c.quote));
      item.appendChild(element('div', 'comment-text', c.text));
      if (!ranges[c.id]) {
        item.appendChild(element('div', 'comment-orphan', '找不到原文'));
      }
      item.addEventListener('click', function (e) {
        e.stopPropagation();
        openFromList(c);
      });
      panelEl.appendChild(item);
    });
  }

  function init(blockEditorEl, button_, panel) {
    editorEl = blockEditorEl;
    buttonEl = button_;
    panelEl = panel;
    buttonEl.disabled = true;
    buttonEl.addEventListener('click', function () {
      closeBubble();
      panelEl.hidden = !panelEl.hidden;
      if (!panelEl.hidden) {
        relocate();
        renderPanel();
      }
    });
    editorEl.addEventListener('click', onEditorClick);
    // The editor rebuilds and edits its DOM freely; follow it.
    new MutationObserver(scheduleRelocate).observe(editorEl, { childList: true, characterData: true, subtree: true });
    document.addEventListener('mousedown', function (e) {
      if (!panelEl.hidden && !panelEl.contains(e.target) && !buttonEl.contains(e.target)) {
        panelEl.hidden = true;
      }
      if (bubble && !bubble.el.contains(e.target)) {
        var draft = bubble.draft;
        // Unsaved typing is not thrown away by a stray click.
        if (!draft || draft.input.value === draft.initial) {
          closeBubble();
        }
      }
    });
    document.addEventListener('scroll', placeBubble, true);
    window.addEventListener('resize', placeBubble);
  }

  return {
    init: init,
    load: load,
    clear: clear,
    setPath: setPath,
    refresh: refresh,
    closeBubble: closeBubble,
    startNew: startNew,
    revision: function () { return revisionValue; },
  };
})();
