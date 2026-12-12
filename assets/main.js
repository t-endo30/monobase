
/* タイルの見出しは「主題｜補足」を必ず「｜」で折る。build.py の
   v2_title() と同じ扱い。成り行きに任せると語の途中で割れる。 */
function titleHtml(t) {
  t = String(t == null ? '' : t);
  var i = t.indexOf('｜');
  if (i < 0) return t;
  return '<span class="tt-main">' + t.slice(0, i).trim() + '</span>' +
         '<span class="tt-sub">' + t.slice(i + 1).trim() + '</span>';
}
/* 家族閲覧モードなどの一時的なクエリは、共有URLには持ち出さない。 */
function mbShareUrl(url) {
  try {
    var u = new URL(url || location.href, location.href);
    u.searchParams.delete('preview');
    return u.href;
  } catch (e) {
    return url || location.href;
  }
}
/* 一覧タイルに出す価格・★の行。build.py の card_stats() と同じ形を組む。
   ランキングと今日のピックアップは JS で組み直すので、ここでも同じ形が
   要る。片方だけ直すと一覧とランキングで表記がずれるため、変えるときは
   build.py 側も一緒に直すこと。
   中身が空でも枠は必ず返す（スマホの一覧は写真の右に「日付／見出し／
   価格／一言」を積む組み方で、価格のある記事だけ背が高くなるとタイルの
   高さがばらばらに見える）。 */
/* 記事タイル1枚ぶんのHTML。build.py の v2_card() と同じ形にそろえてある。
   今日のピックアップと予算で探す枠は、どちらもJSで中身を差し替えるので、
   組み立てはここ1か所にまとめる。
   is-shop と data-shop / data-asin を落とすと、モールの写真が
   object-fit:cover で切り取られ（規約が改変を認めていない）、台紙の
   見た目も新着とずれるので、必ず一緒に組むこと。
   渡すのは build.py が data-pool に入れた形（u/t/x/c/k/s/d/th/sh/sp/as/st）。 */
function cardHtml(a) {
  function esc(t) {
    return String(t == null ? '' : t)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  var tcls = a.sh ? ' is-shop' : '';
  var tattr = (a.sh && a.sp ? ' data-shop="' + esc(a.sp) + '"' : '') +
              (a.as ? ' data-asin="' + esc(a.as) + '"' : '');
  var st = a.st || {};
  return '<a class="card is-b-tile" href="' + esc(a.u) + '"' +
    ' data-cat="' + esc(a.k) + '" data-slug="' + esc(a.s) + '"' +
    ' data-date="' + esc(a.d) + '"' +
    ' data-price="' + (st.p || '') + '" data-rating="' + (st.r || '') + '"' +
    ' data-reviews="' + (st.n || '') + '" data-cons="' + (a.cn ? '1' : '') + '"' +
    ' data-audience="' + esc((a.au || []).join(' ')) + '">' +
    '<span class="card-thumb' + tcls + '"' + tattr + '>' +
      '<img src="' + esc(a.th) + '" alt="' + esc(a.t) + '" loading="lazy" decoding="async"></span>' +
    '<span class="card-flags" aria-hidden="true"></span>' +
    '<span class="card-cat-label">' + esc(a.c) + '</span>' +
    '<span class="card-title">' + titleHtml(a.t) + '</span>' +
    '<span class="card-note">' + esc(a.x) + '</span>' +
    '<span class="card-bottom">' + statsHtml(a.st) +
      '<span class="card-date">' + esc(jpDateShort(a.d)) + '</span>' +
    '</span>' +
    '</a>';
}
function jpDate(d) {
  var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
  return m ? m[1] + '年' + Number(m[2]) + '月' + Number(m[3]) + '日' : String(d || '');
}
function jpDateShort(d) {
  var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
  return m ? Number(m[2]) + '月' + Number(m[3]) + '日' : String(d || '');
}
function statsHtml(d) {
  var b = '';
  if (!d) d = {};
  var cls = 'card-stats' + (d.r ? '' : ' is-no-rating') + (d.p ? '' : ' is-no-price');
  if (d.p) {
    b += '<span class="cs-price">¥' + Number(d.p).toLocaleString('en-US') + '</span>';
  }
  if (d.n) {
    var star = d.r ? '<span class="cs-star">★' + Number(d.r).toFixed(2) + '</span>' : '';
    b += '<span class="cs-rv">' + star +
         '<span class="cs-n">口コミ' + Number(d.n).toLocaleString('en-US') + '件</span></span>';
  }
  return '<span class="' + cls + '">' + b + '</span>';
}
/* ============================================================
   重ねて出すものを開いているあいだ、背面のスクロールを止める
   ------------------------------------------------------------
   overflow:hidden にすると、PCではスクロールバーが消えたぶん
   ページ全体が横に広がって見える（画面サイズが変わったように見える）。
   消える幅と同じだけ余白を足して、位置が動かないようにする。
   ============================================================ */
window.mbLockScroll = function (on, cls) {
  var b = document.body;
  if (on) {
    var gap = window.innerWidth - document.documentElement.clientWidth;
    if (gap > 0) b.style.paddingRight = gap + 'px';
    b.classList.add(cls);
  } else {
    b.classList.remove(cls);
    if (!b.classList.contains('is-cat-open')
        && !b.classList.contains('is-policy-open')) {
      b.style.paddingRight = '';
    }
  }
};

/* ============================================================
   iPhone（iOS Safari）で押したときの動きを効かせる
   ------------------------------------------------------------
   iOS Safari は :active を、その要素かページのどこかに「触れたことを
   受け取る人」がいないと当てない。PCのスマホ表示（Chrome の端末
   エミュレータ）では当たるのに実機の iPhone だけ沈まない、という
   食い違いはこれが原因。空の touchstart をひとつ置くと当たるようになる。
   もうひとつ、iOS は body に cursor:pointer が無い要素を「押せるもの」と
   見なさないことがあるので、CSS 側でも指定してある。
   ============================================================ */
document.addEventListener('touchstart', function () {}, { passive: true });

(function () {
  'use strict';

  /* ---- ハンバーガーメニュー ----
     新デザインの引き出しは #drawer を data-open で開け閉めする。
     開いているあいだは背後の本文を動かさない（閉じたときに、読んでいた
     位置を見失わないようにするため）。 */
  var toggle = document.getElementById('navToggle');
  var drawer = document.getElementById('drawer');
  var scrim = document.getElementById('drawerScrim');
  if (!toggle || !drawer) return;

  function setOpen(open) {
    drawer.setAttribute('data-open', String(open));
    if (scrim) scrim.setAttribute('data-open', String(open));
    toggle.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-label', open ? 'メニューを閉じる' : 'メニューを開く');
    document.body.style.overflow = open ? 'hidden' : '';
  }
  function isOpen() { return drawer.getAttribute('data-open') === 'true'; }

  toggle.addEventListener('click', function () { setOpen(!isOpen()); });

  /* 引き出しの中のリンクを押したら閉じる */
  drawer.addEventListener('click', function (ev) {
    if (ev.target.closest('a')) setOpen(false);
  });

  /* 引き出しの外（下に敷いた膜）を押したら閉じる。
     膜は引き出しの下だけを覆うので、ヘッダーのハンバーガー自身は
     いつもどおり押せる（開いているときは、それが閉じる操作になる） */
  if (scrim) scrim.addEventListener('click', function () { setOpen(false); });

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && isOpen()) setOpen(false);
  });

  /* PC幅に戻したときは閉じた状態に戻す */
  window.addEventListener('resize', function () {
    if (window.innerWidth >= 861 && isOpen()) setOpen(false);
  });
})();

(function () {
  'use strict';

  /* ---- スクロール連動：スマホ下部バー（C案）/ トップへ戻る ----
     下部バーは、結論（購入前の確認ボックス）をスクロールで過ぎた
     後だけ出す。まとめ・フッター付近では消し、確認ボックスが
     見えている間も出さない。×で閉じたらその記事では再表示しない。
     ボタンは販売ページではなく #buy-confirm へ戻す。 */
  var sticky = document.getElementById('stickyCta');
  var toTop = document.getElementById('toTop');
  var footer = document.querySelector('.v2-footer, .site-footer');
  if (!toTop) return;
  var ticking = false;
  var stickyClosed = false;
  var stickyKey = sticky ? 'mb-sticky-closed-' + (sticky.getAttribute('data-slug') || location.pathname) : '';
  try { stickyClosed = !!(stickyKey && window.localStorage.getItem(stickyKey)); } catch (e) {}
  if (sticky) {
    var closeBtn = sticky.querySelector('.sticky-cta-close');
    if (closeBtn) closeBtn.addEventListener('click', function () {
      stickyClosed = true;
      try { window.localStorage.setItem(stickyKey, '1'); } catch (e) {}
      sticky.classList.remove('is-visible');
      sticky.hidden = true;
      document.body.classList.remove('has-sticky-bar');
    });
  }

  function onScroll() {
    var y = window.pageYOffset || document.documentElement.scrollTop;
    var showAfter = 500;

    if (sticky) {
      var confirmBox = document.getElementById('buy-confirm');
      var conclusion = document.getElementById('sec-conclusion');
      var pastConfirm = !!(confirmBox &&
        confirmBox.getBoundingClientRect().bottom < 0);
      var nearEnd = false;
      if (conclusion) {
        nearEnd = conclusion.getBoundingClientRect().top < window.innerHeight;
      }
      if (!nearEnd && footer) {
        nearEnd = footer.getBoundingClientRect().top < window.innerHeight;
      }
      var boxVisible = false;
      var boxes = document.querySelectorAll('.buy-confirm');
      for (var i = 0; i < boxes.length; i++) {
        var r = boxes[i].getBoundingClientRect();
        if (r.bottom > 0 && r.top < window.innerHeight) { boxVisible = true; break; }
      }
      var show = !stickyClosed && window.innerWidth <= 860 &&
        pastConfirm && !nearEnd && !boxVisible;
      if (show) {
        sticky.hidden = false;
        /* hidden を外した直後に is-visible を付けると遷移が効かない
           環境があるため、次フレームで付ける */
        window.requestAnimationFrame(function () {
          if (!stickyClosed) sticky.classList.add('is-visible');
        });
        document.body.classList.add('has-sticky-bar');
      } else {
        sticky.classList.remove('is-visible');
        document.body.classList.remove('has-sticky-bar');
      }
    }

    if (y > showAfter) {
      toTop.classList.add('is-visible');
    } else {
      toTop.classList.remove('is-visible');
    }
    ticking = false;
  }

  window.addEventListener('scroll', function () {
    if (!ticking) {
      window.requestAnimationFrame(onScroll);
      ticking = true;
    }
  }, { passive: true });
  window.addEventListener('resize', onScroll);

  onScroll();

  toTop.addEventListener('click', function () {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
})();

/* ============================================================
   スクロール表示アニメーション + ヘッダーの引き締め
   ============================================================ */
(function () {
  'use strict';

  /* 端末の「動きを減らす」設定は見ない（サイト運営者の指定）。
     iOS の「視差効果を減らす」を入れている人が多く、その端末だけ
     何も動かなくなるため、設定にかかわらず動かす。 */
  var reduce = false;
  var targets = document.querySelectorAll('.reveal');

  /* アニメが終わったら reveal 関連のクラスを外す。
     こうしないと animation の fill が transform を保持し続け、
     :hover のリフトなど、ふだんの動きが効かなくなる。 */
  function settle(el) {
    el.classList.remove('reveal', 'is-in');
    el.style.transitionDelay = '';
    el.style.animationDelay = '';
  }

  if (reduce || !('IntersectionObserver' in window)) {
    Array.prototype.forEach.call(targets, function (el) { settle(el); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        var el = en.target;
        /* 同じ行のカードを少しずつ遅らせて、順に現れるようにする */
        var i = Array.prototype.indexOf.call(el.parentNode.children, el);
        el.style.animationDelay = Math.min(i % 3, 2) * 70 + 'ms';
        el.classList.add('is-in');
        el.addEventListener('animationend', function () { settle(el); }, { once: true });
        /* animationend が来ない場合の保険 */
        setTimeout(function () { settle(el); }, 900);
        io.unobserve(el);
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.06 });

    Array.prototype.forEach.call(targets, function (el) { io.observe(el); });

    /* 画面内・画面より上にある要素は、その場で表示してしまう。
       目次リンクやアンカー付きURLで一気にスクロールすると、
       IntersectionObserver が反応しないまま通り過ぎた要素が
       透明のまま残るため、スクロールのたびに取りこぼしを拾う。 */
    var pending = Array.prototype.slice.call(targets);
    var sweeping = false;
    function sweep() {
      sweeping = false;
      pending = pending.filter(function (el) {
        if (!el.classList.contains('reveal') || el.classList.contains('is-in')) return false;
        if (el.getBoundingClientRect().top < window.innerHeight) {
          el.classList.add('is-in');
          el.addEventListener('animationend', function () { settle(el); }, { once: true });
          setTimeout(function () { settle(el); }, 900);
          io.unobserve(el);
          return false;
        }
        return true;
      });
      /* 出すものが尽きたら、スクロールのたびの走査をやめる */
      if (!pending.length) {
        window.removeEventListener('scroll', queueSweep);
        window.removeEventListener('hashchange', queueSweep);
        window.removeEventListener('resize', queueSweep);
      }
    }
    function queueSweep() {
      if (sweeping) return;
      sweeping = true;
      window.requestAnimationFrame(sweep);
    }
    window.addEventListener('scroll', queueSweep, { passive: true });
    window.addEventListener('hashchange', queueSweep);
    window.addEventListener('resize', queueSweep);
    sweep();
  }

  /* ---- ヘッダーの引き締め ----
     スマホはタブバーの位置がヘッダーの高さに連動しており、
     スクロールのたびに大きさが変わると画面がガクつく／指の位置が
     ずれる原因になるため、この演出はPC幅（900px以上）だけにする。 */
  var header = document.querySelector('.v2-header');
  if (!header) return;
  var ticking = false;
  function onScroll() {
    var isDesktop = window.matchMedia && window.matchMedia('(min-width:900px)').matches;
    header.classList.toggle('is-shrunk', isDesktop && (window.pageYOffset || 0) > 80);
    ticking = false;
  }
  window.addEventListener('scroll', function () {
    if (!ticking) { window.requestAnimationFrame(onScroll); ticking = true; }
  }, { passive: true });
  onScroll();
})();


/* ============================================================
   横スクロールする表：右端まで見たらグラデーションを消す
   ============================================================ */
(function () {
  'use strict';
  var tables = document.querySelectorAll('.table-scroll');
  if (!tables.length) return;
  Array.prototype.forEach.call(tables, function (el) {
    function update() {
      var end = el.scrollLeft + el.clientWidth >= el.scrollWidth - 4;
      el.classList.toggle('is-end', end || el.scrollWidth <= el.clientWidth);
    }
    el.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    update();
  });
})();

/* ============================================================
   セール告知：期間内だけヘッダーの下に表示する
   ------------------------------------------------------------
   Amazon・楽天・Yahoo!ともセール日程を機械的に配信していないため、
   公式発表された確定日程を content/sales.json に登録しておき、
   表示するかどうかは閲覧時点の日時でここが判断する
   （期間の開始・終了に再ビルドは不要）。
   ============================================================ */
(function () {
  'use strict';
  var box = document.getElementById('saleNotice');
  var text = document.getElementById('saleText');
  if (!box || !text) return;

  var items;
  try { items = JSON.parse(box.getAttribute('data-sales') || '[]'); }
  catch (e) { return; }
  if (!items.length) return;

  /* start/end は日時（2026-12-18T00:00:00+09:00）でも日付だけでもよい */
  function parse(v, endOfDay) {
    if (!v) return new Date(NaN);
    return new Date(v.indexOf('T') >= 0 ? v
                    : v + (endOfDay ? 'T23:59:59+09:00' : 'T00:00:00+09:00'));
  }

  var now = new Date();
  var live = items.filter(function (s) {
    var st = parse(s.start, false);
    var en = parse(s.end, true);
    return !isNaN(st) && !isNaN(en) && now >= st && now <= en;
  });
  if (!live.length) return;          /* セール期間外は何も出さない */

  /* 3モール共通の自作バナーとして出す。公式ロゴやキービジュアルは
     使わず、モール名・セール名・期間の文字と、モールごとの色の
     アクセントだけで組む（見た目は style-v2.css の .sale-banner）。
     同時期に複数のセールが重なったら全部並べる。 */
  box.classList.add('is-sale-banner');
  text.classList.add('sale-banners');

  /* セール名からモールを判定し、表示用のモール名とセール名に分ける。
     例:「楽天スーパーSALE」→ 楽天市場 / スーパーSALE */
  function mallOf(name) {
    var n = String(name || '');
    if (/^Amazon/i.test(n)) {
      return { key: 'is-amazon', mall: 'Amazon',
               title: n.replace(/^Amazon[\s　]*/i, '') || n };
    }
    if (n.indexOf('楽天') === 0) {
      return { key: 'is-rakuten', mall: '楽天市場',
               title: n.replace(/^楽天[\s　]*/, '') || n };
    }
    if (/^Yahoo/i.test(n)) {
      return { key: 'is-yahoo', mall: 'Yahoo!ショッピング',
               title: n.replace(/^Yahoo!?\s*ショッピング[\s　]*/i, '') || n };
    }
    return { key: '', mall: 'SALE', title: n };
  }

  function md(d) {
    return (d.getMonth() + 1) + '月' + d.getDate() + '日（' +
      '日月火水木金土'.charAt(d.getDay()) + '）';
  }
  function hm(d) {
    return d.getHours() + ':' + ('0' + d.getMinutes()).slice(-2);
  }
  /* 開始が0時ちょうどなら時刻は出さない。終了は23:59なら日付だけ、
     1:59のような時刻なら「1:59まで」と出す。 */
  function period(s) {
    var st = parse(s.start, false);
    var en = parse(s.end, true);
    var from = md(st) + (hm(st) === '0:00' ? '' : ' ' + hm(st));
    var to = md(en) + (hm(en) === '23:59' ? 'まで' : ' ' + hm(en) + 'まで');
    return from + ' 〜 ' + to;
  }

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt) e.textContent = txt;
    return e;
  }

  live.forEach(function (s) {
    var m = mallOf(s.name);
    var banner;
    if (s.url) {
      banner = el('a', 'sale-banner ' + m.key);
      banner.href = s.url;
      banner.target = '_blank';
      banner.rel = s.affiliate ? 'nofollow sponsored noopener' : 'noopener';
    } else {
      banner = el('span', 'sale-banner ' + m.key);
    }

    var body = el('span', 'sale-banner-body');
    var mallRow = el('span', 'sale-banner-mall');
    mallRow.appendChild(el('span', 'sale-live', '開催中'));
    mallRow.appendChild(el('span', 'sale-mall-name', m.mall));
    /* アフィリエイトリンク（Amazon）のバナーには、広告だと分かる
       よう PR を付ける（ステマ規制の対応）。通常リンクだけの
       バナーには付けない。 */
    if (s.affiliate) mallRow.appendChild(el('span', 'sale-pr', 'PR'));
    body.appendChild(mallRow);
    body.appendChild(el('span', 'sale-banner-title', m.title));
    body.appendChild(el('span', 'sale-banner-period',
      period(s) + (s.note ? '　' + s.note : '')));
    banner.appendChild(body);

    if (s.url) {
      var cta = el('span', 'sale-banner-cta');
      cta.appendChild(el('span', 'sale-banner-cta-text', 'セール会場へ'));
      cta.appendChild(el('span', 'sale-banner-arrow', '→'));
      banner.appendChild(cta);
    }
    text.appendChild(banner);
  });
  box.hidden = false;
})();

