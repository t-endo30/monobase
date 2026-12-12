
/* タイルの見出しは「主題｜補足」を必ず「｜」で折る。build.py の
   v2_title() と同じ扱い。成り行きに任せると語の途中で割れる。 */
function titleHtml(t) {
  t = String(t == null ? '' : t);
  var i = t.indexOf('｜');
  if (i < 0) return t;
  return '<span class="tt-main">' + t.slice(0, i).trim() + '</span>' +
         '<span class="tt-sub">' + t.slice(i + 1).trim() + '</span>';
}
/* ============================================================
   サイト内検索（クライアントサイド）
   search.json を読み込み、キーワード + カテゴリ + タグで絞り込む。
   入力内容はサーバーに送信されない。
   ============================================================ */
(function () {
  'use strict';

  var input   = document.getElementById('searchInput');
  var clear   = document.getElementById('searchClear');
  var results = document.getElementById('searchResults');
  var empty   = document.getElementById('searchEmpty');
  var status  = document.getElementById('searchStatus');
  var catBox  = document.getElementById('catChips');
  var tagBox  = document.getElementById('tagChips');
  var catGrp  = document.getElementById('catGroup');
  var tagGrp  = document.getElementById('tagGroup');
  if (!input || !results) return;

  var DATA = [];
  var activeCats = [];
  var activeTags = [];

  /* ---- 正規化：全角→半角、カタカナ→ひらがな、大文字→小文字 ---- */
  function norm(s) {
    return String(s || '')
      .toLowerCase()
      .replace(/[Ａ-Ｚａ-ｚ０-９]/g, function (c) {
        return String.fromCharCode(c.charCodeAt(0) - 0xFEE0);
      })
      .replace(/[ァ-ン]/g, function (c) {
        return String.fromCharCode(c.charCodeAt(0) - 0x60);
      })
      .replace(/[　\s]+/g, ' ')
      .trim();
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function thumbUrl(src) {
    src = String(src || '');
    /* 商品画像は絶対URLで格納される。絶対URLに ./ を足すと
       monobase.site/https://... になり、検索結果だけ画像が壊れる。 */
    if (/^(?:https?:)?\/\//i.test(src) || src.charAt(0) === '/') return src;
    return './' + src.replace(/^\.\//, '');
  }

  /* ---- スコアリング：タイトル一致を最優先 ---- */
  function score(item, terms) {
    if (!terms.length) return 1;
    var title = norm(item.title);
    var text  = norm(item.title + ' ' + item.excerpt + ' ' + item.desc + ' ' +
                     item.tags.join(' ') + ' ' + item.catLabel);
    var total = 0;
    for (var i = 0; i < terms.length; i++) {
      var t = terms[i];
      if (text.indexOf(t) === -1) return 0;      /* AND 検索 */
      total += 1;
      if (title.indexOf(t) !== -1) total += 3;
      if (item.tags.some(function (x) { return norm(x).indexOf(t) !== -1; })) total += 2;
    }
    return total;
  }

  function highlight(text, terms) {
    var out = esc(text);
    terms.forEach(function (t) {
      if (!t) return;
      try {
        var re = new RegExp('(' + t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'gi');
        out = out.replace(re, '<mark class="hit">$1</mark>');
      } catch (e) { /* 無効な正規表現は無視 */ }
    });
    return out;
  }

  /* 星は5つぶんの文字を切り出して作る（build.py の stars() と同じ考え方） */
  function starStr(n) {
    n = Math.round(Number(n) || 0);
    return '★★★★★☆☆☆☆☆'.slice(5 - n, 10 - n);
  }

  /* build.py の card_stats() と同じ表示。検索結果も、一覧・ランキング・
     ホームの横長タイルと同じ価格／評価の行にする。 */
  function jpDate(d) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
    return m ? m[1] + '年' + Number(m[2]) + '月' + Number(m[3]) + '日' : String(d || '');
  }
  function statsHtml(st) {
    st = st || {};
    var cls = 'card-stats' + (st.r ? '' : ' is-no-rating') + (st.p ? '' : ' is-no-price');
    var out = '';
    if (st.p) {
      out += '<span class="cs-price">¥' + Number(st.p).toLocaleString('ja-JP') + '</span>';
      if (st.s) out += '<span class="cs-ship">送料込</span>';
    }
    if (st.n) {
      if (st.r) out += '<span class="cs-star">★' + Number(st.r).toFixed(2) + '</span>';
      out += '<span class="cs-rv"><span class="cs-n">' +
        '口コミ' + Number(st.n).toLocaleString('ja-JP') + '件</span></span>';
    }
    return '<span class="' + cls + '">' + out + '</span>';
  }

  function dotDate(d) {
    d = String(d || '').slice(0, 10);
    return d.length === 10 ? esc(d).replace(/-/g, '.') : '';
  }

  /* 行の形は build.py の v2_row() と同じ（.row-item）にそろえてある。
     一覧・ランキングと見た目が一致し、記事タイルの実装がひとつで済む。 */
  function cardHtml(item, terms) {
    var catch_ = '<p>' + (item.excerpt ? highlight(item.excerpt, terms) : '') + '</p>';
    return '' +
      '<a class="row-item" href="./' + esc(item.url) + '"' +
        ' data-cat="' + esc(item.cat || '') + '" data-slug="' + esc(item.slug || '') +
        '" data-date="' + esc(item.date || '') + '"' +
        ' data-price="' + ((item.st || {}).p || '') + '"' +
        ' data-rating="' + ((item.st || {}).r || '') + '"' +
        ' data-reviews="' + ((item.st || {}).n || '') + '"' +
        ' data-cons="' + ((item.cons || []).length ? '1' : '') + '"' +
        ' data-audience="' + esc((item.audience || []).join(' ')) + '">' +
      '<span class="thumb">' +
          '<img src="' + esc(thumbUrl(item.thumb)) + '" alt="' + esc(item.title) + '" loading="lazy" decoding="async">' +
        '</span>' +
        '<span class="card-flags" aria-hidden="true"></span>' +
        '<span class="row-body">' +
          '<h3>' + titleHtml(highlight(item.title, terms)) + '</h3>' +
          statsHtml(item.st) +
          catch_ +
          '<span class="card-badges">' +
            '<span class="card-cat-out">&nbsp;' + esc(item.catLabel) + '&nbsp;</span>' +
            (item.proof ? '<span class="card-proof" title="メーカー公式資料・個別商品ページ・レビュー本文を確認済み">&nbsp;出典確認済み&nbsp;</span>' : '') +
          '</span>' +
          '<span class="row-meta"><span class="meta">' +
            esc(jpDate(item.date)) +
          '</span><span class="card-views" hidden></span></span>' +
        '</span>' +
      '</a>';
  }

  /* ---- 検索したら、結果の位置まで画面を送る ----
     入力欄に留まったままだと、スマホではキーボードに隠れて
     結果が出たのかどうかが分からない。件数の行を画面の上に出す。 */
  function stickyTop() {
    var h = 0;
    ['.v2-header', '.tab-bar'].forEach(function (sel) {
      var el = document.querySelector(sel);
      if (!el) return;
      var pos = getComputedStyle(el).position;
      if (pos === 'sticky' || pos === 'fixed') h += el.offsetHeight;
    });
    return h + 12;
  }

  function scrollToResults() {
    var target = status || results;
    if (!target) return;
    var y = target.getBoundingClientRect().top + window.pageYOffset - stickyTop();
    window.scrollTo({ top: Math.max(0, y), behavior: 'smooth' });
  }

  /* ---- カテゴリー・タグの開閉 ----
     タグは数が多いので、検索したら畳んで結果を前に出す。
     何を選んでいるかは、畳んでいるあいだ見出しの横に件数で出す。 */
  function setOpen(grp, open) {
    if (!grp) return;
    grp.classList.toggle('is-open', open);
    var btn = grp.querySelector('.chip-toggle');
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  function catLabel(key) {
    var btn = catBox && catBox.querySelector('[data-cat="' + key + '"]');
    return btn ? btn.textContent.trim() : key;
  }

  function updatePicked(grp, list) {
    if (!grp) return;
    var el = grp.querySelector('.chip-picked');
    if (!el) return;
    /* カテゴリーは1つだけなので、件数ではなく名前を出す */
    el.textContent = !list.length ? ''
      : (grp === catGrp ? catLabel(list[0]) : list.length + '件選択中');
    el.hidden = list.length === 0;
  }

  function bindToggle(grp) {
    if (!grp) return;
    var btn = grp.querySelector('.chip-toggle');
    if (!btn) return;
    btn.addEventListener('click', function () {
      setOpen(grp, !grp.classList.contains('is-open'));
    });
  }
  bindToggle(catGrp);
  bindToggle(tagGrp);

  /* 検索の条件に応じて畳む。
     畳むのは「何も選んでいない枠」だけ。選んでいる枠を隠すと、
     何で絞り込んでいるのかが分からなくなるため、開いたまま残す。
     ・キーワードだけで検索した   → 両方たたむ
     ・カテゴリーで絞り込んだ     → タグは開いたまま（そのカテゴリーの
                                     タグだけを全部出すので、続けて選べる）
     ・タグで絞り込んだ           → カテゴリーをたたむ
     ・両方選んだ                 → 両方とも開いたまま */
  function collapseForSearch() {
    if (!input.value.trim() && !activeCats.length && !activeTags.length) return;
    setOpen(catGrp, activeCats.length > 0);
    setOpen(tagGrp, activeTags.length > 0 || activeCats.length > 0);
  }

  /* ---- カテゴリーに合わせてタグを絞る ----
     カテゴリーを選んだら、そのカテゴリーの記事に付いているタグだけを
     記事数の多い順に並べ、高さの制限（内部スクロール）を外して出す。
     出すのは2本以上の記事に付いたタグだけで、残りは「もっと見る」で
     開く（2026-09-29、ユーザー判断）。選んでいるタグは1本だけのもので
     も隠さない。2本以上のタグが1つも無いカテゴリーは初めから全部出す。
     外したら元の並び（名前順）・元の高さに戻す。
     選んでいたタグが新しいカテゴリーに無いときは外す（残すと必ず0件）。 */
  var MIN_TAG_ARTICLES = 2;
  var tagMore = document.getElementById('tagMore');
  var tagsExpanded = false;
  var catTags = {};
  try { catTags = JSON.parse(tagBox && tagBox.getAttribute('data-cat-tags') || '{}'); }
  catch (e) { catTags = {}; }
  var tagChipsAll = tagBox ? Array.prototype.slice.call(tagBox.querySelectorAll('.chip')) : [];
  var byTag = {};
  tagChipsAll.forEach(function (c) { byTag[c.getAttribute('data-tag')] = c; });
  function syncTags() {
    if (!tagBox) return;
    var cat = activeCats[0];
    var list = cat ? (catTags[cat] || []) : null;
    /* タグの欄は、カテゴリーを選ぶまで出さない（2026-09-29、ユーザー判断。
       800個超のタグが名前順に並ぶだけで、選ぶ手がかりにならないため）。
       URL でタグだけ指定して開かれたときは、選択を外せるよう全タグで出す。 */
    if (tagGrp) tagGrp.hidden = !cat && !activeTags.length;
    if (!list) {
      tagChipsAll.forEach(function (c) { c.hidden = false; tagBox.appendChild(c); });
      tagBox.classList.add('is-scroll');
      if (tagMore) tagMore.hidden = true;
      return;
    }
    var count = {};
    list.forEach(function (x) { count[x[0]] = x[1]; });
    for (var i = activeTags.length - 1; i >= 0; i--) {
      if (!(activeTags[i] in count)) {
        var off = byTag[activeTags[i]];
        if (off) off.classList.remove('is-active');
        activeTags.splice(i, 1);
      }
    }
    var many = list.filter(function (x) { return x[1] >= MIN_TAG_ARTICLES; }).length;
    var showAll = tagsExpanded || many === 0;
    var rest = 0;
    tagChipsAll.forEach(function (c) {
      var t = c.getAttribute('data-tag');
      if (!(t in count)) { c.hidden = true; return; }
      var major = count[t] >= MIN_TAG_ARTICLES || activeTags.indexOf(t) !== -1;
      if (!major) rest++;
      c.hidden = !major && !showAll;
    });
    list.forEach(function (x) { if (byTag[x[0]]) tagBox.appendChild(byTag[x[0]]); });
    tagBox.classList.remove('is-scroll');
    tagBox.scrollTop = 0;
    if (tagMore) {
      tagMore.hidden = many === 0 || rest === 0;
      tagMore.textContent = tagsExpanded ? '閉じる' : 'もっと見る（ほか' + rest + '個）';
      tagMore.setAttribute('aria-expanded', tagsExpanded ? 'true' : 'false');
    }
  }
  if (tagMore) {
    tagMore.addEventListener('click', function () {
      tagsExpanded = !tagsExpanded;
      syncTags();
    });
  }

  function render() {
    var q = norm(input.value);
    var terms = q ? q.split(' ').filter(Boolean) : [];

    var hits = DATA
      .filter(function (it) {
        if (activeCats.length && activeCats.indexOf(it.cat) === -1) return false;
        if (activeTags.length && !activeTags.every(function (t) { return it.tags.indexOf(t) !== -1; })) return false;
        return true;
      })
      .map(function (it) { return { it: it, s: score(it, terms) }; })
      .filter(function (r) { return r.s > 0; })
      .sort(function (a, b) {
        if (b.s !== a.s) return b.s - a.s;
        return a.it.date < b.it.date ? 1 : -1;
      });

    var cond = [];
    if (terms.length) cond.push('「' + input.value.trim() + '」');
    if (activeCats.length) cond.push('カテゴリー：' + catLabel(activeCats[0]));
    if (activeTags.length) cond.push('タグ：' + activeTags.join('・'));

    /* 条件を入れていないうちは、記事を並べない。
       検索の画面に全記事が出ていると、一覧との違いが分からなくなるため。 */
    updatePicked(catGrp, activeCats);
    updatePicked(tagGrp, activeTags);

    if (!cond.length) {
      results.innerHTML = '';
      empty.hidden = true;
      status.textContent = 'キーワードを入れるか、カテゴリーを選んでください。';
      history.replaceState(null, '', location.pathname);
      return;
    }

    updatePicked(catGrp, activeCats);
    updatePicked(tagGrp, activeTags);
    results.innerHTML = hits.map(function (r) { return cardHtml(r.it, terms); }).join('');
    empty.hidden = hits.length > 0;
    status.textContent = cond.join(' / ') + ' の検索結果：' + hits.length + '件';

    /* URL に検索条件を反映（リロード・共有できるように） */
    var params = new URLSearchParams();
    if (input.value.trim()) params.set('q', input.value.trim());
    if (activeCats.length) params.set('cat', activeCats.join(','));
    if (activeTags.length) params.set('tag', activeTags.join(','));
    var qs = params.toString();
    history.replaceState(null, '', qs ? '?' + qs : location.pathname);
  }

  /* single を立てた枠は1つしか選べない。記事のカテゴリーは1本につき
     1つなので、2つ選ぶと結果が必ず0件になってしまう。
     押し直したものに入れ替え、同じものをもう一度押したら解除する。 */
  function bindChips(box, list, key, single) {
    if (!box) return;
    box.addEventListener('click', function (ev) {
      var btn = ev.target.closest('.chip');
      if (!btn) return;
      var val = btn.getAttribute(key);
      var on = list.indexOf(val) !== -1;
      if (single) {
        list.length = 0;
        Array.prototype.forEach.call(box.querySelectorAll('.chip.is-active'),
          function (c) { c.classList.remove('is-active'); });
        if (!on) { list.push(val); btn.classList.add('is-active'); }
      } else if (on) {
        list.splice(list.indexOf(val), 1);
        btn.classList.remove('is-active');
      } else {
        list.push(val);
        btn.classList.add('is-active');
      }
      if (box === catBox) { tagsExpanded = false; syncTags(); }
      render();
      collapseForSearch();
      /* カテゴリーを選んだときは結果へ送らない。続けてタグを選べるよう、
         絞り込んだタグの並びを見せたままにする */
      if (box !== catBox || !list.length) scrollToResults();
    });
  }
  bindChips(catBox, activeCats, 'data-cat', true);
  bindChips(tagBox, activeTags, 'data-tag', false);

  /* ---- 入力（デバウンス） ---- */
  var timer = null;
  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(render, 150);
  });

  /* Enter（スマホの「検索」）で確定。キーボードを閉じてから結果へ送る。
     入力のたびに動かすと、打っている最中に画面が跳ねてしまう。 */
  input.form && input.form.addEventListener('submit', function (ev) {
    ev.preventDefault();
  });
  input.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Enter') return;
    ev.preventDefault();
    clearTimeout(timer);
    render();
    collapseForSearch();
    input.blur();
    scrollToResults();
  });

  if (clear) {
    clear.addEventListener('click', function () {
      input.value = '';
      activeCats.length = 0;
      activeTags.length = 0;
      Array.prototype.forEach.call(document.querySelectorAll('.chip.is-active'), function (c) {
        c.classList.remove('is-active');
      });
      syncTags();
      render();
      setOpen(catGrp, true);
      setOpen(tagGrp, true);
      input.focus();
    });
  }

  /* ---- 起動：URLパラメータを復元 ---- */
  fetch('./search.json')
    .then(function (r) { return r.json(); })
    .then(function (json) {
      DATA = json;
      var params = new URLSearchParams(location.search);
      if (params.get('q')) input.value = params.get('q');
      /* カテゴリーは1つだけ。古いURLに2つ以上入っていても先頭だけ使う */
      (params.get('cat') || '').split(',').filter(Boolean).slice(0, 1).forEach(function (c) {
        var btn = catBox && catBox.querySelector('[data-cat="' + c + '"]');
        if (btn) { btn.classList.add('is-active'); activeCats.push(c); }
      });
      (params.get('tag') || '').split(',').filter(Boolean).forEach(function (t) {
        var btn = tagBox && tagBox.querySelector('[data-tag="' + CSS.escape(t) + '"]');
        if (btn) { btn.classList.add('is-active'); activeTags.push(t); }
      });
      syncTags();
      render();
      if (location.search) { collapseForSearch(); scrollToResults(); }
    })
    .catch(function () {
      status.textContent = '検索インデックスを読み込めませんでした。ページを再読み込みしてください。';
    });
})();