/* ============================================================
   閲覧回数の記録 / New・Hot バッジ / アクセスランキング
   ------------------------------------------------------------
   ランキングの元データは2通り。
     ① content/ranking.json に値が入っていれば、それ（サイト全体の実数）
     ② 空なら、その端末に記録した閲覧回数
   ②は閲覧者ごとの記録なので、初めての人には出せない。その場合は
   新着順で埋め、断り書きを添える。
   ============================================================ */
(function () {
  'use strict';

  var VIEW_KEY = 'mb.views';
  var RECENT_KEY = 'mb.recent';
  var data = {};
  try { data = JSON.parse(document.body.getAttribute('data-rank') || '{}'); }
  catch (e) { data = {}; }
  var items = data.items || [];
  /* views は開設からの累計（タイルに出す VIEW）、
     recent は直近ぶん（並び順と Hot の札）。 */
  var siteViews = data.views || {};
  var recentViews = data.recent || {};
  /* 日間・週間・月間。ランキングのページはタブで切り替える。
     ホームと記事タイルに出す VIEW は既定の「週間」。
     まだ GA4 から取れていない期間は、直近ぶん→累計の順に落とす。 */
  var periods = {
    day: data.day || {},
    week: data.week || {},
    month: data.month || {}
  };
  function baseFor(period) {
    var m = periods[period];
    if (m && Object.keys(m).length) return m;
    if (Object.keys(recentViews).length) return recentViews;
    return siteViews;
  }
  var DEFAULT_PERIOD = 'week';
  var rankBase = baseFor(DEFAULT_PERIOD);
  var hasSiteViews = Object.keys(rankBase).length > 0;

  /* ---- この端末の閲覧回数を数える ---- */
  var mine = {};
  try { mine = JSON.parse(localStorage.getItem(VIEW_KEY) || '{}') || {}; }
  catch (e) { mine = {}; }

  var article = document.querySelector('article.card-surface');
  if (article) {
    /* 正規URLは拡張子なし（/articles/slug）。.html 付きで開かれることも
       あるので、どちらでもスラッグを取れるようにする。 */
    var m = location.pathname.match(/articles\/([^/]+?)(?:\.html)?$/);
    if (m) {
      mine[m[1]] = (mine[m[1]] || 0) + 1;
      try { localStorage.setItem(VIEW_KEY, JSON.stringify(mine)); } catch (e) {}

      /* ---- ホームの「最近見た記事」用に、見た順を別に記録する ----
         mine は回数だけで順番を持たないため、直近順に並べたいここでは
         スラッグの配列を別キーで持つ（新しい順、重複排除、上限12件）。 */
      try {
        var recent = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]');
        if (!Array.isArray(recent)) recent = [];
        recent = recent.filter(function (s) { return s !== m[1]; });
        recent.unshift(m[1]);
        localStorage.setItem(RECENT_KEY, JSON.stringify(recent.slice(0, 12)));
      } catch (e) {}
    }
  }

  /* ---- 並び順を決める ----
     期間ごとに数える対象が変わるので、期間を受け取って並べ直せる形にする。
     サイト全体の実数が無いときは、その端末の閲覧回数で並べる。 */
  function countsFor(period) {
    var base = baseFor(period);
    return Object.keys(base).length ? base : mine;
  }
  function rankedFor(period) {
    var c = countsFor(period);
    return items.slice().sort(function (a, b) {
      var d = (c[b.slug] || 0) - (c[a.slug] || 0);
      if (d) return d;
      return (b.date || '').localeCompare(a.date || '');   /* 同数なら新しい順 */
    });
  }
  var counts = countsFor(DEFAULT_PERIOD);
  var ranked = rankedFor(DEFAULT_PERIOD);
  var hot = {};
  ranked.slice(0, 10).forEach(function (it) {
    if ((counts[it.slug] || 0) > 0) hot[it.slug] = true;
  });

  /* ---- カードに New / Hot を付ける ----
     公開から3日以内を「新着」とする。24時間だと、公開した翌日には
     もう札が消えてしまい、新着記事の枠に1つも札が出ない日が続く。 */
  var NEW_SPAN = 3 * 24 * 60 * 60 * 1000;
  function flags(root) {
    var cards = (root || document).querySelectorAll(
      '.card[data-slug],.arow[data-slug],.row-item[data-slug]');
    Array.prototype.forEach.call(cards, function (card) {
      var box = card.querySelector('.card-flags');
      if (!box || box.dataset.done) return;
      box.dataset.done = '1';
      /* 順位の札が乗るタイル（ランキングの欄）は、その札だけを見せる。
         新着の欄（data-flags="new"）は New だけに絞る。 */
      if (card.querySelector('.row-no,.arow-no')) return;
      var only = card.getAttribute('data-flags') || '';
      var d = card.getAttribute('data-date');
      if (d && only !== 'feature') {
        var t = new Date(d + 'T00:00:00').getTime();
        if (!isNaN(t) && Date.now() - t < NEW_SPAN) {
          box.insertAdjacentHTML('beforeend', '<span class="flag flag-new">New</span>');
        }
      }
      if (only !== 'new' && hot[card.getAttribute('data-slug')]) {
        box.insertAdjacentHTML('beforeend', '<span class="flag flag-hot">Hot</span>');
      }
      /* New / Hot はタイル内の右上に固定して表示する。日付の横へ移すと、
         本文の長さで位置が変わり、一覧ごとに見た目が揃わなくなる。 */
    });
  }
  /* ---- タイルに閲覧数を出す ----
     出すのは content/ranking.json（GA4 の実数）があるときだけ。
     端末ごとの記録は、その人だけの回数なので出さない。

     出す数は、並び替えに使ったもの（rankBase）と同じにする。累計を
     出しつつ直近で並べると、ランキングの数字が降順に並ばず、
     順位の根拠が読めなくなるため。 */
  function views(root, base) {
    /* 端末ごとの記録は「その人だけの回数」なので使わない。
       base を渡すと、その期間の数字で出す（ランキングのページのタブ）。
       渡さなければ既定の週間。並び順と数字は必ず同じものにする——
       違うと順位の数字が降順に並ばず、順位の根拠が読めなくなる。

       0 のときは出さない。GA4 は閲覧のあった記事しか返さないので、
       公開したばかりの記事は必ず 0 になる。ホームの新着6枠が
       「VIEW : 0」で揃うと、誰も来ていないサイトに見えてしまう
       （実際そうなっていた）。数字が無いことと、0回読まれたことは違う。 */
    var b = base || rankBase;
    var t = (root || document).querySelectorAll('.card-views');
    Array.prototype.forEach.call(t, function (el) {
      var card = el.closest('[data-slug]');
      if (!card) return;
      var n = b[card.getAttribute('data-slug')] || 0;
      if (!n) { el.textContent = ''; el.hidden = true; return; }
      el.textContent = 'VIEW : ' + n.toLocaleString('en-US');
      el.hidden = false;
    });
  }
  views();

  flags();
  /* あとから組み直された枠（今日のピックアップなど）にも付け直す */
  document.addEventListener('mb:cards', function (ev) {
    var root = (ev && ev.detail) || document;
    flags(root); views(root);
  });
  /* 検索結果はあとから差し込まれるので、増えたぶんにも付ける */
  var results = document.getElementById('searchResults');
  if (results && 'MutationObserver' in window) {
    new MutationObserver(function () { flags(results); views(results); })
      .observe(results, { childList: true });
  }

  /* ---- ホームの「最近見た記事」 ----
     訪問者ごとの閲覧履歴（RECENT_KEY）を、この端末で見た順に並べる。
     items は上の rank_data と同じ全記事一覧なので、新しい pool を
     埋め込まなくてもここから引ける。履歴が無い（初回訪問）ときは
     枠ごと隠したまま（build.py 側が既定で hidden にしている）。
     ホームには .rank-list が無く、この下の早期 return で止まって
     しまうため、その手前に置く。 */
  /* 記事ページのサイドバーにも同じ枠を置いたので、1つ目だけでなく
     全部を描く（2026-09-28）。今読んでいる記事は履歴に入っていても
     出さない（同じものが横に並ぶだけなので）。 */
  var recentGrids = document.querySelectorAll('[data-recent-views]');
  if (recentGrids.length) {
    var recentSlugs = [];
    try { recentSlugs = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); }
    catch (e) { recentSlugs = []; }
    var bySlug = {};
    items.forEach(function (it) { bySlug[it.slug] = it; });
    /* 正規URLは拡張子なし（/articles/<slug>）。.html 付きでも拾えるようにする */
    var hereMatch = location.pathname.match(/\/articles\/([^/]+?)(?:\.html)?$/);
    var here = hereMatch ? hereMatch[1] : '';
    Array.prototype.forEach.call(recentGrids, function (grid) {
      var limit = parseInt(grid.getAttribute('data-recent-limit'), 10) || 5;
      var found = recentSlugs
        .filter(function (s) { return s !== here; })
        .map(function (s) { return bySlug[s]; })
        .filter(Boolean).slice(0, limit);
      if (!found.length) return;
      grid.innerHTML = found.map(function (it) {
        return cardHtml({
          u: it.url, t: it.title, x: it.excerpt || '', c: it.cat, k: it.catKey,
          s: it.slug, d: it.date, th: it.thumb, sh: !!it.shop, sp: it.shop,
          as: it.asin, st: it.st,
        });
      }).join('');
      /* スマホ用の、題名だけの5行（ホームの横並びの区画だけにある） */
      var list = grid.parentNode.querySelector('[data-recent-list]');
      if (list) {
        var escT = function (t) {
          return String(t == null ? '' : t).replace(/&/g, '&amp;')
            .replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        };
        list.innerHTML = found.slice(0, 5).map(function (it) {
          /* 正規URLは拡張子なし（.html 付きだと301を1回踏む） */
          return '<li><a href="' + escT(String(it.url).replace(/\.html$/, '')) + '"><span class="rv-t">' +
            escT(it.title) + '</span></a></li>';
        }).join('');
      }
      var wrap = grid.closest('[data-recent-views-wrap]')
        || grid.closest('.v2-section') || grid;
      wrap.hidden = false;
      document.dispatchEvent(new CustomEvent('mb:cards', { detail: grid }));
    });

    /* ホームの右サイドバーのタイルを、隣の NEW の行とそろえる。
       NEW のタイルは同じ行でいちばん高いものに合わせて伸びるが、
       サイドバーは1列なので中身の高さのまま縮み、下へ行くほど行と
       ずれていた（2026-09-29、ユーザー指摘）。i枚目を NEW のi行目と
       同じ高さにする。間隔は CSS で NEW の行間（22px）にそろえてある。
       のぞかせるだけの行（高さを絞った行）には合わせない。 */
    var alignSide = function () {
      var side = document.querySelector('.home-side .card-grid');
      var main = document.querySelector('.home-body-main .card-grid.is-home6');
      if (!side || !main) return;
      var cards = Array.prototype.slice.call(side.children);
      cards.forEach(function (c) { c.style.minHeight = ''; c.style.marginTop = ''; });
      if (!side.offsetWidth) return;          /* 狭い画面ではサイドバーを出さない */
      var rows = [], lastTop = null;          /* 行ごとの [上端, 高さ] */
      Array.prototype.forEach.call(main.children, function (c) {
        if (!c.offsetWidth) return;
        var b = c.getBoundingClientRect();
        if (c.offsetTop !== lastTop) { rows.push([b.top, b.height]); lastTop = c.offsetTop; }
        else rows[rows.length - 1][1] = Math.max(rows[rows.length - 1][1], b.height);
      });
      /* 上から順に、上端を行にそろえてから高さをそろえる（前の1枚の
         高さが変わると次の位置も動くので、1枚ずつ測り直す）。
         数px程度のずれだけを直す。大きくずれているのは別の理由なので触らない。 */
      cards.forEach(function (c, i) {
        var row = rows[i];
        if (!row || row[1] < 200) return;
        var diff = row[0] - c.getBoundingClientRect().top;
        if (Math.abs(diff) <= 30) c.style.marginTop = diff + 'px';
        /* RECENTはNEWの行高に引き伸ばさず、記事内容に合わせた高さにする。 */
      });
    };
    alignSide();
    /* NEWの外枠とRECENTの外枠を同じ高さ・上端にそろえる。 */
    var alignHomePanels = function () {
      var sidePanel = document.querySelector('.home-side');
      var newPanel = document.querySelector('.home-body-main > .v2-section:first-child');
      if (!sidePanel || !newPanel || !sidePanel.offsetWidth) return;
      sidePanel.style.minHeight = newPanel.getBoundingClientRect().height + 'px';
    };
    alignHomePanels();
    window.addEventListener('resize', alignHomePanels);
    var alignTimer;
    window.addEventListener('resize', function () {
      clearTimeout(alignTimer);
      alignTimer = setTimeout(alignSide, 150);
    });
    window.addEventListener('load', alignSide);
  }

  /* ---- ランキングを描く ---- */
  var lists = document.querySelectorAll('.rank-list');
  if (!lists.length) return;

  function esc(t) {
    return String(t == null ? '' : t)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  /* 星は5つぶんの文字を切り出して作る（画像を足さずに済ませる） */
  function starStr(n) {
    n = Math.round(Number(n) || 0);
    return '★★★★★☆☆☆☆☆'.slice(5 - n, 10 - n);
  }

  /* 行の形は build.py の v2_row() と同じ（.row-item）にそろえてある。
     こちらは閲覧回数から並べ替えるので JS で組み立てるが、クラス名を
     そろえてあるので、一覧ページやトップの並びと見た目が一致する。
     順位は写真の左上に重ねる（独立した列にすると、写真と見出しの
     位置がランキングのときだけずれるため）。 */
  function rows(limit, list) {
    return (list || ranked).slice(0, limit).map(function (it, i) {
      var no = ('0' + (i + 1)).slice(-2);
      var d = String(it.date || '').slice(0, 10);
      return '<a class="row-item is-b-tile" href="' + it.url + '"' +
          ' data-cat="' + esc(it.catKey || '') + '"' +
          ' data-slug="' + esc(it.slug || '') + '"' +
          ' data-date="' + esc(it.date || '') + '">' +
          '<span class="thumb' + (it.shop ? ' is-shop' : '') + '"' +
              (it.shop ? ' data-shop="' + esc(it.shop) + '"' : '') +
              (it.asin ? ' data-asin="' + esc(it.asin) + '"' : '') + '>' +
            '<img src="' + esc(it.thumb) + '" alt="' + esc(it.title) + '" loading="lazy" decoding="async">' +
            '<span class="row-no is-n' + (i + 1) + '">' + no + '</span>' +
          '</span>' +
          '<span class="card-flags" aria-hidden="true"></span>' +
          '<span class="row-body">' +
            '<span class="card-cat-label">' + esc(it.cat || '') + '</span>' +
            '<h3>' + titleHtml(it.title) + '</h3>' +
            '<p>' + esc(it.excerpt || '') + '</p>' +
          '</span>' +
          '<span class="card-bottom">' + statsHtml(it.st) +
            '<span class="card-date">' + esc(jpDateShort(d)) + '</span>' +
          '</span>' +
        '</a>';
    }).join('');
  }

  /* 枠ごとに出す件数を変えられるようにする（トップは5件、専用ページは10件）。
     札は、写真が小さいPCサイドの細い列だけ写真に乗せる。それ以外は
     新着記事など他の一覧と同じ（PCは見出しの右、スマホは日付の左）。 */
  Array.prototype.forEach.call(lists, function (el) {
    var box = el.closest('.rank-box');
    var limit = Number(box && box.getAttribute('data-rank-limit')) || 10;

    /* 期間を指定して描き直す。並び順と、行に出す VIEW の数字は
       必ず同じ期間のものにする（違うと順位の根拠が読めなくなる）。 */
    function draw(period) {
      el.innerHTML = rows(limit, rankedFor(period));
      /* 組み立てたのはここなので、閲覧数もこの場で入れる
         （枠の外の views() は、この行より前に一度走り終えている） */
      views(el, countsFor(period));
    }

    var tabs = box ? box.querySelectorAll('.rank-tab') : [];
    var period = (box && box.getAttribute('data-rank-period')) || DEFAULT_PERIOD;
    draw(period);

    if (!tabs.length) return;
    Array.prototype.forEach.call(tabs, function (tab) {
      tab.addEventListener('click', function () {
        var next = tab.getAttribute('data-period') || DEFAULT_PERIOD;
        if (next === period) return;
        period = next;
        if (box) box.setAttribute('data-rank-period', period);
        Array.prototype.forEach.call(tabs, function (t) {
          var on = t === tab;
          t.classList.toggle('is-on', on);
          t.setAttribute('aria-selected', on ? 'true' : 'false');
          if (on) t.removeAttribute('tabindex');
          else t.setAttribute('tabindex', '-1');
        });
        draw(period);
      });
    });
  });

  /* 並び順の説明文は出さない（画面を説明で埋めない） */
})();











/* ============================================================
   スマホ：画面下に浮かぶ検索（廃止）
   ------------------------------------------------------------
   以前はここで .float-search を組み立てていたが、
   下部固定の検索欄は廃止した。SEARCH タブから search.html へ。
   ============================================================ */



/* ============================================================
   Motion（motion.dev）による、押した感触・ホバーの動き
   ------------------------------------------------------------
   CSSのtransitionだけだと、押したときの「戻り」が機械的になる。
   ばね（spring）を使うと、指を離したあとの戻り方が自然になる。
   ・ライブラリは assets/vendor に置いた必要最小限の版（約11KB）
   ・読み込めていない場合は何もしない（CSS側の見た目のまま動く）

   「動きを減らす」設定のときの扱い
   ------------------------------------------------------------
   以前はこの区画をまるごと諦めていた。だが、その設定で困るのは
   「大きく滑る・流れる・繰り返し動く」もので、押したときに数％
   沈む手応えではない。全部止めると、押せたのかどうかが分からない
   画面になる（iPhone は「視差効果を減らす」が既定で入っている
   ことがあり、実機だけ何も動かない、という食い違いが起きていた）。
   ここでは、手応えだけ残して、移動をともなう演出を止める。
   ============================================================ */
(function () {
  'use strict';
  var M = window.Motion;
  if (!M || !M.press) return;
  /* 「動きを減らす」設定は見ない（上と同じ理由） */
  var reduce = false;

  var spring = { type: 'spring', stiffness: 520, damping: 26, mass: .7 };
  var quick = { duration: .18, ease: [.2, .7, .3, 1] };

  function pressable(selector, downScale) {
    var els = document.querySelectorAll(selector);
    if (!els.length) return;
    Array.prototype.forEach.call(els, function (el) {
      M.press(el, function () {
        M.animate(el, { scale: downScale }, quick);
        return function () { M.animate(el, { scale: 1 }, spring); };
      });
    });
  }

  /* 押せるもの：面積が大きいほど縮み方は控えめにする */
  pressable('.btn-amazon', .97);
  pressable('.card', .985);
  pressable('.card, .row-item, .cat-cell, .sitemap-list a', .985);
  pressable('.card-link, .btn-sub, .btn-line, .btn-solid, .chip, .sub-chip', .94);
  pressable('.share-btn, .fab-item, .sec-more a', .97);
  pressable('.to-top, .nav-toggle, .fab-main', .88);

  /* ここから下は、移動をともなう演出。「動きを減らす」設定では出さない。 */
  if (reduce) return;



  /* 「＋」の開閉に合わせて、サブカテゴリーを滑り出させる */
  Array.prototype.forEach.call(document.querySelectorAll('.cat-tree details'), function (d) {
    d.addEventListener('toggle', function () {
      if (!d.open) return;
      var ul = d.querySelector('.tree-subs');
      if (!ul) return;
      M.animate(ul, { opacity: [0, 1], y: [-6, 0] }, { duration: .22, ease: 'easeOut' });
    });
  });

  /* カートの絵文字だけ、ボタンを押したときに少し先へ動かす */
  Array.prototype.forEach.call(document.querySelectorAll('.btn-amazon .cart'), function (cart) {
    var btn = cart.closest('.btn-amazon');
    if (!btn) return;
    M.press(btn, function () {
      M.animate(cart, { x: 3 }, quick);
      return function () { M.animate(cart, { x: 0 }, spring); };
    });
  });

  /* ホバー：カードをわずかに持ち上げる（指の端末では起きない） */
  var hoverable = window.matchMedia && window.matchMedia('(hover:hover)').matches;
  if (hoverable) {
    Array.prototype.forEach.call(
      document.querySelectorAll('.card, .cat-cell'),
      function (el) {
        M.hover(el, function () {
          M.animate(el, { y: -3 }, spring);
          return function () { M.animate(el, { y: 0 }, spring); };
        });
      }
    );
    /* Amazonボタンは、指す先が分かるようカートを先に進める */
    Array.prototype.forEach.call(document.querySelectorAll('.btn-amazon'), function (btn) {
      var cart = btn.querySelector('.cart');
      M.hover(btn, function () {
        if (cart) M.animate(cart, { x: 4 }, spring);
        return function () { if (cart) M.animate(cart, { x: 0 }, spring); };
      });
    });
    /* 「詳細を見る」の矢印を右へ送る */
    Array.prototype.forEach.call(document.querySelectorAll('.card'), function (card) {
      var link = card.querySelector('.card-link');
      if (!link) return;
      M.hover(card, function () {
        M.animate(link, { x: 3 }, spring);
        return function () { M.animate(link, { x: 0 }, spring); };
      });
    });
  }

  /* 画面下から浮き出るもの（検索・購入ボタン・先頭へ戻る）
     ------------------------------------------------------------
     出す／隠すの合図は各機能が is-visible の付け外しで送ってくる。
     その切り替わりを見て、ばねで下から持ち上げる。 */
  (function () {
    if (!window.MutationObserver) return;
    var floats = document.querySelectorAll('.float-search, .sticky-cta, .to-top');
    if (!floats.length) return;

    var rise = { type: 'spring', stiffness: 240, damping: 24, mass: .9 };
    var sink = { duration: .2, ease: [.4, 0, 1, 1] };

    Array.prototype.forEach.call(floats, function (el) {
      var shown = el.classList.contains('is-visible');
      /* CSS側の出し入れと二重にならないよう、動きはこちらに任せる */
      el.classList.add('has-motion');
      M.animate(el, shown ? { y: 0, opacity: 1 } : { y: 28, opacity: 0 }, { duration: 0 });

      new MutationObserver(function () {
        var now = el.classList.contains('is-visible');
        if (now === shown) return;
        shown = now;
        if (now) M.animate(el, { y: [28, 0], opacity: [0, 1] }, rise);
        else M.animate(el, { y: 20, opacity: 0 }, sink);
      }).observe(el, { attributes: true, attributeFilter: ['class'] });
    });
  })();

  /* 特集を送ったとき、今表示している点をぷくっとさせる */
  Array.prototype.forEach.call(document.querySelectorAll('.feat-dots'), function (dots) {
    new MutationObserver(function (recs) {
      recs.forEach(function (r) {
        var d = r.target;
        if (d.classList && d.classList.contains('is-current')) {
          M.animate(d, { scale: [1, 1.45, 1.25] }, { duration: .32, ease: 'easeOut' });
        }
      });
    }).observe(dots, { subtree: true, attributes: true, attributeFilter: ['class'] });
  });

  /* New / Hot のバッジは、付いた瞬間に軽く跳ねる */
  if (M.inView) {
    Array.prototype.forEach.call(document.querySelectorAll('.card-flags'), function (f) {
      M.inView(f, function () {
        var b = f.children;
        Array.prototype.forEach.call(b, function (el, i) {
          M.animate(el, { scale: [.6, 1], opacity: [0, 1] },
                    { type: 'spring', stiffness: 600, damping: 18, delay: i * .06 });
        });
      }, { amount: .5 });
    });
  }

  /* ハンバーガーは開閉に合わせて回す */
  (function () {
    var t = document.getElementById('navToggle');
    if (!t || !window.MutationObserver) return;
    new MutationObserver(function () {
      var open = t.getAttribute('aria-expanded') === 'true';
      M.animate(t, { rotate: open ? 90 : 0 }, spring);
    }).observe(t, { attributes: true, attributeFilter: ['aria-expanded'] });
  })();

  /* 画面に入ってきたランキングの行を、順に浮かび上がらせる */
  if (M.inView) {
    var rank = document.querySelector('.rank-list');
    if (rank) {
      M.inView(rank, function () {
        var rows = rank.querySelectorAll('.rank-item');
        Array.prototype.forEach.call(rows, function (row, i) {
          M.animate(row, { opacity: [0, 1], y: [8, 0] },
                    { duration: .3, delay: Math.min(i, 6) * .04, ease: 'easeOut' });
        });
      }, { amount: .2 });
    }
  }
})();

/* ============================================================
   ASPの広告：入れてあるものから、表示のたびに何件かを選ぶ
   ------------------------------------------------------------
   同じ広告が並ばないよう、重複なしで選ぶ（選んだものは候補から外す）。
   選ばれなかったものは <template> の中に残るので、画像も計測用の
   画像も読み込まれない。1回の表示につき、出したぶんだけが数えられる。
   コードそのものには一切手を触れず、そのまま差し込む。

   バナーを出せなかったときは、残っている候補から次を入れ直す。以前は
   その枠を引っ込めるだけだったので、3枚のはずが1枚や2枚になっていた。
   候補が尽きたときだけ、枠ごと引っ込める（写真の位置が空いたまま
   日付と見出しだけが残るのを避けるため）。

   候補の中身はページに埋め込まず、promos.json にまとめてある
   （build.py の externalize_promos）。ページの <template> と
   ホームの候補リストには参照キーしか無いので、まずそれを読んで
   中身を戻してから選ぶ。読めなかった候補は引かない。
   ============================================================ */
var monoPromos = (function () {
  'use strict';
  var p = null;
  return function () {
    if (!p) {
      p = (window.fetch
        ? fetch('/promos.json', { cache: 'no-cache' }).then(function (r) {
            return r.ok ? r.json() : {};
          })
        : Promise.resolve({})
      ).catch(function () { return {}; });
    }
    return p;
  };
})();

(function () {
  'use strict';
  if (!document.querySelector('template.promo-item[data-ref]')) { run(); return; }
  monoPromos().then(function (pool) {
    Array.prototype.forEach.call(
      document.querySelectorAll('template.promo-item[data-ref]'), function (t) {
        var h = pool[t.getAttribute('data-ref')];
        if (h) { t.innerHTML = h; } else { t.parentNode.removeChild(t); }
      });
    run();
  });

  function run() {
  /* 差し込んだ広告のバナーを見張る。読めなかったら onfail を呼ぶ */
  function watch(box, onfail) {
    var imgs = box.querySelectorAll('.card-thumb img, .promo-body img');
    var banner = null;
    for (var i = 0; i < imgs.length; i++) {
      /* 1x1 は成果を数えるための画像。バナーではない */
      if (imgs[i].getAttribute('width') !== '1') { banner = imgs[i]; break; }
    }
    if (!banner) { onfail(); return; }
    var done = false;
    function fail() { if (!done) { done = true; onfail(); } }
    if (banner.complete) {
      if (!banner.naturalWidth) fail();   /* 読み込みに失敗している */
      return;
    }
    banner.addEventListener('error', fail);
    banner.addEventListener('load', function () { done = true; });
    /* 失敗を知らせないまま止まることがある（要求を握りつぶす遮断など）。
       待つ時間は長めにとる。短くすると、回線の遅い人のところで
       まだ読み込み中の広告まで消してしまう */
    setTimeout(function () {
      if (!banner.complete || !banner.naturalWidth) fail();
    }, 20000);
  }

  /* 枠がすべて出せなかったら、広告の山ごと隠す。広告だけの区画
     （ホームの「PR 気になる商品・キャンペーン」、.is-ad-only）は見出しも
     残さない。広告ブロッカーを入れた人には、見出しだけの空いた区画が
     出ていた（2026-09-29、ユーザー指摘） */
  function hideIfEmpty(slot) {
    var group = slot.closest('.promo-group');
    if (!group || group.querySelector('.promo-slot:not([hidden])')) return;
    group.hidden = true;
    var sec = group.closest('.is-ad-only');
    if (sec) sec.hidden = true;
  }

  /* 候補から1つ引いて差し込む。出せなければ次の候補で入れ直す */
  function fill(slot, body, pool) {
    if (!pool.length) { slot.hidden = true; hideIfEmpty(slot); return; }
    var i = Math.floor(Math.random() * pool.length);
    var pick = pool.splice(i, 1)[0];
    body.innerHTML = '';
    body.appendChild(pick.content.cloneNode(true));
    slot.hidden = false;
    watch(slot, function () { fill(slot, body, pool); });
  }

  /* 横長バナーの帯。PC向けとスマホ向けを候補として持たせてあるので、
     いまの画面幅に合うものだけから1つ選ぶ。 */
  var bands = document.querySelectorAll('.promo-band-ad[data-rotate]');
  Array.prototype.forEach.call(bands, function (band) {
    var want = window.innerWidth < 700 ? 'sp' : 'pc';
    var all = Array.prototype.slice.call(
      band.querySelectorAll('template.promo-item'));
    var pool = all.filter(function (t) {
      return t.getAttribute('data-for') === want;
    });
    if (!pool.length) { pool = all; }   /* その幅向けが無ければ、あるもので */
    var body = band.querySelector('.promo-body');
    if (!body) return;
    fill(band, body, pool);
  });

  /* 記事下のタイル。候補は枠ごとに1つの山で持ち、順に引いていく。
     同じ広告が2つ並ばないのと、出せなかったぶんを埋め直すのを、
     同じ山で扱う。 */
  var groups = document.querySelectorAll('.promo-group');
  Array.prototype.forEach.call(groups, function (group) {
    var bodies = group.querySelectorAll('.promo-body');
    if (!group.hasAttribute('data-rotate')) {
      Array.prototype.forEach.call(
        group.querySelectorAll('.promo-slot'), function (slot) {
          watch(slot, function () { slot.hidden = true; hideIfEmpty(slot); });
        });
      return;
    }
    var pool = Array.prototype.slice.call(
      group.querySelectorAll('template.promo-item'));
    Array.prototype.forEach.call(bodies, function (body) {
      fill(body.closest('.promo-slot') || body.parentNode, body, pool);
    });
  });
  }
})();



/* ------------------------------------------------ 注目のアイテムの価格
   価格と○%OFFは、Amazon の Product Advertising API から取った値しか
   出してはいけない（規約）。審査が通るまで data-deals-api は空のままで、
   そのあいだ この関数は何もしない＝商品名と写真だけが出る。

   審査後は content/site.json の features.deals_api に取得先（例 /api/deals）
   を入れるだけでよい。取得先は
     { "B0XXXXXXXX": {"price":"¥8,990","off":"10%OFF"}, ... , "_at":"18:53" }
   の形を返すこと。24時間以内に取り直した値だけを返す（規約の要件）。 */

/* ============================================================
   記事末尾のシェアボタン：「リンクをコピー」
   ------------------------------------------------------------
   クリップボードにページURLをコピーし、一瞬だけボタンの文字で
   結果を知らせる。対応していない環境（古いSafari等）では
   ボタンごと消す（押しても何も起きないボタンを残さないため）。
   ============================================================ */
(function () {
  'use strict';
  var btns = document.querySelectorAll('.share-btn.is-copy');
  if (!btns.length) return;
  if (!navigator.clipboard || !navigator.clipboard.writeText) {
    Array.prototype.forEach.call(btns, function (b) { b.hidden = true; });
    return;
  }
  Array.prototype.forEach.call(btns, function (btn) {
    /* 右下の丸いボタンは中身がアイコンなので、文字は差し替えず色だけ変える */
    var isIcon = btn.classList.contains('fab-item');
    var label = btn.textContent;
    btn.addEventListener('click', function () {
      var url = mbShareUrl(btn.getAttribute('data-copy-url') || location.href);
      navigator.clipboard.writeText(url).then(function () {
        if (!isIcon) btn.textContent = 'コピーしました';
        btn.classList.add('is-copied');
        btn.setAttribute('aria-label', 'リンクをコピーしました');
        window.setTimeout(function () {
          if (!isIcon) btn.textContent = label;
          btn.classList.remove('is-copied');
          btn.setAttribute('aria-label', 'リンクをコピー');
        }, 1800);
      }).catch(function () {});
    });
  });
})();


/* ============================================================
   右下の共有ボタン
   ------------------------------------------------------------
   中身（X・LINE・リンクのコピー）は、最初に開かれたときにここで作る。
   HTMLに置いたままにすると、閉じているあいだ、文字の無いリンクが
   透明のまま画面の隅に残り、隠しリンクを埋め込んでいるように見える。
   共有先のURLは data 属性で受け取る。
   ============================================================ */
(function () {
  'use strict';
  var fab = document.getElementById('shareFab');
  if (!fab) return;

  var IC_X = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' +
    '<path d="M17.5 3h3.2l-7 8L22 21h-6.4l-5-6.6L4.8 21H1.6l7.5-8.6L2 3h6.6l4.6 6.1z"/></svg>';
  var IC_LINE = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">' +
    '<path d="M12 3C6.5 3 2 6.6 2 11c0 3.9 3.5 7.2 8.2 7.9.3.07.75.22.86.5.1.26.07.66.03.92' +
    'l-.14.83c-.4.25-.2.96.85.53 1.05-.44 5.65-3.33 7.7-5.7C20.9 14.5 22 12.9 22 11c0-4.4-4.5-8-10-8Z"/></svg>';
  var IC_LINK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'stroke-linecap="round" aria-hidden="true">' +
    '<path d="M10.5 13.5a3.5 3.5 0 0 0 5 0l3-3a3.5 3.5 0 1 0-5-5l-1.4 1.4"/>' +
    '<path d="M13.5 10.5a3.5 3.5 0 0 0-5 0l-3 3a3.5 3.5 0 1 0 5 5l1.4-1.4"/></svg>';

  var built = false;
  function build() {
    if (built) return;
    built = true;
    var x = fab.getAttribute('data-x') || '';
    var line = fab.getAttribute('data-line') || '';
    var url = mbShareUrl(fab.getAttribute('data-url') || location.href);

    function item(href, label, inner, cls) {
      var el = document.createElement(href ? 'a' : 'button');
      el.className = 'fab-item' + (cls ? ' ' + cls : '');
      if (href) {
        el.href = href;
        el.target = '_blank';
        el.rel = 'noopener';
      } else {
        el.type = 'button';
        el.setAttribute('data-copy-url', url);
      }
      el.setAttribute('aria-label', label);
      el.innerHTML = inner;
      fab.appendChild(el);
      return el;
    }

    item(x, 'Xでシェア', IC_X);
    item(line, 'LINEでシェア', '<span class="ic-sq">' + IC_LINE + '</span>', 'is-line');
    var copy = item('', 'リンクをコピー', IC_LINK, 'is-copy');

    copy.addEventListener('click', function () {
      if (!navigator.clipboard || !navigator.clipboard.writeText) return;
      navigator.clipboard.writeText(url).then(function () {
        copy.classList.add('is-copied');
        copy.setAttribute('aria-label', 'リンクをコピーしました');
        window.setTimeout(function () {
          copy.classList.remove('is-copied');
          copy.setAttribute('aria-label', 'リンクをコピー');
        }, 1800);
      }).catch(function () {});
    });

    /* 中身を足した直後に開くと、置いた位置から動かず飛び出さないので、
       一度描かせてから開いた状態の指定を当てる */
    void fab.offsetWidth;
  }

  fab.addEventListener('toggle', function () { if (fab.open) build(); });
  /* 押した時点で作っておく（toggle より前に用意できる） */
  fab.querySelector('.fab-main').addEventListener('click', build);

  /* 開いたまま記事を読み進めると本文に重なるので、外を押したら閉じる */
  document.addEventListener('click', function (ev) {
    if (fab.open && !fab.contains(ev.target)) fab.open = false;
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && fab.open) fab.open = false;
  });
  /* 共有先へ飛んだあとに戻ってきたとき、開いたままにしない */
  fab.addEventListener('click', function (ev) {
    if (ev.target.closest('.fab-item')) window.setTimeout(function () { fab.open = false; }, 400);
  });
})();


/* ============================================================
   トップの見出しと箱の写真：画面に入るたび、もう一度動かす
   ------------------------------------------------------------
   CSSのアニメーションはページを開いたときに1回きり走る。
   スクロールで一度離れて戻ってきても、そのままでは動かない。
   ここでは画面から出たことを見張っておき、次に入ってきたときに
   animation を external に外して付け直す（＝最初から流し直す）。

   JSが動かない環境でも、開いたときの1回は CSS 側で動く。
   ============================================================ */
(function () {
  'use strict';
  if (!('IntersectionObserver' in window)) return;

  var hero = document.querySelector('.hero');
  if (!hero) return;
  var parts = hero.querySelectorAll('.hero-title .tw, .hero-figure');
  if (!parts.length) return;

  function replay() {
    Array.prototype.forEach.call(parts, function (el) {
      el.style.animation = 'none';
      /* 一度レイアウトを読ませて、付け直しを別の変化として扱わせる */
      void el.offsetWidth;
      el.style.animation = '';
    });
  }

  /* いま画面に入っているかどうか。出てから入り直したときだけ流し直す
     （入ったまま少し揺れただけで何度も動くと、うるさくなる） */
  var inside = true;
  new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (en.isIntersecting) {
        if (!inside) replay();
        inside = true;
      } else {
        inside = false;
      }
    });
  }, { threshold: 0.25 }).observe(hero);

  /* 戻るボタンで戻ってきたときは、ブラウザが画面をそのまま復元するので
     アニメーションは走らない。そのときも流し直す */
  window.addEventListener('pageshow', function (ev) {
    if (ev.persisted) replay();
  });
})();


/* ============================================================
   背景の写真を、スクロールの半分の速さで動かす
   ------------------------------------------------------------
   CSS だけだと background-attachment は「止める（fixed）」か
   「本文と同じ速さで動かす（scroll）」の2つしか選べない。その中間に
   したいので、写真だけを別の層に分けて、スクロール量の半分だけずらす。

   ずらせる量には上限を置く。層を縦に伸ばすほど写真も引き伸ばされ、
   拡大されて粗くなるため。画面の高さの4割ぶんまで送ったら止める。
   最初の1〜2画面ぶんで効く演出なので、そこまであれば足りる。

   ・動かすのは transform だけなので、画面の描き直しが起きず、
     指で送っても引っかかりにくい
   ・JSが動かない環境では、CSS 側の背景（止めたまま）がそのまま残る
   ============================================================ */
(function () {
  'use strict';
  var body = document.body;
  if (!body) return;

  var cs = window.getComputedStyle(body);
  var image = cs.backgroundImage;
  if (!image || image === 'none') return;

  var layer = document.createElement('div');
  layer.className = 'bg-parallax';
  layer.setAttribute('aria-hidden', 'true');
  layer.style.backgroundImage = image;
  layer.style.backgroundSize = cs.backgroundSize;
  layer.style.backgroundPosition = cs.backgroundPosition;
  layer.style.backgroundRepeat = cs.backgroundRepeat;
  body.insertBefore(layer, body.firstChild);
  body.classList.add('has-bg-parallax');   /* body 側の写真は消す */

  var SPEED = 0.5;
  var MAX_RATIO = 0.4;          /* 送れるのは画面の高さの4割まで */
  var maxTravel = 0;
  var offset = 0;
  var ticking = false;

  function measure() {
    maxTravel = window.innerHeight * MAX_RATIO;
    /* 送るぶんだけ層を伸ばす。伸ばさないと下端が切れて地の色が出る */
    layer.style.height = 'calc(100vh + ' + Math.ceil(maxTravel) + 'px)';
  }

  function apply() {
    layer.style.transform = 'translate3d(0,' + (-offset).toFixed(1) + 'px,0)';
    ticking = false;
  }

  function onScroll() {
    var y = window.pageYOffset || document.documentElement.scrollTop || 0;
    offset = Math.min(y * SPEED, maxTravel);
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(apply);
    }
  }

  measure();
  onScroll();
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', function () { measure(); onScroll(); });
  window.addEventListener('load', function () { measure(); onScroll(); });
})();


/* ============================================================
   3つの特長を押したときに開く板
   ------------------------------------------------------------
   ヒーローでは字数を絞っているので、具体的に何をしているのかは
   ここで読ませる。開いているあいだは背後の本文を動かさない。
   ============================================================ */
(function () {
  'use strict';
  var buttons = document.querySelectorAll('.hero-point[data-point]');
  if (!buttons.length) return;

  var opener = null;

  function close(dlg) {
    dlg.classList.remove('is-open');
    document.body.style.overflow = '';
    /* 消える動きが終わってから隠す。すぐ hidden にすると、
       ふっと消えるだけになってしまう（CSS の .5s に合わせる） */
    window.setTimeout(function () { dlg.hidden = true; }, 520);
    if (opener) { opener.focus(); opener = null; }
  }

  function open(dlg, btn) {
    opener = btn;
    dlg.hidden = false;
    document.body.style.overflow = 'hidden';
    /* 一度描かせてから印を付ける。そうしないと出る動きが省かれる */
    void dlg.offsetWidth;
    dlg.classList.add('is-open');
    var c = dlg.querySelector('.hp-close');
    if (c) c.focus();
  }

  Array.prototype.forEach.call(buttons, function (btn) {
    var dlg = document.getElementById(btn.getAttribute('data-point'));
    if (!dlg) return;
    btn.addEventListener('click', function () { open(dlg, btn); });

    /* 閉じる：×・板の外・Esc */
    dlg.querySelector('.hp-close').addEventListener('click', function () { close(dlg); });
    dlg.addEventListener('click', function (ev) {
      if (ev.target === dlg) close(dlg);
    });
    dlg.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') close(dlg);
      /* 開いているあいだ、タブ移動は板の中だけを回す */
      if (ev.key !== 'Tab') return;
      var f = dlg.querySelectorAll('a[href],button');
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (ev.shiftKey && document.activeElement === first) {
        ev.preventDefault(); last.focus();
      } else if (!ev.shiftKey && document.activeElement === last) {
        ev.preventDefault(); first.focus();
      }
    });
  });
})();


/* ============================================================
   トップのカテゴリー：横に送る並び
   ------------------------------------------------------------
   ・左右のボタンで1枠ずつ送る
   ・指やマウスでそのまま引ける
   ・端まで来たらボタンを隠す（押しても動かないボタンを残さない）
   スマホでは横に送らない組みにしているので、ここも何もしない。
   ============================================================ */
(function () {
  'use strict';
  var rails = document.querySelectorAll('[data-rail]');
  if (!rails.length) return;

  Array.prototype.forEach.call(rails, function (rail) {
    var track = rail.querySelector('.cat-grid, .card-grid');
    var prev = rail.querySelector('.rail-btn.is-prev');
    var next = rail.querySelector('.rail-btn.is-next');
    if (!track || !prev || !next) return;

    function step() {
      var cell = track.querySelector('.cat-cell, .card');
      if (!cell) return track.clientWidth * 0.8;
      var gap = parseFloat(getComputedStyle(track).columnGap) || 16;
      return cell.getBoundingClientRect().width + gap;
    }

    function sync() {
      /* 横に送らない組み（スマホ）のときは、ボタンを出さない */
      if (getComputedStyle(track).overflowX !== 'auto') {
        prev.hidden = next.hidden = true;
        return;
      }
      if (track.classList.contains('is-feat-carousel')) {
        prev.hidden = next.hidden = false;
        return;
      }
      var max = track.scrollWidth - track.clientWidth;
      var x = track.scrollLeft;
      /* 端の判定には少し余裕を持たせる。枠を吸い付かせている関係で、
         いちばん左でも数pxずれた値になることがある */
      prev.hidden = x <= 4;
      next.hidden = x >= max - 4;
      /* 右端まで来たら、続きがある合図のぼかしを消す */
      track.classList.toggle('is-end', x >= max - 4);
    }

    /* iOS Safariでは scrollBy({behavior:'smooth'}) と scroll-snap の組み合わせが
       瞬間移動のように見えることがあるため、ボタン送りも自前で補間する。
       自動送りと同じ経路にして、PC・Android・iPhoneで動きをそろえる。 */
    var scrollAnimation = null;
    function stopAnimation() {
      if (!scrollAnimation) return;
      window.cancelAnimationFrame(scrollAnimation.raf);
      scrollAnimation = null;
      track.classList.remove('is-animating');
    }
    function animateTo(target, duration) {
      stopAnimation();
      var max = Math.max(0, track.scrollWidth - track.clientWidth);
      var from = track.scrollLeft;
      var to = Math.max(0, Math.min(target, max));
      var distance = to - from;
      if (Math.abs(distance) < 1) {
        track.scrollLeft = to;
        sync();
        return;
      }

      track.classList.add('is-animating');
      var started = performance.now();
      function frame(now) {
        if (!scrollAnimation) return;
        var progress = Math.min(1, (now - started) / duration);
        /* easeInOutCubic：開始・中間・停止を連続的につなぐ */
        var eased = progress < 0.5
          ? 4 * progress * progress * progress
          : 1 - Math.pow(-2 * progress + 2, 3) / 2;
        track.scrollLeft = from + distance * eased;
        sync();
        if (progress < 1) {
          scrollAnimation.raf = window.requestAnimationFrame(frame);
        } else {
          track.scrollLeft = to;
          track.classList.remove('is-animating');
          scrollAnimation = null;
          sync();
        }
      }
      scrollAnimation = { raf: window.requestAnimationFrame(frame) };
    }
    function go(dir) {
      animateTo(track.scrollLeft + dir * step(), 560);
    }
    prev.addEventListener('click', function () { go(-1); });
    next.addEventListener('click', function () { go(1); });

    track.addEventListener('scroll', sync, { passive: true });
    window.addEventListener('resize', sync);
    sync();

    /* 記事カルーセルは3秒ごとに次のカードへ進める。端まで来たら
       先頭へ戻して循環させ、ユーザーが引いている最中と非表示タブでは
       自動移動しない。iOS Safariでは scrollBy({behavior:'smooth'}) が
       横スクロールのスナップと組み合わさると動かない場合があるため、
       scrollLeft を requestAnimationFrame で補間する。 */
    var autoTimer = null;
    if (track.matches && track.matches('.card-grid.is-rank')
        && !track.classList.contains('is-feat-carousel')) {
      autoTimer = window.setInterval(function () {
        if (document.hidden || track.classList.contains('is-dragging')
            || scrollAnimation
            || getComputedStyle(track).overflowX !== 'auto') return;
        var max = track.scrollWidth - track.clientWidth;
        if (max <= 4) return;
        if (track.scrollLeft >= max - 4) {
          animateTo(0, 560);
        } else {
          animateTo(track.scrollLeft + step(), 560);
        }
      }, 3000);
    }

    /* ---- 指やマウスで引く ----
       押した位置からの動きぶんだけ横に送る。少しでも動かしたときは
       クリックとして扱わない（引いた先の記事へ飛ばさないため）。 */
    var down = false, moved = false, startX = 0, startLeft = 0;

    track.addEventListener('pointerdown', function (ev) {
      stopAnimation();
      if (ev.pointerType === 'touch') return;   /* 指は端末の慣性に任せる */
      down = true; moved = false;
      startX = ev.clientX; startLeft = track.scrollLeft;
      /* ここで pointer を捕まえてはいけない。捕まえたままだと、離したときの
         click が捕まえた側（この帯）に届き、タイルのリンクには届かなくなる
         ＝押しても分野のページへ飛べなくなる。引き始めてから捕まえる。 */
    });
    track.addEventListener('pointermove', function (ev) {
      if (!down) return;
      var dx = ev.clientX - startX;
      if (!moved && Math.abs(dx) > 4) {
        moved = true;
        track.classList.add('is-dragging');
        /* 引くと決まった時点で捕まえる。ここから先は、枠の外に
           出てもついてくる。クリックはもとより打ち消す */
        try { track.setPointerCapture(ev.pointerId); } catch (e) {}
      }
      if (moved) { track.scrollLeft = startLeft - dx; sync(); }
    });
    function release(ev) {
      if (!down) return;
      down = false;
      track.classList.remove('is-dragging');
      sync();
      if (ev && ev.pointerId != null) {
        try { track.releasePointerCapture(ev.pointerId); } catch (e) {}
      }
    }
    track.addEventListener('pointerup', release);
    track.addEventListener('pointercancel', release);
    track.addEventListener('click', function (ev) {
      if (moved) { ev.preventDefault(); ev.stopPropagation(); moved = false; }
    }, true);
  });
})();

/* ============================================================
   指で押したときの、記事タイルの面を最後まで見せる
   ------------------------------------------------------------
   :active だけだと、指を離した瞬間に遷移が始まるので、斜めの面が
   渡りきる前に次のページへ移ってしまう。押した時点でしるし（クラス）
   を付け、面が渡りきるまでの残り時間だけ遷移を待たせる。
   待っているあいだは手ぶらではなく、遷移先の HTML を裏で読みに行く
   ので、待った時間はそのぶん次のページの表示が早くなる方に使われる。
   カーソルのある機器には掛けない。端末の「動きを減らす」設定は見ない。
   ============================================================ */
(function () {
  if (!window.matchMedia) return;

  /* 遷移を待たせるのはスマホだけ。指で触る機器でも、タイルが4列で並ぶ
     幅（861px以上／タブレットなど）では待たせず、そのまま飛ばす。
     幅は向きを変えると変わるので、そのつど見る */
  function phone() {
    return matchMedia('(hover:none)').matches
        && matchMedia('(max-width:860px)').matches;
  }
  if (!matchMedia('(hover:none)').matches) return;

  /* 面が渡る .2s と、そのあと文字が白へ変わり終わるまで（.14s 待って .08s）。
     動きが終わりきる .22s に、描き始めの1フレームぶんを足して待つ */
  var HOLD = 240;
  /* 指はタップでも数px動く。少し動いたくらいでは押したことを取り消さない */
  var SLOP = 12;
  var warmed = {};
  var target = null, startedAt = 0, startX = 0, startY = 0;

  /* 遷移先を先に読みに行く。同じ場所の HTML だけ、1回だけ */
  function warm(href) {
    if (!href || warmed[href]) return;
    var u;
    try { u = new URL(href, location.href); } catch (e) { return; }
    if (u.origin !== location.origin) return;
    warmed[href] = 1;
    try {
      fetch(u.href, { credentials: 'same-origin' }).catch(function () {});
    } catch (e) {}
  }

  function card(ev) {
    var t = ev.target;
    return t && t.closest ? t.closest('a.card,a.row-item,a.cat-cell') : null;
  }
  function clear() {
    if (!target) return;
    target.classList.remove('is-tapping');
    target = null;
  }

  document.addEventListener('touchstart', function (ev) {
    var a = card(ev);
    if (!a) return;
    clear();
    target = a; startedAt = Date.now();
    var t0 = ev.touches && ev.touches[0];
    startX = t0 ? t0.clientX : 0;
    startY = t0 ? t0.clientY : 0;
    a.classList.add('is-tapping');
    if (phone()) warm(a.getAttribute('href'));
  }, { passive: true });

  /* はっきり動かしたときだけスクロールとみなし、押したことを取り消す */
  document.addEventListener('touchmove', function (ev) {
    if (!target) return;
    var t0 = ev.touches && ev.touches[0];
    if (!t0) { clear(); return; }
    if (Math.abs(t0.clientX - startX) > SLOP
     || Math.abs(t0.clientY - startY) > SLOP) clear();
  }, { passive: true });
  document.addEventListener('touchcancel', clear, { passive: true });
  /* 戻ってきたときにしるしが残らないようにする（bfcache） */
  window.addEventListener('pageshow', clear);

  document.addEventListener('click', function (ev) {
    var a = card(ev);
    if (!a || a !== target) return;
    if (ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    if (a.target && a.target !== '_self') return;
    if (!phone()) return;

    /* 押した先と、いま押されたものが食い違うことがある（指が少し動いて
       取り消していた、touchstart を取りこぼした、など）。その場合は
       ここを動きの始まりとして数え直す。数えられないまま素通しすると、
       動きが出ないまま遷移してしまう */
    if (a !== target) {
      if (target) target.classList.remove('is-tapping');
      target = a; startedAt = Date.now();
      a.classList.add('is-tapping');
      warm(a.getAttribute('href'));
    }
    var wait = HOLD - (Date.now() - startedAt);
    if (wait <= 0) return;         /* 長押しなどで、もう終わりきっている */
    ev.preventDefault();
    var href = a.href, gone = false;
    function go() { if (gone) return; gone = true; location.href = href; }
    /* 動きが終わったことは、最後に終わる「文字の色」で見る。端末が
       transitionend を返さない場合に備えて、時間でも必ず飛ばす */
    var cap = setTimeout(go, wait + 180);
    a.addEventListener('transitionend', function h(te) {
      if (te.propertyName !== 'color') return;
      /* 戻る向きの色の変化（しるしが外れたあと）では飛ばさない */
      if (!a.classList.contains('is-tapping')) return;
      a.removeEventListener('transitionend', h);
      clearTimeout(cap); go();
    });
  });
})();


/* ============================================================
   一覧の写真を、Amazonの商品写真に差し替える
   ------------------------------------------------------------
   出品者が作った楽天の写真は「公式ストア」「保証2年」のような文字が
   焼き込まれていることが多い。Amazonの写真はそれが無く白背景で
   そろうため、取れるならAmazonを最優先にする。

   ただしAmazonの画像URLはHTMLに焼き込めない。ライセンス契約 13(n) が
     「乙は、画像で構成される商品関連コンテンツを保存またはキャッシュしてはいけません」
     「画像で構成される商品関連コンテンツへのリンクについては最長24時間保存することができます」
   としており、生成したページを何日も配信するこのサイトでは、書いた時点で
   24時間を超えてしまう。そこで**ページを開いたときに取りに行き、その場で
   差し替える**。保存しないので制限に掛からない。

   取れなかったとき（審査前・APIの不調・通信断）は、焼き込んである
   楽天の写真や自前の画像がそのまま残る。差し替えは上書きだけを行い、
   何も消さない。
   ============================================================ */
(function () {
  var ENDPOINT = '/img/lookup';        /* Cloudflare Access の外に置く */
  var MAX = 40;                        /* 1ページで問い合わせる上限 */

  function thumbs() {
    var out = [], seen = {};
    var els = document.querySelectorAll('[data-asin]');
    for (var i = 0; i < els.length && out.length < MAX; i++) {
      var el = els[i];
      var asin = el.getAttribute('data-asin');
      if (!asin || !el.querySelector('img')) continue;
      if (!seen[asin]) { seen[asin] = []; out.push(asin); }
      seen[asin].push(el);
    }
    return { list: out, byAsin: seen };
  }

  function swap(el, url) {
    var img = el.querySelector('img');
    if (!img) return;
    /* 読めた絵だけを出す。壊れたURLで元の写真を消さないよう、
       先に裏で読み込んでから差し替える。 */
    var probe = new Image();
    probe.onload = function () {
      img.src = url;
      /* Amazonの写真は白背景の正方形が多い。切り取らずに収める
         （規約が改変を認めていないため）。CSS は .is-shop と共通。 */
      el.classList.add('is-shop');
      el.setAttribute('data-shop', 'amazon');
      /* 写真は、その写真を出したところへリンクする。楽天の写真を楽天へ
         張っていた枠は、Amazonの写真に変わった時点でリンク先も移す。 */
      var amz = el.getAttribute('data-amz');
      if (amz && el.tagName === 'A') el.href = amz;
    };
    probe.referrerPolicy = 'no-referrer';
    probe.src = url;
  }

  function run() {
    var t = thumbs();
    if (!t.list.length) return;
    fetch(ENDPOINT, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ asins: t.list })
    }).then(function (r) {
      if (!r.ok) return null;         /* 審査前は 501 が返る。黙って諦める */
      return r.json();
    }).then(function (data) {
      var imgs = (data && data.images) || null;
      if (!imgs) return;
      Object.keys(imgs).forEach(function (asin) {
        var url = imgs[asin];
        if (!url || !t.byAsin[asin]) return;
        t.byAsin[asin].forEach(function (el) { swap(el, url); });
      });
    }).catch(function () { /* 取れなければ焼き込んだ写真のまま */ });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
})();

/* ============================================================
   アフィリエイトリンクのクリック計測
   ------------------------------------------------------------
   これまでGA4にクリックイベントを送っておらず、記事内の
   「Amazonで見る」等のボタンが実際にどれだけ押されているか
   分からなかった。ボタンの種類（.btn-shop / .btn-amazon）を
   まとめて拾い、どのモールのボタンが押されたかだけを送る
   （target=_blank で別タブに開くボタンなので、遷移を止めずに
   計測できる）。
   ============================================================ */
(function () {
  'use strict';
  document.addEventListener('click', function (ev) {
    var a = ev.target.closest('a.btn-shop, a.btn-amazon');
    if (!a || !a.href) return;
    var shop = 'other';
    var m = a.className.match(/is-(amazon|rakuten|yahoo)/);
    if (m) {
      shop = m[1];
    } else if (/amazon\.co\.jp/.test(a.href)) {
      shop = 'amazon';
    } else if (/rakuten\.co\.jp/.test(a.href)) {
      shop = 'rakuten';
    } else if (/yahoo\.co\.jp/.test(a.href)) {
      shop = 'yahoo';
    }
    if (typeof gtag === 'function') {
      gtag('event', 'affiliate_click', {
        shop: shop,
        link_url: a.href,
        page_path: location.pathname
      });
    }
  }, true);
})();

/* ホームのバナー広告（NEW/RANKING/PICK UP/PR）を、ページを開くたびに
   ランダムに選び直す。ビルド時に build.py が候補をまるごとJSONで
   埋め込んでいるので（home-feat-ad-pool）、ここではその中から
   毎回シャッフルして選ぶだけ。JSが動かない環境ではビルド時に
   選ばれた表示のままになる（フォールバック）。

   選んだ広告主のキャンペーンが終わっていてバナー画像が404だと、
   枠ごと空のまま（PRの文字だけ）が出ていた（2026-09-18に発見。
   記事下のタイル・帯バナーには読み込み失敗を見張って引き直す
   仕組み（watch/fill、上のIIFE）が既にあるのに、ここには無かった
   のが原因）。同じ考え方で、読み込みに失敗したら残りの候補から
   引き直す。候補が尽きたら、その枠だけ引っ込める。 */
(function () {
  'use strict';
  function itemHtml(html, label) {
    return '<span class="home-feat-ad-item">' +
      '<span class="home-feat-ad-item-media">' + html + '</span>' +
      '<span class="home-feat-ad-item-label">' + label + '</span>' +
      '</span>';
  }
  function shuffle(arr) {
    for (var i = arr.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var t = arr[i]; arr[i] = arr[j]; arr[j] = t;
    }
    return arr;
  }
  /* 差し込んだ枠のバナーを見張る。読めなかったら onfail を呼ぶ */
  function watch(item, onfail) {
    var imgs = item.querySelectorAll('.home-feat-ad-item-media img');
    var banner = null;
    for (var i = 0; i < imgs.length; i++) {
      if (imgs[i].getAttribute('width') !== '1') { banner = imgs[i]; break; }
    }
    if (!banner) { onfail(); return; }
    var done = false;
    function fail() { if (!done) { done = true; onfail(); } }
    if (banner.complete) {
      if (!banner.naturalWidth) fail();
      return;
    }
    banner.addEventListener('error', fail);
    banner.addEventListener('load', function () { done = true; });
    setTimeout(function () {
      if (!banner.complete || !banner.naturalWidth) fail();
    }, 20000);
  }
  /* 枠1つぶんを差し込み、読み込みを見張る。失敗したら pool から
     次を引いて入れ直し、pool が尽きたら枠ごと隠す。 */
  function place(item, label, pool) {
    if (!pool.length) { item.remove(); return; }
    var h = pool.shift();
    item.innerHTML = '<span class="home-feat-ad-item-media">' + h + '</span>' +
      '<span class="home-feat-ad-item-label">' + label + '</span>';
    watch(item, function () { place(item, label, pool); });
  }
  document.querySelectorAll('script.home-feat-ad-pool').forEach(function (script) {
    var target = document.getElementById(script.getAttribute('data-for') || '');
    if (!target) return;
    var pool;
    try {
      pool = JSON.parse(script.textContent);
    } catch (ex) {
      return;
    }
    if (!pool || !pool.length) return;
    /* 候補が参照キー（@付き）なら、promos.json から中身を戻してから選ぶ */
    if (pool.some(function (h) { return h.charAt(0) === '@'; })) {
      monoPromos().then(function (map) {
        start(target, pool.map(function (h) {
          return h.charAt(0) === '@' ? map[h.slice(1)] : h;
        }).filter(Boolean));
      });
    } else {
      start(target, pool);
    }
  });
  function start(target, pool) {
    if (!pool.length) return;
    var n = parseInt(target.getAttribute('data-ad-n'), 10) || 1;
    var label = target.getAttribute('data-ad-label') || 'PR';
    pool = shuffle(pool.slice());
    var picks = pool.slice(0, Math.min(n, pool.length));
    while (picks.length < n) {
      picks.push(pool[Math.floor(Math.random() * pool.length)]);
    }
    var itemsHtml = picks.map(function (h) { return itemHtml(h, label); }).join('');
    target.innerHTML = n >= 2
      ? '<span class="home-feat-ad-items">' + itemsHtml + '</span>'
      : itemsHtml;
    /* 差し込んだ分は候補から外し、余りだけを引き直し用に残す */
    var used = {};
    picks.forEach(function (h) { used[h] = (used[h] || 0) + 1; });
    var spare = pool.filter(function (h) {
      if (used[h] > 0) { used[h]--; return false; }
      return true;
    });
    var items = target.querySelectorAll('.home-feat-ad-item');
    Array.prototype.forEach.call(items, function (item) {
      watch(item, function () { place(item, label, spare); });
    });
  }
})();


/* ============================================================
   予算で探す
   ------------------------------------------------------------
   価格帯の札を押すと、その帯に入る記事だけを並べ直す。
   使うのは、今日のピックアップと同じ data-pool（全公開記事）。
   価格は build.py が review_stats から入れた st.p で、モールの
   公式APIが返した実額。価格を取れていない記事はここに出ない。

   ページを開いた時点の中身は build.py が出しているので、JSが
   動かない環境でも1つ目の帯は読める（ここは押したときの差し替え
   だけを受け持つ）。
   ============================================================ */
(function () {
  'use strict';
  var box = document.querySelector('[data-budget]');
  if (!box) return;
  var grid = box.querySelector('.card-grid');
  var chips = box.querySelectorAll('.bd-chip');
  if (!grid || !chips.length) return;

  var pool = [];
  try { pool = JSON.parse(grid.getAttribute('data-pool') || '[]'); }
  catch (e) { pool = []; }
  if (!pool.length) return;

  var SHOW = 5;

  function pick(lo, hi) {
    var hit = pool.filter(function (a) {
      var p = a.st && a.st.p;
      return p && p >= lo && (!hi || p < hi);
    });
    /* 同じ帯でも毎日同じ5本にならないよう、取り始める位置を日付でずらす */
    var day = Number(String(new Date().getFullYear()) +
                     ('0' + (new Date().getMonth() + 1)).slice(-2) +
                     ('0' + new Date().getDate()).slice(-2));
    var out = [];
    for (var i = 0; i < hit.length && out.length < SHOW; i++) {
      out.push(hit[(day + i * 7) % hit.length]);
    }
    /* 同じ記事が2回出ないように重複を落とす */
    var seen = {}, uniq = [];
    out.concat(hit).forEach(function (a) {
      if (uniq.length >= SHOW || seen[a.s]) return;
      seen[a.s] = 1; uniq.push(a);
    });
    return uniq;
  }

  function show(chip) {
    var lo = Number(chip.getAttribute('data-lo')) || 0;
    var hi = Number(chip.getAttribute('data-hi')) || 0;
    Array.prototype.forEach.call(chips, function (c) {
      c.classList.toggle('is-on', c === chip);
      c.setAttribute('aria-selected', c === chip ? 'true' : 'false');
    });
    var items = pick(lo, hi);
    if (!items.length) return;
    grid.innerHTML = items.map(cardHtml).join('');
    /* 差し替えた札と閲覧数は、組み直したぶんにも付ける */
    document.dispatchEvent(new CustomEvent('mb:cards', { detail: grid }));
  }

  Array.prototype.forEach.call(chips, function (c) {
    c.addEventListener('click', function () { show(c); });
  });

  /* 記事の「条件で探す」枠（v2_article_finder）から ?b=lo-hi 付きで
     飛んできたときは、その帯を最初から選んだ状態にする。 */
  var want = new URLSearchParams(location.search).get('b') || '';
  if (want.indexOf('-') > -1) {
    var parts = want.split('-');
    var match = Array.prototype.filter.call(chips, function (c) {
      return c.getAttribute('data-lo') === parts[0] &&
             c.getAttribute('data-hi') === parts[1];
    })[0];
    if (match) show(match);
  }
})();


/* ============================================================
   記事の「条件で探す」枠
   ------------------------------------------------------------
   カテゴリーを選ぶとサブ区分の選択肢を組み替え（.finder-data に
   埋め込んだカテゴリー→サブ区分の対応表から）、「この条件で見る」で
   category-{cat}[-{sub}].html へ飛ぶ。予算も選んでいれば ?b=lo-hi を
   付けて渡し、着地先の予算枠（上の IIFE）にその帯を選ばせる。
   ============================================================ */
(function () {
  'use strict';
  document.querySelectorAll('[data-finder]').forEach(function (box) {
    var p = box.getAttribute('data-p') || './';
    var dataEl = box.querySelector('.finder-data');
    var map = {};
    try { map = JSON.parse((dataEl && dataEl.textContent) || '{}'); }
    catch (e) { map = {}; }

    var catSel = box.querySelector('[data-role="cat"]');
    var subSel = box.querySelector('[data-role="sub"]');
    var bandSel = box.querySelector('[data-role="band"]');
    var goBtn = box.querySelector('[data-role="go"]');
    if (!catSel || !subSel || !bandSel || !goBtn) return;

    function esc(t) {
      return String(t == null ? '' : t)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    function fillSubs(keep) {
      var subs = map[catSel.value] || [];
      var cur = keep ? subSel.value : '';
      subSel.innerHTML = '<option value="">サブ区分（すべて）</option>' +
        subs.map(function (s) {
          return '<option value="' + esc(s.key) + '"' +
            (s.key === cur ? ' selected' : '') + '>' + esc(s.label) +
            '</option>';
        }).join('');
      subSel.disabled = !catSel.value;
    }
    fillSubs(true);
    catSel.addEventListener('change', function () { fillSubs(false); });

    goBtn.addEventListener('click', function () {
      if (!catSel.value) { catSel.focus(); return; }
      var url = p + 'category-' + catSel.value +
        (subSel.value ? '-' + subSel.value : '') + '.html';
      if (bandSel.value) url += '?b=' + encodeURIComponent(bandSel.value);
      location.href = url;
    });
  });
})();


/* ============================================================
   口コミ・おすすめで探す（ホーム）
   ------------------------------------------------------------
   予算で探すと同じ考え方だが、帯で絞るのではなく「口コミ件数」
   「評価」「今日のおすすめ」で並べ替える3択のタブ。カテゴリーを
   またいでも件数・星は単位がそろうので、全記事が母数のままで
   意味を持つ（v2_review_rank）。「今日のおすすめ」は、単独の区画
   だった旧・今日のピックアップを吸収したタブ（data-picks の
   スラッグをそのまま並べる。日替わりの選び直しはビルド時のみ、
   2026-09-27）。
   ============================================================ */
(function () {
  'use strict';
  var box = document.querySelector('[data-review-rank]');
  if (!box) return;
  var grid = box.querySelector('.card-grid');
  var chips = box.querySelectorAll('.rr-tab');
  if (!grid || !chips.length) return;

  var pool = [];
  try { pool = JSON.parse(grid.getAttribute('data-pool') || '[]'); }
  catch (e) { pool = []; }
  if (!pool.length) return;

  var pickSlugs = [];
  try { pickSlugs = JSON.parse(box.getAttribute('data-picks') || '[]'); }
  catch (e) { pickSlugs = []; }

  function rankedBy(key) {
    if (key === 'pick') {
      var bySlug = {};
      pool.forEach(function (a) { bySlug[a.s] = a; });
      return pickSlugs.map(function (s) { return bySlug[s]; }).filter(Boolean);
    }
    return pool.filter(function (a) { return a.st && a.st[key]; })
      .sort(function (a, b) {
        var d = (Number(b.st[key]) || 0) - (Number(a.st[key]) || 0);
        /* 評価が同点のときは、件数が多いほうを上にする
           （★5・口コミ1件より★4.8・口コミ数万件のほうが信頼できる） */
        if (d !== 0 || key !== 'r') return d;
        return (Number(b.st.n) || 0) - (Number(a.st.n) || 0);
      })
      /* 1タブ6件。build.py の v2_review_rank（PICK_TAB_N）と同じ数 */
      .slice(0, 6);
  }

  function show(chip) {
    var key = chip.getAttribute('data-sort') || 'n';
    Array.prototype.forEach.call(chips, function (c) {
      c.classList.toggle('is-on', c === chip);
      c.setAttribute('aria-selected', c === chip ? 'true' : 'false');
    });
    var items = rankedBy(key);
    if (!items.length) return;
    grid.innerHTML = items.map(cardHtml).join('');
    document.dispatchEvent(new CustomEvent('mb:cards', { detail: grid }));
  }

  Array.prototype.forEach.call(chips, function (c) {
    c.addEventListener('click', function () { show(c); });
  });
})();

/* 背景写真の流し方。ページ全体のスクロール量に対する進み具合を
   0〜1 で --bg-pan に入れる。CSS 側（body::before）がその値ぶん
   写真をずらすので、先頭から末尾まで読む間に少しずつ流れ、
   最後まで来たところで流れ切る（2026-09-28、ユーザー指摘で追加。
   以前は background-attachment:fixed で完全に止めていた）。 */
(function () {
  var root = document.documentElement;
  var queued = false;

  function apply() {
    queued = false;
    var max = root.scrollHeight - window.innerHeight;
    var p = max > 0 ? window.pageYOffset / max : 0;
    if (p < 0) p = 0;
    if (p > 1) p = 1;
    root.style.setProperty('--bg-pan', p.toFixed(4));
  }

  function queue() {
    if (queued) return;
    queued = true;
    window.requestAnimationFrame(apply);
  }

  apply();
  window.addEventListener('scroll', queue, { passive: true });
  window.addEventListener('resize', queue, { passive: true });
})();

/* 記事ページの左右の縦バナー。バナー画像が読めなかったとき、
   「PR」の文字だけが枠に残ってしまうので、その枠ごと消す
   （2026-09-28、ユーザー指摘。記事下のタイル・帯バナー・ホームの
   home-feat-ad には同じ仕組みが既にあり、左右の縦バナーだけ
   抜けていた）。素材は生きていても、広告ブロッカーや回線の
   都合で読めないことがある。列の枠が全部消えたら列自体も隠す。 */
(function () {
  var rails = document.querySelectorAll('.article-side-ad');
  if (!rails.length && !document.querySelector('.promo-mid')) return;

  function watch(one, onfail) {
    var imgs = one.querySelectorAll('img');
    var banner = null;
    for (var i = 0; i < imgs.length; i++) {
      /* 1x1 は成果を数えるための画像。バナーではない */
      if (imgs[i].getAttribute('width') !== '1') { banner = imgs[i]; break; }
    }
    if (!banner) { onfail(); return; }
    var done = false;
    function fail() { if (!done) { done = true; onfail(); } }
    if (banner.complete) {
      if (!banner.naturalWidth) fail();
      return;
    }
    banner.addEventListener('error', fail);
    banner.addEventListener('load', function () { done = true; });
    /* 失敗を知らせないまま止まることがあるので、長めに待ってから見る */
    setTimeout(function () {
      if (!banner.complete || !banner.naturalWidth) fail();
    }, 20000);
  }

  /* 記事の途中に挟む横長バナー（.promo-mid）も同じ。読めないと
     「PR」の文字と壊れた画像の「?」だけが残っていた（2026-09-29） */
  Array.prototype.forEach.call(document.querySelectorAll('.promo-mid'), function (box) {
    watch(box, function () { box.hidden = true; });
  });

  Array.prototype.forEach.call(rails, function (rail) {
    var ones = rail.querySelectorAll('.article-side-ad-one');
    var left = ones.length;
    if (!left) { rail.hidden = true; return; }
    Array.prototype.forEach.call(ones, function (one) {
      watch(one, function () {
        one.hidden = true;
        left -= 1;
        if (left <= 0) rail.hidden = true;
      });
    });
  });
})();

/* 運営者モードと家族閲覧モード。管理画面を開いた端末、?notrack=1、または
   ?preview=family を開いた端末では、広告・アフィリエイトのリンクを踏めない
   ようにする。広告は後から差し込まれるため、個々のリンクを書き換えず
   document のイベント捕捉で止める。共有URLは mbShareUrl() で preview だけを
   外すので、家族閲覧用の一時指定を通常の共有URLへ持ち出さない。 */
(function () {
  'use strict';
  var owner = false;
  var family = false;
  var familyKey = 'mb.family-preview';
  try { owner = localStorage.getItem('mb.notrack') === '1'; } catch (e) {}
  try {
    var preview = new URL(location.href).searchParams.get('preview');
    if (preview === 'family') sessionStorage.setItem(familyKey, '1');
    if (preview === 'normal') sessionStorage.removeItem(familyKey);
    family = preview === 'family' || sessionStorage.getItem(familyKey) === '1';
  } catch (e) {}
  if (!owner && !family) return;

  var AFF = /(^|\.)(amazon\.co\.jp|amzn\.to|amzn\.asia|rakuten\.co\.jp|valuecommerce\.com|valuecommerce\.ne\.jp|a8\.net|shopping\.yahoo\.co\.jp|paypaymall\.yahoo\.co\.jp|moshimo\.com|accesstrade\.net|afi-b\.com|linksynergy\.com|googleadservices\.com|doubleclick\.net)$/;

  function isAd(a) {
    if (!a || !a.href) return false;
    if (/\bsponsored\b/.test(a.getAttribute('rel') || '')) return true;
    try { return AFF.test(new URL(a.href, location.href).hostname); }
    catch (e) { return false; }
  }

  var toast = null, timer = 0;
  function notice() {
    if (!toast) {
      toast = document.createElement('div');
      toast.setAttribute('role', 'status');
      toast.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);' +
        'z-index:2147483647;max-width:calc(100% - 32px);padding:10px 16px;border-radius:8px;' +
        'background:#222;color:#fff;font-size:13px;line-height:1.5;text-align:center;' +
        'box-shadow:0 4px 16px rgba(0,0,0,.25);';
      toast.textContent = family
        ? '家族閲覧モードのため、広告・販売先へのリンクは無効です'
        : '運営者モードのため、広告・販売先へのリンクは無効です';
      document.body.appendChild(toast);
    }
    toast.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(function () { toast.hidden = true; }, 2500);
  }

  function block(ev) {
    var a = ev.target && ev.target.closest && ev.target.closest('a[href]');
    if (!isAd(a)) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (ev.type !== 'contextmenu') notice();
  }
  /* 左クリック・中クリック（新しいタブ）・右クリックのメニュー */
  ['click', 'auxclick', 'contextmenu'].forEach(function (t) {
    document.addEventListener(t, block, true);
  });

  /* 家族閲覧中の内部遷移にも一時指定を引き継ぐ。セッションにも記録して
     いるので、JavaScript遷移や履歴移動でクエリが落ちてもモードは続く。 */
  function keepFamily(ev) {
    if (!family || ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
    var a = ev.target && ev.target.closest && ev.target.closest('a[href]');
    if (!a || a.target === '_blank' || a.hasAttribute('download')) return;
    try {
      var u = new URL(a.href, location.href);
      if (u.origin !== location.origin || (u.protocol !== 'http:' && u.protocol !== 'https:')) return;
      if (u.searchParams.get('preview') === 'normal') return;
      u.searchParams.set('preview', 'family');
      a.href = u.href;
    } catch (e) {}
  }
  document.addEventListener('click', keepFamily, true);

  /* モード中だと分かる印。家族閲覧モードでは通常URLをコピーできる。 */
  function badge() {
    var b = document.createElement('div');
    b.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:2147483646;' +
      'padding:3px 8px;border-radius:4px;background:rgba(34,34,34,.75);color:#fff;' +
      'font-size:11px;line-height:1.6;text-decoration:none;display:flex;gap:8px;align-items:center;';
    var label = document.createElement('span');
    label.textContent = family ? '家族閲覧モード' : '運営者モード';
    b.appendChild(label);
    if (family) {
      var copy = document.createElement('button');
      copy.type = 'button';
      copy.textContent = '通常URLをコピー';
      copy.title = 'preview=familyを外したURLをコピー';
      copy.style.cssText = 'border:0;border-radius:3px;padding:2px 5px;background:#fff;color:#222;' +
        'font-size:11px;line-height:1.4;cursor:pointer;';
      copy.addEventListener('click', function () {
        var url = mbShareUrl(location.href);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).then(function () {
            copy.textContent = 'コピーしました';
            window.setTimeout(function () { copy.textContent = '通常URLをコピー'; }, 1800);
          }).catch(function () {});
        }
      });
      b.appendChild(copy);
    }
    document.body.appendChild(b);
  }
  if (document.body) badge();
  else document.addEventListener('DOMContentLoaded', badge);
})();

/* ============================================================
   2026-12-12 追加機能: 比較 / お気に入り / 並び替え・絞り込み /
   向いている人で探す
   - 比較とお気に入りは localStorage のみ（送信なし・ログイン不要）
   - カードへのボタン追加はここで行う（JS生成カードにも追従）
   ============================================================ */
(function () {
  'use strict';
  var CMP_KEY = 'mbCompare';
  var FAV_KEY = 'mbFavorites';
  var prefix = /\/articles\//.test(location.pathname) ? '../' : './';

  function load(key) {
    try {
      var v = JSON.parse(localStorage.getItem(key) || '[]');
      return Array.isArray(v) ? v.filter(function (x) { return typeof x === 'string'; }) : [];
    } catch (e) { return []; }
  }
  function save(key, list) {
    try { localStorage.setItem(key, JSON.stringify(list)); } catch (e) {}
  }
  function esc(t) {
    return String(t == null ? '' : t)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  var compare = load(CMP_KEY).slice(0, 3);
  var favorites = load(FAV_KEY);

  /* ---- 比較トレイ（画面下部） ---- */
  var tray = null;
  function drawTray() {
    if (!compare.length) {
      if (tray) { tray.remove(); tray = null; }
      document.body.classList.remove('has-mb-tray');
      return;
    }
    if (!tray) {
      tray = document.createElement('div');
      tray.className = 'mb-tray';
      document.body.appendChild(tray);
    }
    document.body.classList.add('has-mb-tray');
    tray.innerHTML =
      '<span class="mb-tray-n">比較 ' + compare.length + ' / 3件</span>' +
      (compare.length >= 2
        ? '<a class="mb-tray-go" href="' + prefix + 'compare.html?items=' +
          encodeURIComponent(compare.join(',')) + '">比較する</a>'
        : '<span class="mb-tray-hint">あと1件選ぶと比較できます</span>') +
      '<button type="button" class="mb-tray-clear">クリア</button>';
    tray.querySelector('.mb-tray-clear').addEventListener('click', function () {
      compare = []; save(CMP_KEY, compare); drawTray(); syncButtons();
    });
  }

  /* ---- カードへのボタン追加 ---- */
  function syncButtons() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-mb-cmp]'), function (b) {
      var on = compare.indexOf(b.getAttribute('data-mb-cmp')) !== -1;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.textContent = on ? '比較中' : '比較';
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-mb-fav]'), function (b) {
      var on = favorites.indexOf(b.getAttribute('data-mb-fav')) !== -1;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.setAttribute('aria-label', on ? 'お気に入りから外す' : 'お気に入りに保存');
    });
  }

  function addTools(root) {
    var cards = (root || document).querySelectorAll(
      '.card[data-slug], .row-item[data-slug]');
    Array.prototype.forEach.call(cards, function (card) {
      if (card.getAttribute('data-mb-tools')) return;
      card.setAttribute('data-mb-tools', '1');
      var slug = card.getAttribute('data-slug');
      if (!slug) return;
      var tools = document.createElement('span');
      tools.className = 'mb-tools';
      if (card.getAttribute('data-cat') !== 'feature') {
        var cmp = document.createElement('button');
        cmp.type = 'button';
        cmp.className = 'mb-tool mb-cmp';
        cmp.setAttribute('data-mb-cmp', slug);
        cmp.textContent = '比較';
        cmp.addEventListener('click', function (ev) {
          ev.preventDefault(); ev.stopPropagation();
          var i = compare.indexOf(slug);
          if (i !== -1) compare.splice(i, 1);
          else if (compare.length >= 3) {
            cmp.textContent = '最大3件';
            setTimeout(syncButtons, 1200);
            return;
          } else compare.push(slug);
          save(CMP_KEY, compare); drawTray(); syncButtons();
        });
        tools.appendChild(cmp);
      }
      var fav = document.createElement('button');
      fav.type = 'button';
      fav.className = 'mb-tool mb-fav';
      fav.setAttribute('data-mb-fav', slug);
      fav.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' +
        '<path d="M12 20.5C7 16.5 3.5 13.2 3.5 9.3 3.5 6.4 5.7 4.5 8.2 4.5c1.6 0 3 .8 3.8 2 .8-1.2 2.2-2 3.8-2 2.5 0 4.7 1.9 4.7 4.8 0 3.9-3.5 7.2-8.5 11.2z"/></svg>';
      fav.addEventListener('click', function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        var i = favorites.indexOf(slug);
        if (i !== -1) favorites.splice(i, 1);
        else favorites.unshift(slug);
        save(FAV_KEY, favorites); syncButtons();
        if (document.querySelector('[data-favorites-root]')) drawFavorites();
      });
      tools.appendChild(fav);
      /* B案タイルは下段の帯の右端へ、それ以外はカード右下へ置く。 */
      var bottom = card.querySelector(':scope > .card-bottom');
      (bottom || card).appendChild(tools);
    });
    syncButtons();
  }

  /* ---- 一覧上部の「絞り込み」「並び替え」開閉（2026-12-13圧縮） ----
     普段はボタンだけを出し、押した側の選択肢を下に開く。
     開いているボタンは黒地（is-on）で示す。両方同時に開いてもよい。 */
  function initListToggles() {
    Array.prototype.forEach.call(
      document.querySelectorAll('[data-list-toggle]'), function (btn) {
        var panel = document.getElementById(btn.getAttribute('aria-controls'));
        if (!panel) return;
        btn.addEventListener('click', function () {
          var open = panel.hidden;
          panel.hidden = !open;
          btn.setAttribute('aria-expanded', open ? 'true' : 'false');
          btn.classList.toggle('is-on', open);
        });
      });
  }

  /* ---- 一覧の並び替え・絞り込み ---- */
  function initListTools() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-list-tools]'), function (bar) {
      /* 操作部はページ上部（見出し欄）へ移したので、一覧は
         「すべての記事」区画の中から探す（2026-12-13圧縮）。 */
      var list = document.querySelector('.is-all-section .row-list')
        || (bar.closest('section')
            && bar.closest('section').querySelector('.row-list'))
        || document.querySelector('.row-list');
      if (!list) return;
      var sortSel = bar.querySelector('[data-lt-sort]');
      var audSel = bar.querySelector('[data-lt-audience]');
      var consBox = bar.querySelector('[data-lt-cons]');
      var count = bar.querySelector('[data-lt-count]');
      var original = Array.prototype.slice.call(list.children);
      function num(el, name) {
        var v = parseFloat(el.getAttribute(name));
        return isNaN(v) ? null : v;
      }
      function apply() {
        var aud = audSel ? audSel.value : '';
        var consOnly = consBox && consBox.checked;
        var shown = 0;
        original.forEach(function (el) {
          if (!el.classList || !el.classList.contains('row-item')) return;
          var ok = true;
          if (consOnly && el.getAttribute('data-cons') !== '1') ok = false;
          if (aud && (' ' + (el.getAttribute('data-audience') || '') + ' ')
              .indexOf(' ' + aud + ' ') === -1) ok = false;
          el.style.display = ok ? '' : 'none';
          if (ok) shown++;
        });
        var mode = sortSel ? sortSel.value : 'new';
        var rows = original.filter(function (el) {
          return el.classList && el.classList.contains('row-item');
        });
        var rest = original.filter(function (el) {
          return !(el.classList && el.classList.contains('row-item'));
        });
        rows.sort(function (x, y) {
          if (mode === 'new') {
            return String(y.getAttribute('data-date') || '')
              .localeCompare(String(x.getAttribute('data-date') || ''));
          }
          var key = mode === 'rating' ? 'data-rating'
            : mode === 'reviews' ? 'data-reviews' : 'data-price';
          var a = num(x, key), b = num(y, key);
          if (a === null && b === null) return 0;
          if (a === null) return 1;
          if (b === null) return -1;
          return mode === 'price-asc' ? a - b : b - a;
        });
        rows.concat(rest).forEach(function (el) { list.appendChild(el); });
        if (count) count.textContent = shown + '件';
        /* 件数はページタイトルと同じ行の右寄せ表示を更新する */
        var pageCount = document.querySelector('[data-page-count]');
        if (pageCount) pageCount.textContent = shown + '件';
      }
      [sortSel, audSel, consBox].forEach(function (el) {
        if (el) el.addEventListener('change', apply);
      });
    });
  }

  /* ---- search.json を使うページ（比較 / お気に入り / 向いている人） ---- */
  var dataPromise = null;
  function fetchData() {
    if (!dataPromise) {
      dataPromise = fetch(prefix + 'search.json')
        .then(function (r) { return r.json(); })
        .catch(function () { return []; });
    }
    return dataPromise;
  }
  function rowHtml(it) {
    var st = it.st || {};
    var stats = '';
    if (st.p) stats += '<span class="cs-price">¥' + Number(st.p).toLocaleString('ja-JP') + '</span>' +
      (st.s ? '<span class="cs-ship">送料込</span>' : '');
    if (st.n) stats += '<span class="cs-rv">' +
      (st.r ? '<span class="cs-star">★' + Number(st.r).toFixed(2) + '</span>' : '') +
      '<span class="cs-n">口コミ' + Number(st.n).toLocaleString('ja-JP') + '件</span></span>';
    var thumb = String(it.thumb || '');
    if (!/^(?:https?:)?\/\//i.test(thumb) && thumb.charAt(0) !== '/') {
      thumb = prefix + thumb.replace(/^\.\//, '');
    }
    return '<a class="row-item" href="' + prefix + esc(it.url) + '"' +
      ' data-cat="' + esc(it.cat || '') + '" data-slug="' + esc(it.slug) + '"' +
      ' data-date="' + esc(it.date || '') + '">' +
      '<span class="thumb"><img src="' + esc(thumb) + '" alt="' + esc(it.title) +
      '" loading="lazy" decoding="async"></span>' +
      '<span class="card-flags" aria-hidden="true"></span>' +
      '<span class="row-body"><h3>' + esc(it.title) + '</h3>' +
      '<span class="card-stats">' + stats + '</span>' +
      '<p>' + esc(it.excerpt || '') + '</p>' +
      '<span class="card-badges"><span class="card-cat-out">&nbsp;' +
      esc(it.catLabel || '') + '&nbsp;</span></span>' +
      '</span></a>';
  }

  function drawFavorites() {
    var root = document.querySelector('[data-favorites-root]');
    if (!root) return;
    if (!favorites.length) {
      root.innerHTML = '<p class="empty-state">お気に入りはまだありません。' +
        '一覧のカードにあるハートボタンで保存できます。</p>';
      return;
    }
    fetchData().then(function (data) {
      var bySlug = {};
      data.forEach(function (it) { bySlug[it.slug] = it; });
      var items = favorites.map(function (s) { return bySlug[s]; })
        .filter(function (it) { return !!it; });
      if (!items.length) {
        root.innerHTML = '<p class="empty-state">保存した記事が見つかりませんでした。</p>';
        return;
      }
      root.innerHTML = '<div class="row-list">' +
        items.map(rowHtml).join('') + '</div>';
      addTools(root);
    });
  }

  function drawCompare() {
    var root = document.querySelector('[data-compare-root]');
    if (!root) return;
    var params = new URLSearchParams(location.search);
    var slugs = (params.get('items') || '').split(',').filter(Boolean).slice(0, 3);
    if (slugs.length < 2) slugs = compare.slice(0, 3);
    if (slugs.length < 2) return;
    fetchData().then(function (data) {
      var bySlug = {};
      data.forEach(function (it) { bySlug[it.slug] = it; });
      var items = slugs.map(function (s) { return bySlug[s]; })
        .filter(function (it) { return !!it; });
      if (items.length < 2) {
        root.innerHTML = '<p class="empty-state">比較できる商品が見つかりませんでした。</p>';
        return;
      }
      function cell(v) { return '<td>' + (v ? v : '—') + '</td>'; }
      function listCell(arr) {
        if (!arr || !arr.length) return cell('');
        return '<td><ul class="cmp-list">' + arr.map(function (x) {
          return '<li>' + esc(x) + '</li>';
        }).join('') + '</ul></td>';
      }
      var head = '<th class="cmp-head"></th>' + items.map(function (it) {
        var thumb = String(it.thumb || '');
        if (!/^(?:https?:)?\/\//i.test(thumb) && thumb.charAt(0) !== '/') {
          thumb = prefix + thumb.replace(/^\.\//, '');
        }
        return '<th class="cmp-head"><img src="' + esc(thumb) + '" alt="">' +
          '<a href="' + prefix + esc(it.url) + '">' + esc(it.title) + '</a></th>';
      }).join('');
      var rows = [
        ['カテゴリー', items.map(function (it) { return cell(esc(it.catLabel || '')); })],
        ['価格', items.map(function (it) {
          var st = it.st || {};
          return cell(st.p ? '¥' + Number(st.p).toLocaleString('ja-JP') +
            (st.s ? '（送料込）' : '') : '');
        })],
        ['評価', items.map(function (it) {
          var st = it.st || {};
          return cell(st.r ? '★' + Number(st.r).toFixed(2) : '');
        })],
        ['口コミ件数', items.map(function (it) {
          var st = it.st || {};
          return cell(st.n ? Number(st.n).toLocaleString('ja-JP') + '件' : '');
        })],
        ['向いている人', items.map(function (it) { return listCell(it.goodFor); })],
        ['良い点', items.map(function (it) { return listCell(it.pros); })],
        ['気になる点', items.map(function (it) { return listCell(it.cons); })]
      ];
      root.innerHTML =
        '<div class="cmp-wrap"><table class="cmp-table"><thead><tr>' + head +
        '</tr></thead><tbody>' + rows.map(function (r) {
          return '<tr><th>' + r[0] + '</th>' + r[1].join('') + '</tr>';
        }).join('') + '</tbody></table></div>' +
        '<p class="cmp-note">価格・評価・口コミ件数は記事作成時に確認した'
        + 'モールの値です。最新の価格は各販売ページでご確認ください。</p>';
    });
  }

  function initAudience() {
    var box = document.querySelector('[data-audience-chips]');
    if (!box) return;
    var results = document.querySelector('[data-audience-results]');
    var status = document.querySelector('[data-audience-status]');
    var empty = document.querySelector('[data-audience-empty]');
    var params = new URLSearchParams(location.search);
    function select(key, btn) {
      Array.prototype.forEach.call(box.querySelectorAll('.chip'), function (c) {
        c.classList.toggle('is-on', c === btn);
      });
      fetchData().then(function (data) {
        var items = data.filter(function (it) {
          return (it.audience || []).indexOf(key) !== -1;
        });
        if (status) status.textContent = items.length + '件の記事があります';
        if (empty) empty.hidden = items.length > 0;
        results.innerHTML = items.map(rowHtml).join('');
        addTools(results);
      });
    }
    Array.prototype.forEach.call(box.querySelectorAll('[data-audience-chip]'), function (btn) {
      btn.addEventListener('click', function () {
        select(btn.getAttribute('data-audience-chip'), btn);
      });
    });
    var initial = params.get('tag');
    if (initial) {
      var btn = box.querySelector('[data-audience-chip="' + initial + '"]');
      if (btn) select(initial, btn);
    }
  }

  function init() {
    addTools(document);
    drawTray();
    initListToggles();
    initListTools();
    drawFavorites();
    drawCompare();
    initAudience();
    var timer = null;
    new MutationObserver(function () {
      clearTimeout(timer);
      timer = setTimeout(function () { addTools(document); }, 150);
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else init();
})();

/* ============================================================
   FEATUREカルーセル（中央1枚＋左右見切れ、2026-12-12 B案）
   両端の複製カードで循環させ、中央のカードだけ濃く見せる。
   初期位置は先頭の実カードを中央に置く（左に末尾の複製、
   右に次のカードが見切れて見える）。
   ============================================================ */
(function () {
  'use strict';
  var track = document.querySelector('.card-grid.is-feat-carousel');
  if (!track) return;
  var cards = Array.prototype.slice.call(track.querySelectorAll(':scope > .card'));
  if (cards.length < 3) return;
  var real = cards.filter(function (c) { return !c.classList.contains('is-clone'); });
  if (!real.length) return;

  function centerOn(card, instant) {
    var t = track.getBoundingClientRect();
    var r = card.getBoundingClientRect();
    var left = track.scrollLeft + (r.left + r.width / 2) - (t.left + t.width / 2);
    if (instant) {
      var prevSnap = track.style.scrollSnapType;
      track.style.scrollSnapType = 'none';
      track.scrollLeft = left;
      track.style.scrollSnapType = prevSnap;
    } else {
      track.scrollLeft = left;
    }
  }
  function nearest() {
    var t = track.getBoundingClientRect();
    var cx = t.left + t.width / 2;
    var best = null, bestD = Infinity;
    cards.forEach(function (c) {
      var r = c.getBoundingClientRect();
      var d = Math.abs(r.left + r.width / 2 - cx);
      if (d < bestD) { bestD = d; best = c; }
    });
    return best;
  }
  function mark() {
    var c = nearest();
    cards.forEach(function (x) { x.classList.toggle('is-center', x === c); });
    return c;
  }
  var wrapTimer = null;
  function onScroll() {
    var c = mark();
    if (wrapTimer) window.clearTimeout(wrapTimer);
    wrapTimer = window.setTimeout(function () {
      /* 複製が中央に来たら、対応する実カードへ瞬時に移す */
      if (c === cards[0]) centerOn(real[real.length - 1], true);
      else if (c === cards[cards.length - 1]) centerOn(real[0], true);
      mark();
    }, 140);
  }
  track.addEventListener('scroll', onScroll, { passive: true });
  var resizeTimer = null;
  window.addEventListener('resize', function () {
    if (resizeTimer) window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(function () {
      var c = nearest();
      if (c) centerOn(c, true);
      mark();
    }, 160);
  });
  /* 自動送り（2026-12-12）:
     約5.2秒ごとに次の特集へ滑らかに送る。スワイプ・矢印・タップ等の
     操作後は10秒止め、画面外や非表示タブでは送らない。 */
  var AUTO_INTERVAL = 5200;
  var AUTO_RESUME = 10000;
  var autoTimer = null;
  var autoRaf = null;
  var resumeAt = 0;
  var inView = false;

  function scheduleAuto(delay) {
    if (autoTimer) window.clearTimeout(autoTimer);
    autoTimer = window.setTimeout(advanceAuto, delay);
  }
  function stopAutoAnimation() {
    if (!autoRaf) return;
    window.cancelAnimationFrame(autoRaf);
    autoRaf = null;
    track.classList.remove('is-animating');
  }
  function pauseAuto() {
    resumeAt = Date.now() + AUTO_RESUME;
    stopAutoAnimation();
    scheduleAuto(AUTO_RESUME);
  }
  function advanceAuto() {
    autoTimer = null;
    var wait = resumeAt - Date.now();
    if (wait > 0) {
      scheduleAuto(wait);
      return;
    }
    if (document.hidden || !inView
        || track.classList.contains('is-dragging')) {
      scheduleAuto(600);
      return;
    }

    var current = nearest();
    var index = cards.indexOf(current);
    var next = cards[index + 1];
    if (!next) {
      centerOn(real[0], true);
      mark();
      scheduleAuto(AUTO_INTERVAL);
      return;
    }

    var trackRect = track.getBoundingClientRect();
    var nextRect = next.getBoundingClientRect();
    var from = track.scrollLeft;
    var to = from + (nextRect.left + nextRect.width / 2)
      - (trackRect.left + trackRect.width / 2);
    if (Math.abs(to - from) < 1) {
      scheduleAuto(AUTO_INTERVAL);
      return;
    }

    stopAutoAnimation();
    track.classList.add('is-animating');
    var started = performance.now();
    var duration = 720;
    function frame(now) {
      if (!autoRaf) return;
      var progress = Math.min(1, (now - started) / duration);
      var eased = progress < 0.5
        ? 4 * progress * progress * progress
        : 1 - Math.pow(-2 * progress + 2, 3) / 2;
      track.scrollLeft = from + (to - from) * eased;
      mark();
      if (progress < 1) {
        autoRaf = window.requestAnimationFrame(frame);
      } else {
        track.scrollLeft = to;
        autoRaf = null;
        track.classList.remove('is-animating');
        mark();
      }
    }
    autoRaf = window.requestAnimationFrame(frame);
    scheduleAuto(AUTO_INTERVAL);
  }

  var rail = track.closest ? track.closest('[data-rail]') : null;
  var pauseTarget = rail || track;
  pauseTarget.addEventListener('pointerdown', pauseAuto, true);
  pauseTarget.addEventListener('touchstart', pauseAuto,
    { passive: true, capture: true });
  pauseTarget.addEventListener('wheel', function (ev) {
    if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) pauseAuto();
  }, { passive: true, capture: true });
  pauseTarget.addEventListener('focusin', pauseAuto);
  if (rail) {
    Array.prototype.forEach.call(rail.querySelectorAll('.rail-btn'),
      function (btn) {
        btn.addEventListener('click', pauseAuto, true);
      });
  }
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && inView) scheduleAuto(AUTO_INTERVAL);
  });

  centerOn(real[0], true);
  track.classList.add('is-ready');
  mark();

  if ('IntersectionObserver' in window) {
    var autoObserver = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        inView = entry.isIntersecting && entry.intersectionRatio >= 0.3;
        if (inView && !autoTimer) scheduleAuto(AUTO_INTERVAL);
      });
    }, { threshold: [0, 0.3, 0.6] });
    autoObserver.observe(track);
  } else {
    inView = true;
    scheduleAuto(AUTO_INTERVAL);
  }
})();

/* ============================================================
   アニメーションA+B（2026-12-12）
   ・数字帯のカウントアップ（一度だけ、約700ms）
   ・カード出現（画面に入ったものだけ一度だけ、横並びは45msずつ遅らせる）
   ・お気に入りのハートが一度だけ少し膨らむ
   端末の「動きを減らす」設定は見ず、設定にかかわらず動かす。
   JSが失敗しても本文とカードは表示される形にしてある。
   ============================================================ */
(function () {
  'use strict';

  /* ---- 数字カウントアップ ---- */
  function countUp(el) {
    var target = parseInt((el.textContent || '').replace(/[^0-9]/g, ''), 10);
    if (!isFinite(target) || target <= 0) return;
    el.style.display = 'inline-block';
    el.style.minWidth = String(target).length + 'ch';
    var started = null;
    function frame(now) {
      if (started === null) started = now;
      var p = Math.min(1, (now - started) / 700);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = String(Math.round(target * eased));
      if (p < 1) window.requestAnimationFrame(frame);
      else el.textContent = String(target);
    }
    window.requestAnimationFrame(frame);
  }

  /* ---- カード出現 ---- */
  function revealInit() {
    var cards = Array.prototype.slice.call(
      document.querySelectorAll('.card, .row-item'));
    cards = cards.filter(function (c) {
      return !c.classList.contains('is-clone')
        && !c.classList.contains('promo-slot')
        && !(c.parentElement
          && c.parentElement.classList.contains('is-feat-carousel'));
    });
    if (!cards.length) return;
    if (!('IntersectionObserver' in window)) return;

    /* 横並びの遅らせ幅は、同じ親の中での並び順で決める */
    var seen = new Map();
    cards.forEach(function (c) {
      var parent = c.parentElement;
      var n = seen.get(parent) || 0;
      seen.set(parent, n + 1);
      c.style.setProperty('--mb-d', String((n % 6) * 45) + 'ms');
      c.classList.add('mb-reveal');
      /* 横スクロールの帯の中では上下に動かさない（下端が切れるため） */
      if (c.closest && c.closest('[data-rail]')) {
        c.classList.add('mb-reveal-flat');
      }
    });

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var c = entry.target;
        io.unobserve(c);
        c.classList.add('is-in');
        /* 表示が終わったらクラスを外し、ホバー等の動きに遅延を残さない */
        window.setTimeout(function () {
          c.classList.remove('mb-reveal', 'mb-reveal-flat', 'is-in');
          c.style.removeProperty('--mb-d');
        }, 1000);
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.05 });
    cards.forEach(function (c) { io.observe(c); });
  }

  function init() {
    if ('IntersectionObserver' in window) {
      var nums = document.querySelectorAll('.hs-val b, .hst-val b');
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          io.unobserve(entry.target);
          countUp(entry.target);
        });
      }, { threshold: 0.4 });
      Array.prototype.forEach.call(nums, function (el) { io.observe(el); });
    }
    revealInit();
  }

  /* お気に入りを付けたとき、ハートが一度だけ少し膨らむ */
  document.addEventListener('click', function (ev) {
    if (!ev.target.closest) return;
    var fav = ev.target.closest('.mb-fav');
    if (!fav || !fav.classList.contains('is-on')) return;
    fav.classList.remove('mb-pop');
    void fav.offsetWidth;
    fav.classList.add('mb-pop');
    window.setTimeout(function () { fav.classList.remove('mb-pop'); }, 400);
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else init();
})();
