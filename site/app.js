(function(){
  const input = document.getElementById('dealSearch');
  const cards = Array.from(document.querySelectorAll('.card[data-search]'));
  const chips = Array.from(document.querySelectorAll('.chip[data-q]'));
  const tabs = Array.from(document.querySelectorAll('.tab[data-cat]'));
  const budgetBtns = Array.from(document.querySelectorAll('.budget-chip[data-budget]'));
  const storeBtns = Array.from(document.querySelectorAll('#storeChips .store-chip[data-store]'));
  const seriesFilterBtns = Array.from(document.querySelectorAll('.chip[data-series-filter]'));
  const sortSel = document.getElementById('dealSort');
  const dealGrids = Array.from(document.querySelectorAll('.grid'));
  let activeCat = 'all';
  let activeBudget = 'all';
  let activeMinInr = null;
  let activeMaxInr = null;
  let activeStore = 'all';
  let activeSeriesFilter = 'all';
  let lastShownCount = cards.length;
  let searchEvTimer = null;

  const USD_INR = 93.70;
  const SYMS = { USD: '$', EUR: '€', GBP: '£', CAD: 'CA$', JPY: '¥', INR: '₹' };
  const reducedMotionMq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  let prefersReducedMotion = Boolean(reducedMotionMq && reducedMotionMq.matches);
  const finePointerMq = window.matchMedia ? window.matchMedia('(hover: hover) and (pointer: fine)') : null;
  const canHoverTilt = Boolean(finePointerMq && finePointerMq.matches);
  const numValues = new WeakMap();
  const numRafs = new WeakMap();

  function animateNumber(el, targetValue, formatFn, unit) {
    if (!el) return;
    el.classList.add('num-roll');
    const prevRaf = numRafs.get(el);
    if (prevRaf) { cancelAnimationFrame(prevRaf); numRafs.delete(el); }
    const prev = numValues.get(el);
    const sameUnit = Boolean(prev && prev.unit === unit);
    numValues.set(el, { val: targetValue, unit: unit || '' });
    if (prefersReducedMotion || !prev) {
      el.textContent = formatFn(targetValue);
      return;
    }
    if (!sameUnit || Math.abs(prev.val - targetValue) < 0.005) {
      el.textContent = formatFn(targetValue);
      if (!sameUnit) {
        el.classList.remove('is-rolling');
        void el.offsetWidth;
        el.classList.add('is-rolling');
      }
      return;
    }
    const from = prev.val;
    el.classList.remove('is-rolling');
    void el.offsetWidth;
    el.classList.add('is-rolling');
    const start = performance.now();
    const duration = 240;
    function tick(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const val = from + (targetValue - from) * eased;
      el.textContent = formatFn(t >= 1 ? targetValue : val);
      if (t < 1) {
        numRafs.set(el, requestAnimationFrame(tick));
      } else {
        numRafs.delete(el);
      }
    }
    numRafs.set(el, requestAnimationFrame(tick));
  }

  function sendEv(t, q, c) {
    try {
      const payload = JSON.stringify({
        event_type: t,
        path: location.pathname || '/',
        query: q || '',
        code: c || ''
      });
      if (navigator.sendBeacon) {
        navigator.sendBeacon('/api/event', new Blob([payload], { type: 'application/json' }));
      } else if (window.fetch) {
        fetch('/api/event', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: payload,
          keepalive: true
        }).catch(() => {});
      }
    } catch (e) {}
  }

  // Send pageview on regular pages; 404 page fires page_not_found instead of oos_report
  if (document.body && document.body.getAttribute('data-page-type') === '404') {
    sendEv('page_not_found', '', '');
  } else {
    sendEv('pageview', '', '');
  }

  cards.forEach((c, idx) => c.setAttribute('data-orig-idx', String(idx)));

  function applySort() {
    if (!sortSel) return;
    const mode = sortSel.value || 'featured';
    dealGrids.forEach(grid => {
      const gCards = Array.from(grid.querySelectorAll(':scope > .card[data-code]'));
      if (gCards.length < 2) return;
      gCards.sort((a, b) => {
        if (mode === 'price-asc') {
          const pa = parseFloat(a.getAttribute('data-price-inr') || '0');
          const pb = parseFloat(b.getAttribute('data-price-inr') || '0');
          const za = (!pa || isNaN(pa) || pa <= 0) ? 1 : 0;
          const zb = (!pb || isNaN(pb) || pb <= 0) ? 1 : 0;
          if (za !== zb) return za - zb;
          return pa - pb;
        }
        if (mode === 'drop-desc') {
          const da = parseFloat(a.getAttribute('data-drop-pct') || '0');
          const db = parseFloat(b.getAttribute('data-drop-pct') || '0');
          if (db !== da) return db - da;
        }
        if (mode === 'default') {
          // "Newest": prefer explicit data-verified-idx when present, else fall back to original DOM order
          const rawA = a.hasAttribute('data-verified-idx') ? a.getAttribute('data-verified-idx') : a.getAttribute('data-orig-idx');
          const rawB = b.hasAttribute('data-verified-idx') ? b.getAttribute('data-verified-idx') : b.getAttribute('data-orig-idx');
          const va = parseInt(rawA || '0', 10);
          const vb = parseInt(rawB || '0', 10);
          const na = isNaN(va) ? 0 : va;
          const nb = isNaN(vb) ? 0 : vb;
          if (nb !== na) return nb - na;
        }
        return parseInt(a.getAttribute('data-orig-idx') || '0', 10) - parseInt(b.getAttribute('data-orig-idx') || '0', 10);
      });
      gCards.forEach(node => grid.appendChild(node));
    });
  }
  if (sortSel) sortSel.addEventListener('change', applySort);

  function loadWishlist() {
    try {
      const raw = JSON.parse(localStorage.getItem('anim_wishlist') || '[]');
      return new Set(Array.isArray(raw) ? raw : []);
    } catch (e) { return new Set(); }
  }
  function saveWishlist(set) {
    try { localStorage.setItem('anim_wishlist', JSON.stringify(Array.from(set))); } catch (e) {}
  }
  function loadWishMeta() {
    try {
      const raw = JSON.parse(localStorage.getItem('anim_wishlist_meta') || '{}');
      return (raw && typeof raw === 'object' && !Array.isArray(raw)) ? raw : {};
    } catch (e) { return {}; }
  }
  function saveWishMeta(meta) {
    try { localStorage.setItem('anim_wishlist_meta', JSON.stringify(meta)); } catch (e) {}
  }
  function extractCardMeta(card) {
    if (!card) return null;
    const code = card.getAttribute('data-code') || '';
    const hrefAttr = card.getAttribute('data-href') || (code ? ('/r/' + encodeURIComponent(code)) : '#');
    return {
      title: card.getAttribute('data-title') || 'Saved Anime Deal',
      img: card.getAttribute('data-img') || '',
      priceNum: parseFloat(card.getAttribute('data-price-num') || '0') || 0,
      priceCur: (card.getAttribute('data-price-cur') || 'INR').toUpperCase(),
      href: hrefAttr,
      series: card.getAttribute('data-series') || 'ANIME',
      mrp: parseFloat(card.getAttribute('data-mrp') || '0') || 0
    };
  }
  const wishSet = loadWishlist();
  const wishMeta = loadWishMeta();
  // Backfill metadata snapshot for already-saved items present on this page
  let metaBackfilled = false;
  cards.forEach(c => {
    const code = c.getAttribute('data-code') || '';
    if (code && wishSet.has(code) && !wishMeta[code]) {
      const snap = extractCardMeta(c);
      if (snap) { wishMeta[code] = snap; metaBackfilled = true; }
    }
  });
  if (metaBackfilled) saveWishMeta(wishMeta);

  const wishDrawerBtn = document.getElementById('wishDrawerBtn');
  const wishHeaderCount = document.getElementById('wishHeaderCount');
  const wishBackdrop = document.getElementById('wishDrawerBackdrop');
  const wishDrawerClose = document.getElementById('wishDrawerClose');
  const wishDrawerBody = document.getElementById('wishDrawerBody');
  const wishDrawerTotal = document.getElementById('wishDrawerTotal');
  const wishDrawerWa = document.getElementById('wishDrawerWa');
  const wishDrawerClear = document.getElementById('wishDrawerClear');
  let lastWishTrigger = null;
  let wishHideTimer = null;

  function triggerWishCountBump() {
    if (!wishHeaderCount || prefersReducedMotion) return;
    wishHeaderCount.classList.remove('wish-bump');
    void wishHeaderCount.offsetWidth;
    wishHeaderCount.classList.add('wish-bump');
  }

  function syncWishUi(bump) {
    document.querySelectorAll('.js-wish[data-code]').forEach(btn => {
      const code = btn.getAttribute('data-code') || '';
      const saved = wishSet.has(code);
      btn.classList.toggle('saved', saved);
      btn.setAttribute('aria-pressed', saved ? 'true' : 'false');
      btn.textContent = saved ? '♥' : '♡';
    });
    const wc = document.getElementById('wishCount');
    if (wc) wc.textContent = String(wishSet.size);
    if (wishHeaderCount) wishHeaderCount.textContent = String(wishSet.size);
    if (bump) triggerWishCountBump();
    if (wishBackdrop && wishBackdrop.classList.contains('open')) renderWishDrawer();
  }

  const chipSliders = [];
  function updateChipSlider(container, slider, itemSel, isFirst) {
    const items = Array.from(container.querySelectorAll(itemSel)).filter(el => el.offsetParent !== null && el.offsetWidth > 0);
    if (!items.length) {
      container.classList.remove('has-slider');
      slider.style.opacity = '0';
      return;
    }
    const firstTop = items[0].offsetTop;
    const wrapped = items.some(el => Math.abs(el.offsetTop - firstTop) > 6);
    const act = items.find(el => el.classList.contains('active'));
    if (wrapped || !act || act.offsetWidth <= 0) {
      container.classList.remove('has-slider');
      slider.style.opacity = '0';
      return;
    }
    container.classList.add('has-slider');
    if (container.id === 'storeChips') {
      const st = (act.getAttribute('data-store') || 'all').toLowerCase();
      if (st === 'flipkart' || st === 'ajio') slider.setAttribute('data-tone', st);
      else slider.removeAttribute('data-tone');
    }
    if (isFirst) slider.style.transition = 'none';
    slider.style.width = act.offsetWidth + 'px';
    slider.style.height = act.offsetHeight + 'px';
    slider.style.transform = 'translate3d(' + act.offsetLeft + 'px,' + act.offsetTop + 'px,0)';
    slider.style.opacity = '1';
    if (isFirst) {
      requestAnimationFrame(() => { slider.style.transition = ''; });
    }
  }
  function initChipSlider(container) {
    if (!container) return;
    const itemSel = container.id === 'storeChips' ? '.store-chip' : '.budget-chip';
    let slider = container.querySelector('.chip-pill-slider');
    if (!slider) {
      slider = document.createElement('span');
      slider.className = 'chip-pill-slider';
      slider.setAttribute('aria-hidden', 'true');
      container.insertBefore(slider, container.firstChild);
    }
    let firstPaint = true;
    const recompute = () => {
      updateChipSlider(container, slider, itemSel, firstPaint);
      firstPaint = false;
    };
    chipSliders.push(recompute);
    if (window.ResizeObserver) {
      try {
        const ro = new ResizeObserver(() => recompute());
        ro.observe(container);
      } catch (e) {}
    }
    recompute();
  }
  function refreshAllChipSliders() {
    chipSliders.forEach(fn => { try { fn(); } catch (e) {} });
  }

  function resetAllFilters() {
    if (input) input.value = '';
    activeCat = 'all';
    activeBudget = 'all';
    activeMinInr = null;
    activeMaxInr = null;
    activeStore = 'all';
    activeSeriesFilter = 'all';
    chips.forEach(ch => ch.classList.remove('active'));
    tabs.forEach((t, i) => {
      const isAll = (t.getAttribute('data-cat') || '') === 'all' || (i === 0 && !t.getAttribute('data-cat'));
      t.classList.toggle('active', isAll);
      t.setAttribute('aria-selected', isAll ? 'true' : 'false');
    });
    budgetBtns.forEach(b => b.classList.toggle('active', (b.getAttribute('data-budget') || '') === 'all'));
    storeBtns.forEach(b => {
      const isAll = (b.getAttribute('data-store') || '') === 'all';
      b.classList.toggle('active', isAll);
      b.setAttribute('aria-pressed', isAll ? 'true' : 'false');
    });
    seriesFilterBtns.forEach(b => b.classList.toggle('active', (b.getAttribute('data-series-filter') || '') === 'all'));
    apply();
    refreshAllChipSliders();
  }

  function ensureEmptyState(show) {
    if (!dealGrids.length) return;
    const primaryGrid = dealGrids[0];
    let el = document.getElementById('filterEmptyState');
    if (!show) {
      if (el) el.style.display = 'none';
      return;
    }
    if (!el) {
      el = document.createElement('div');
      el.id = 'filterEmptyState';
      el.className = 'empty-state';
      el.innerHTML =
        '<div class="empty-icon" aria-hidden="true">🔍</div>' +
        '<h3>No matching deals</h3>' +
        '<p>Try resetting your search or filters, or browse our curated Under ₹999 picks.</p>' +
        '<div class="empty-actions">' +
          '<button type="button" class="cta js-reset-filters">Reset Filters</button>' +
          '<a class="btn-ghost" href="/deals/under-999">Explore Under ₹999 →</a>' +
        '</div>';
      primaryGrid.appendChild(el);
      const resetBtn = el.querySelector('.js-reset-filters');
      if (resetBtn) resetBtn.addEventListener('click', resetAllFilters);
    }
    el.style.display = '';
  }

  function apply() {
    const term = (input ? input.value : '').trim().toLowerCase();
    let shown = 0;
    cards.forEach(c => {
      const hay = c.getAttribute('data-search') || '';
      const cat = c.getAttribute('data-cat') || 'all';
      const code = c.getAttribute('data-code') || '';
      const ser = (c.getAttribute('data-series') || '').toLowerCase();
      const isDrop = c.getAttribute('data-drop') === '1';
      const inrVal = parseFloat(c.getAttribute('data-price-inr') || '0');
      const stores = (c.getAttribute('data-stores') || 'amazon').toLowerCase().split(',').map(s => s.trim()).filter(Boolean);
      const okTerm = !term || hay.includes(term);
      const okCat = activeCat === 'all' || (activeCat === 'drops' ? isDrop : cat === activeCat);
      const okSer = activeSeriesFilter === 'all' || ser === activeSeriesFilter || hay.includes(activeSeriesFilter);
      const okStore = activeStore === 'all' || stores.includes(activeStore);
      let okBudget = true;
      if (activeBudget === 'saved') okBudget = wishSet.has(code);
      else if (activeMinInr !== null || activeMaxInr !== null) {
        const lo = activeMinInr !== null ? activeMinInr : 0;
        const hi = activeMaxInr !== null ? activeMaxInr : Infinity;
        okBudget = inrVal > 0 && inrVal >= lo && inrVal <= hi;
      } else if (activeBudget !== 'all') {
        const cap = parseFloat(activeBudget);
        okBudget = !isNaN(cap) && inrVal > 0 && inrVal <= cap;
      }
      const ok = okTerm && okCat && okSer && okStore && okBudget;
      c.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    lastShownCount = shown;
    const el = document.getElementById('matchCount');
    if (el) el.textContent = shown + ' deal' + (shown === 1 ? '' : 's');
    if (cards.length > 0) ensureEmptyState(shown === 0);
  }

  document.querySelectorAll('.js-wish[data-code]').forEach(btn => {
    btn.addEventListener('click', e => {
      e.preventDefault();
      e.stopPropagation();
      const code = btn.getAttribute('data-code') || '';
      if (!code) return;
      if (wishSet.has(code)) {
        wishSet.delete(code);
        delete wishMeta[code];
      } else {
        wishSet.add(code);
        const snap = extractCardMeta(btn.closest('.card'));
        if (snap) wishMeta[code] = snap;
      }
      saveWishlist(wishSet);
      saveWishMeta(wishMeta);
      if (!prefersReducedMotion) {
        btn.classList.remove('wish-pop');
        void btn.offsetWidth;
        btn.classList.add('wish-pop');
      }
      syncWishUi(true);
      refreshAllChipSliders();
      if (activeBudget === 'saved') apply();
    });
  });
  syncWishUi(false);

  budgetBtns.forEach(b => b.addEventListener('click', () => {
    budgetBtns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    activeBudget = b.getAttribute('data-budget') || 'all';
    const minAttr = b.getAttribute('data-min-inr');
    const maxAttr = b.getAttribute('data-max-inr');
    if (minAttr !== null || maxAttr !== null) {
      const lo = minAttr !== null ? parseFloat(minAttr) : 0;
      const hi = maxAttr !== null ? parseFloat(maxAttr) : Infinity;
      activeMinInr = isNaN(lo) ? 0 : lo;
      activeMaxInr = isNaN(hi) ? Infinity : hi;
    } else {
      activeMinInr = null;
      activeMaxInr = null;
    }
    apply();
    refreshAllChipSliders();
  }));

  storeBtns.forEach(b => b.addEventListener('click', () => {
    storeBtns.forEach(x => {
      x.classList.remove('active');
      x.setAttribute('aria-pressed', 'false');
    });
    b.classList.add('active');
    b.setAttribute('aria-pressed', 'true');
    activeStore = (b.getAttribute('data-store') || 'all').toLowerCase();
    apply();
    refreshAllChipSliders();
  }));

  seriesFilterBtns.forEach(b => b.addEventListener('click', () => {
    seriesFilterBtns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    activeSeriesFilter = (b.getAttribute('data-series-filter') || 'all').toLowerCase();
    apply();
  }));

  if (input) input.addEventListener('input', () => {
    chips.forEach(ch => ch.classList.remove('active'));
    apply();
    if (searchEvTimer) clearTimeout(searchEvTimer);
    const q = (input.value || '').trim();
    if (q.length >= 2) {
      searchEvTimer = setTimeout(() => {
        sendEv(lastShownCount === 0 ? 'zero_search' : 'search', q, '');
      }, 1200);
    }
  });

  chips.forEach(ch => ch.addEventListener('click', () => {
    const q = (ch.getAttribute('data-q') || '').trim();
    const was = ch.classList.contains('active');
    chips.forEach(x => x.classList.remove('active'));
    if (was) {
      if (input) input.value = '';
    } else {
      ch.classList.add('active');
      if (input) input.value = q;
    }
    apply();
    if (!was && q.length >= 2) {
      sendEv(lastShownCount === 0 ? 'zero_search' : 'search', q, '');
    }
  }));

  tabs.forEach(t => t.addEventListener('click', () => {
    tabs.forEach(x => {
      x.classList.remove('active');
      x.setAttribute('aria-selected', 'false');
    });
    t.classList.add('active');
    t.setAttribute('aria-selected', 'true');
    activeCat = t.getAttribute('data-cat') || 'all';
    apply();
  }));

  // Mobile drawer toggle (with Escape & outside-click close)
  const menuBtn = document.getElementById('menuToggle');
  const drawer = document.getElementById('mobileDrawer');
  function closeDrawer() {
    if (!drawer || !menuBtn) return;
    if (!drawer.classList.contains('open')) return;
    drawer.classList.remove('open');
    menuBtn.setAttribute('aria-expanded', 'false');
    menuBtn.textContent = '☰';
  }
  if (menuBtn && drawer) {
    menuBtn.setAttribute('aria-controls', 'mobileDrawer');
    menuBtn.addEventListener('click', e => {
      e.stopPropagation();
      const open = drawer.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      menuBtn.textContent = open ? '✕' : '☰';
    });
    document.addEventListener('click', e => {
      if (drawer.classList.contains('open') && !drawer.contains(e.target) && !menuBtn.contains(e.target)) {
        closeDrawer();
      }
    });
  }

  // Quick Deal Preview Modal
  const modalBg = document.getElementById('dealModal');
  const mClose = document.getElementById('modalClose');
  const mMedia = modalBg ? modalBg.querySelector('.modal-media') : null;
  const mImg = document.getElementById('modalImg');
  const mSeries = document.getElementById('modalSeries');
  const mTitle = document.getElementById('modalTitle');
  const mPrice = document.getElementById('modalPrice');
  const mMrp = document.getElementById('modalMrp');
  const mSave = document.getElementById('modalSave');
  const mSavingsWrap = document.getElementById('modalSavings');
  const mCat = document.getElementById('modalCat');
  const mCta = document.getElementById('modalCta');
  const mShare = document.getElementById('modalShare');
  const mWa = document.getElementById('modalWa');
  let lastModalTrigger = null;

  // Currency toggle (defaults consistently to INR unless user explicitly saved USD)
  const curBtns = Array.from(document.querySelectorAll('.cur-btn[data-cur]'));
  function detectDefaultCurrency() {
    try {
      const saved = localStorage.getItem('anim_cur');
      if (saved === 'INR' || saved === 'USD') return saved;
    } catch (e) {}
    return 'INR';
  }
  function formatDisplayPrice(num, baseCur, targetCur) {
    if (!num || isNaN(num) || num <= 0) return { text: 'Live Price', title: '' };
    const bc = (baseCur || 'INR').toUpperCase();
    if (bc === 'INR') {
      if (targetCur === 'USD') {
        const usd = num / USD_INR;
        return { text: '$' + usd.toFixed(2), title: '₹' + Math.round(num).toLocaleString('en-IN') + ' INR approx.' };
      }
      return { text: '₹' + Math.round(num).toLocaleString('en-IN'), title: 'Native INR price' };
    }
    if (targetCur === 'INR' && bc === 'USD') {
      const inr = Math.round(num * USD_INR);
      return { text: '~₹' + inr.toLocaleString('en-IN'), title: '$' + num.toFixed(2) + ' USD approx.' };
    }
    const sym = SYMS[bc] || (bc + ' ');
    return { text: sym + num.toFixed(2), title: '' };
  }
  function formatSaveText(mrpNum, priceNum, baseCur, targetCur, pct) {
    if (!mrpNum || !priceNum || mrpNum <= priceNum || priceNum <= 0) return '';
    const diff = mrpNum - priceNum;
    const pctTxt = pct > 0 ? (' (-' + pct + '%)') : '';
    const bc = (baseCur || 'INR').toUpperCase();
    if (bc === 'INR') {
      if (targetCur === 'USD') return 'Save $' + (diff / USD_INR).toFixed(2) + pctTxt;
      return 'Save ₹' + Math.round(diff).toLocaleString('en-IN') + pctTxt;
    }
    if (targetCur === 'INR' && bc === 'USD') {
      return 'Save ₹' + Math.round(diff * USD_INR).toLocaleString('en-IN') + pctTxt;
    }
    const sym = SYMS[bc] || (bc + ' ');
    return 'Save ' + sym + diff.toFixed(2) + pctTxt;
  }

  function updateBudgetAndBentoCurrency(cur) {
    budgetBtns.forEach(b => {
      const capRaw = b.getAttribute('data-budget') || '';
      if (!capRaw || capRaw === 'all' || capRaw === 'saved') return;
      const minAttr = b.getAttribute('data-min-inr');
      const maxAttr = b.getAttribute('data-max-inr');
      if (minAttr !== null || maxAttr !== null) {
        const lo = minAttr !== null ? parseFloat(minAttr) : 0;
        const hi = maxAttr !== null ? parseFloat(maxAttr) : 99999;
        if (isNaN(lo) || isNaN(hi)) return;
        if (lo <= 0) {
          b.textContent = cur === 'USD'
            ? ('Under $' + (hi / USD_INR).toFixed(2))
            : ('Under ₹' + Math.round(hi).toLocaleString('en-IN'));
        } else if (hi >= 99999) {
          b.textContent = cur === 'USD'
            ? ('$' + (lo / USD_INR).toFixed(2) + '+')
            : ('₹' + Math.round(lo).toLocaleString('en-IN') + '+');
        } else {
          b.textContent = cur === 'USD'
            ? ('$' + (lo / USD_INR).toFixed(2) + '–$' + (hi / USD_INR).toFixed(2))
            : ('₹' + Math.round(lo).toLocaleString('en-IN') + '–₹' + Math.round(hi).toLocaleString('en-IN'));
        }
        return;
      }
      const cap = parseFloat(capRaw);
      if (isNaN(cap) || cap <= 0) return;
      if (cur === 'USD') {
        b.textContent = 'Under $' + (cap / USD_INR).toFixed(2);
      } else {
        b.textContent = 'Under ₹' + Math.round(cap).toLocaleString('en-IN');
      }
    });
    document.querySelectorAll('.bento-meta').forEach(meta => {
      const firstSpan = meta.querySelector('span:first-child');
      if (!firstSpan) return;
      if (!firstSpan.hasAttribute('data-from-inr')) {
        const m = (firstSpan.textContent || '').match(/From\s*₹\s*([\d,]+)/i);
        if (m) firstSpan.setAttribute('data-from-inr', m[1].replace(/,/g, ''));
      }
      const inr = parseFloat(firstSpan.getAttribute('data-from-inr') || '0');
      if (!inr || isNaN(inr)) return;
      if (cur === 'USD') {
        firstSpan.textContent = 'From $' + (inr / USD_INR).toFixed(2);
      } else {
        firstSpan.textContent = 'From ₹' + Math.round(inr).toLocaleString('en-IN');
      }
    });
  }

  // Interactive Combo Bundle Builder updater (used on /deals/combos)
  function formatAmount(inr, cur) {
    if (cur === 'USD') return '$' + (inr / USD_INR).toFixed(2);
    return '₹' + Math.round(inr).toLocaleString('en-IN');
  }
  let activeCur = detectDefaultCurrency();
  const comboCards = Array.from(document.querySelectorAll('.combo-card[data-bundle]'));
  function updateComboCard(card) {
    if (!card) return;
    const checks = Array.from(card.querySelectorAll('input[type="checkbox"][data-price-inr]'));
    let total = 0;
    let totalMrp = 0;
    const picked = [];
    checks.forEach(ch => {
      if (!ch.checked) return;
      const p = parseFloat(ch.getAttribute('data-price-inr') || '0') || 0;
      const m = parseFloat(ch.getAttribute('data-mrp-inr') || '0') || p;
      total += p;
      totalMrp += (m > p ? m : p);
      picked.push(ch.getAttribute('data-item-name') || 'Item');
    });
    const savings = Math.max(0, totalMrp - total);
    const totalEl = card.querySelector('.js-combo-total');
    const saveEl = card.querySelector('.js-combo-save');
    const waEl = card.querySelector('.js-combo-wa');
    const countEl = card.querySelector('.js-combo-count');
    const curSym = activeCur === 'USD' ? '$' : '₹';
    if (totalEl) {
      const targetTotal = activeCur === 'USD' ? (total / USD_INR) : total;
      animateNumber(totalEl, targetTotal, v => curSym + (activeCur === 'USD' ? v.toFixed(2) : Math.round(v).toLocaleString('en-IN')), activeCur);
    }
    if (saveEl) {
      if (savings > 0) {
        const targetSave = activeCur === 'USD' ? (savings / USD_INR) : savings;
        saveEl.style.display = '';
        animateNumber(saveEl, targetSave, v => 'Save ' + curSym + (activeCur === 'USD' ? v.toFixed(2) : Math.round(v).toLocaleString('en-IN')), activeCur);
      } else {
        saveEl.textContent = 'Select items';
        saveEl.style.display = 'none';
      }
    }
    if (countEl) countEl.textContent = picked.length + ' item' + (picked.length === 1 ? '' : 's');
    if (waEl) {
      const bTitle = card.getAttribute('data-bundle-title') || 'Anime Combo Bundle';
      const lines = picked.length ? picked.join(' + ') : 'Custom Picks';
      const msg = bTitle + ' (' + formatAmount(total, activeCur) + ', Save ' + formatAmount(savings, activeCur) + '): ' + lines + ' — https://animanoizing.pages.dev/deals/combos';
      waEl.href = 'https://wa.me/?text=' + encodeURIComponent(msg);
    }
  }
  comboCards.forEach(card => {
    card.querySelectorAll('input[type="checkbox"][data-price-inr]').forEach(ch => {
      ch.addEventListener('change', () => updateComboCard(card));
    });
    updateComboCard(card);
  });

  function applyCurrency(cur) {
    activeCur = cur;
    curBtns.forEach(b => {
      const isAct = b.getAttribute('data-cur') === cur;
      b.classList.toggle('active', isAct);
      b.setAttribute('aria-pressed', isAct ? 'true' : 'false');
    });
    document.querySelectorAll('.price[data-price-num]').forEach(el => {
      const n = parseFloat(el.getAttribute('data-price-num') || '0');
      const bc = (el.getAttribute('data-price-cur') || 'INR').toUpperCase();
      const fmt = formatDisplayPrice(n, bc, cur);
      el.textContent = fmt.text;
      if (fmt.title) el.setAttribute('title', fmt.title);
      else el.removeAttribute('title');
    });
    document.querySelectorAll('.price-mrp[data-mrp-num]').forEach(el => {
      const mn = parseFloat(el.getAttribute('data-mrp-num') || '0');
      const bc = (el.getAttribute('data-price-cur') || 'INR').toUpperCase();
      if (mn > 0) el.textContent = 'MRP ' + formatDisplayPrice(mn, bc, cur).text;
    });
    document.querySelectorAll('.save-pill[data-save-mrp]').forEach(el => {
      const mn = parseFloat(el.getAttribute('data-save-mrp') || '0');
      const pn = parseFloat(el.getAttribute('data-save-price') || '0');
      const bc = (el.getAttribute('data-price-cur') || 'INR').toUpperCase();
      const pct = parseInt(el.getAttribute('data-save-pct') || '0', 10) || 0;
      const txt = formatSaveText(mn, pn, bc, cur, pct);
      if (txt) el.textContent = txt.replace(/\s*\(-\d+%\)$/, '');
    });
    updateBudgetAndBentoCurrency(cur);
    refreshAllChipSliders();
    comboCards.forEach(updateComboCard);
    if (wishHeaderCount) wishHeaderCount.textContent = String(wishSet.size);
    if (wishBackdrop && wishBackdrop.classList.contains('open')) renderWishDrawer();
    if (modalBg && modalBg.classList.contains('open') && mPrice) {
      const mn = parseFloat(mPrice.getAttribute('data-price-num') || '0');
      const mbc = (mPrice.getAttribute('data-price-cur') || 'INR').toUpperCase();
      if (mn > 0) mPrice.textContent = formatDisplayPrice(mn, mbc, cur).text;
      if (mMrp && mSave && mSavingsWrap) {
        const mrpVal = parseFloat(mMrp.getAttribute('data-mrp-num') || '0');
        const pctVal = parseInt(mSave.getAttribute('data-save-pct') || '0', 10) || 0;
        if (mrpVal > mn && mn > 0) {
          mMrp.textContent = 'MRP ' + formatDisplayPrice(mrpVal, mbc, cur).text;
          mSave.textContent = formatSaveText(mrpVal, mn, mbc, cur, pctVal);
          mSavingsWrap.style.display = 'flex';
        } else {
          mSavingsWrap.style.display = 'none';
        }
      }
    }
  }
  curBtns.forEach(b => b.addEventListener('click', () => {
    const c = b.getAttribute('data-cur') === 'INR' ? 'INR' : 'USD';
    try { localStorage.setItem('anim_cur', c); } catch (e) {}
    applyCurrency(c);
  }));
  applyCurrency(activeCur);

  function closeModal() {
    if (!modalBg || !modalBg.classList.contains('open')) return;
    modalBg.classList.remove('open');
    if (lastModalTrigger && typeof lastModalTrigger.focus === 'function') {
      try { lastModalTrigger.focus(); } catch (e) {}
    }
    lastModalTrigger = null;
  }
  document.querySelectorAll('.js-quick-view').forEach(btn => {
    btn.addEventListener('click', e => {
      e.preventDefault();
      const card = btn.closest('.card, .top5-card');
      if (!card || !modalBg) return;
      lastModalTrigger = btn;
      const src = card.getAttribute('data-img') || '';
      const realTitle = card.getAttribute('data-title') || 'Selected deal preview';
      const isStudio = card.getAttribute('data-studio') === '1';
      if (mMedia) mMedia.classList.toggle('thumb-studio', Boolean(src && isStudio));
      if (mImg) {
        mImg.src = src;
        mImg.alt = realTitle;
        mImg.style.display = src ? 'block' : 'none';
      }
      if (mSeries) mSeries.textContent = card.getAttribute('data-series') || 'ANIME';
      if (mTitle) mTitle.textContent = realTitle;
      if (mPrice) {
        const pn = parseFloat(card.getAttribute('data-price-num') || '0');
        const pc = (card.getAttribute('data-price-cur') || 'INR').toUpperCase();
        const mrpVal = parseFloat(card.getAttribute('data-mrp') || '0');
        const pctVal = parseInt(card.getAttribute('data-drop-pct') || '0', 10) || 0;
        mPrice.setAttribute('data-price-num', pn > 0 ? String(pn) : '');
        mPrice.setAttribute('data-price-cur', pc);
        mPrice.textContent = pn > 0 ? formatDisplayPrice(pn, pc, activeCur).text : 'Live Price';
        if (mMrp && mSave && mSavingsWrap) {
          mMrp.setAttribute('data-mrp-num', mrpVal > pn && pn > 0 ? String(mrpVal) : '');
          mSave.setAttribute('data-save-pct', pctVal > 0 ? String(pctVal) : '0');
          if (mrpVal > pn && pn > 0) {
            mMrp.textContent = 'MRP ' + formatDisplayPrice(mrpVal, pc, activeCur).text;
            mSave.textContent = formatSaveText(mrpVal, pn, pc, activeCur, pctVal);
            mSavingsWrap.style.display = 'flex';
          } else {
            mSavingsWrap.style.display = 'none';
          }
        }
      }
      if (mCat) mCat.textContent = (card.getAttribute('data-cat') || 'collectible').replace('-', ' ').toUpperCase();
      if (mCta) {
        mCta.href = card.getAttribute('data-href') || '#';
        const isIn = (card.getAttribute('data-href') || '').includes('amazon.in') || (card.getAttribute('data-price-cur') || 'INR').toUpperCase() === 'INR';
        mCta.textContent = isIn ? 'Buy on Amazon India →' : 'Buy on Amazon →';
      }
      if (mWa) {
        const waUrl = new URL(card.getAttribute('data-href') || window.location.href, window.location.href).href;
        mWa.href = 'https://wa.me/?text=' + encodeURIComponent(realTitle + ' — ' + waUrl);
      }
      renderModalPass29(card, card.getAttribute('data-code') || '');
      modalBg.classList.add('open');
      if (mClose && typeof mClose.focus === 'function') {
        try { mClose.focus(); } catch (err) {}
      }
    });
  });
  if (mShare) mShare.addEventListener('click', () => {
    const shareUrl = (mCta && mCta.href) ? mCta.href : window.location.href;
    const shareTitle = (mTitle && mTitle.textContent) ? mTitle.textContent : document.title;
    if (navigator.share) {
      navigator.share({ title: shareTitle, url: shareUrl }).catch(() => {});
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(shareUrl).then(() => showToast('Deal link copied!')).catch(() => showToast('Copy failed'));
    } else {
      const ta = document.createElement('textarea');
      ta.value = shareUrl; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); showToast('Deal link copied!'); } catch (e) { showToast('Copy failed'); }
      document.body.removeChild(ta);
    }
  });
  if (mClose) mClose.addEventListener('click', closeModal);
  if (modalBg) modalBg.addEventListener('click', e => { if (e.target === modalBg) closeModal(); });

  // Track primary buy CTA, thumbnail, top-5, combo slot, wishlist drawer buy, and WhatsApp share clicks anonymously
  document.addEventListener('click', e => {
    const a = e.target && e.target.closest ? e.target.closest('.card .cta, .card .thumb, .card .wa-btn, .top5-card .cta, .top5-card .top5-media, .combo-slot-meta a, .spotlight, #modalCta, .ek-link, .gc-link, .wish-item-buy') : null;
    if (!a) return;
    let code = a.getAttribute('data-code') || '';
    if (!code) {
      const coded = a.closest('[data-code]');
      if (coded) code = coded.getAttribute('data-code') || '';
    }
    if (!code) {
      const href = a.getAttribute('href') || '';
      const m = href.match(/\/r\/([^?#]+)/);
      if (m) code = decodeURIComponent(m[1]);
    }
    if (code) sendEv('buy_click', '', code);
  });

  // 4K Art Gallery: Saved Art, Series Filter & Zero-Dependency Lightbox
  const toastEl = document.getElementById('toast');
  let toastTimer = null;
  function showToast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove('show'), 2200);
  }

  function loadSavedArt() {
    try {
      const raw = JSON.parse(localStorage.getItem('anim_saved_art') || '[]');
      return new Set(Array.isArray(raw) ? raw : []);
    } catch (e) { return new Set(); }
  }
  function saveSavedArt(set) {
    try { localStorage.setItem('anim_saved_art', JSON.stringify(Array.from(set))); } catch (e) {}
  }
  const savedArtSet = loadSavedArt();
  const artTiles = Array.from(document.querySelectorAll('.gallery-tile[data-art-id]'));
  const gSeriesBtns = Array.from(document.querySelectorAll('.chip[data-gseries]'));
  const gSavedBtn = document.getElementById('gallerySavedToggle');
  let activeGSeries = 'all';
  let onlySavedArt = false;

  function syncSavedArtUi() {
    artTiles.forEach(t => {
      const id = t.getAttribute('data-art-id') || '';
      t.classList.toggle('is-saved', savedArtSet.has(id));
    });
    const sc = document.getElementById('savedArtCount');
    if (sc) sc.textContent = String(savedArtSet.size);
  }
  function applyGalleryFilter() {
    let shown = 0;
    artTiles.forEach(t => {
      const id = t.getAttribute('data-art-id') || '';
      const ser = (t.getAttribute('data-art-series') || '').toLowerCase();
      const okSeries = activeGSeries === 'all' || ser === activeGSeries;
      const okSaved = !onlySavedArt || savedArtSet.has(id);
      const ok = okSeries && okSaved;
      t.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    const gc = document.getElementById('galleryMatchCount');
    if (gc) gc.textContent = shown + ' artwork' + (shown === 1 ? '' : 's');
  }
  gSeriesBtns.forEach(b => b.addEventListener('click', () => {
    gSeriesBtns.forEach(x => x.classList.remove('active'));
    b.classList.add('active');
    activeGSeries = (b.getAttribute('data-gseries') || 'all').toLowerCase();
    applyGalleryFilter();
  }));
  if (gSavedBtn) gSavedBtn.addEventListener('click', () => {
    onlySavedArt = !onlySavedArt;
    gSavedBtn.classList.toggle('active', onlySavedArt);
    applyGalleryFilter();
  });
  syncSavedArtUi();

  const lbBg = document.getElementById('artLightbox');
  const lbClose = document.getElementById('lbClose');
  const lbPrev = document.getElementById('lbPrev');
  const lbNext = document.getElementById('lbNext');
  const lbImg = document.getElementById('lbImg');
  const lbSeries = document.getElementById('lbSeries');
  const lbTitle = document.getElementById('lbTitle');
  const lbDownload = document.getElementById('lbDownload');
  const lbCopy = document.getElementById('lbCopy');
  const lbSave = document.getElementById('lbSave');
  const lbMerch = document.getElementById('lbMerch');
  const lbSources = document.getElementById('lbSources');
  let activeArtIdx = -1;
  let lastLbTrigger = null;
  let kbEnabled = !prefersReducedMotion;
  let lbKbBtn = null;

  function syncKenBurns() {
    const active = Boolean(kbEnabled && !prefersReducedMotion && lbBg && lbBg.classList.contains('open'));
    if (lbImg) lbImg.classList.toggle('lb-kenburns', active);
    if (lbKbBtn) {
      lbKbBtn.classList.toggle('active', Boolean(kbEnabled && !prefersReducedMotion));
      lbKbBtn.setAttribute('aria-pressed', (kbEnabled && !prefersReducedMotion) ? 'true' : 'false');
      lbKbBtn.textContent = (kbEnabled && !prefersReducedMotion) ? '⏸ Pause' : '✦ Drift';
    }
  }
  if (lbBg) {
    const lbSide = lbBg.querySelector('.lightbox-side');
    if (lbSide) {
      lbKbBtn = document.createElement('button');
      lbKbBtn.id = 'lbKbToggle';
      lbKbBtn.type = 'button';
      lbKbBtn.className = 'kb-btn';
      lbKbBtn.setAttribute('aria-label', 'Toggle Ken Burns drift animation');
      lbKbBtn.addEventListener('click', () => {
        kbEnabled = !kbEnabled;
        syncKenBurns();
      });
      const srcAnchor = lbSide.querySelector('.lb-sources');
      if (srcAnchor) lbSide.insertBefore(lbKbBtn, srcAnchor);
      else lbSide.appendChild(lbKbBtn);
      syncKenBurns();
    }
  }

  function visibleArtTiles() {
    return artTiles.filter(t => t.style.display !== 'none');
  }
  function isSafeHttpUrl(u) {
    return /^https?:\/\//i.test(String(u || '').trim());
  }
  function renderLightboxAt(idx) {
    const list = visibleArtTiles();
    if (!list.length || !lbBg) return;
    activeArtIdx = ((idx % list.length) + list.length) % list.length;
    const t = list[activeArtIdx];
    const id = t.getAttribute('data-art-id') || '';
    const imgUrl = t.getAttribute('data-art-img') || '';
    const title = t.getAttribute('data-art-title') || '4K Anime Artwork';
    const series = t.getAttribute('data-art-series') || 'Anime';
    const merch = t.getAttribute('data-art-merch') || '';
    let sources = [];
    try { sources = JSON.parse(t.getAttribute('data-art-sources') || '[]'); } catch (e) { sources = []; }
    if (lbImg) { lbImg.src = imgUrl; lbImg.alt = title; }
    if (lbSeries) lbSeries.textContent = series;
    if (lbTitle) lbTitle.textContent = title;
    if (lbDownload) lbDownload.href = isSafeHttpUrl(imgUrl) ? imgUrl : '#';
    if (lbCopy) lbCopy.setAttribute('data-copy-url', imgUrl);
    if (lbSave) {
      lbSave.setAttribute('data-art-id', id);
      const isSaved = savedArtSet.has(id);
      lbSave.classList.toggle('saved', isSaved);
      lbSave.textContent = isSaved ? '♥ Saved' : '♡ Save';
    }
    if (lbMerch) {
      const sLow = (series || '').toLowerCase();
      let merchHref = merch;
      let merchLabel = 'Shop ' + (series || 'Anime') + ' Merch Under ₹499 →';
      if (sLow.includes('one piece')) merchHref = '/deals/one-piece';
      else if (sLow.includes('naruto')) merchHref = '/deals/naruto';
      else if (sLow.includes('attack on titan')) merchHref = '/deals/attack-on-titan';
      else if (sLow.includes('demon slayer')) merchHref = '/deals/demon-slayer';
      else if (sLow.includes('jujutsu kaisen')) merchHref = '/deals/jujutsu-kaisen';
      else if (!merchHref || merchHref.includes('/deals/')) merchHref = '/deals/under-999';
      const rawMerch = String(merchHref || '').trim();
      const isInternal = rawMerch.startsWith('/') && !rawMerch.startsWith('//') && !rawMerch.startsWith('/r/');
      const safeMerchHref = (isInternal || isSafeHttpUrl(rawMerch) || (rawMerch.startsWith('/r/') && !rawMerch.startsWith('//'))) ? rawMerch : '/deals/under-999';
      lbMerch.href = safeMerchHref;
      lbMerch.textContent = merchLabel;
      lbMerch.style.display = 'block';
      if (isInternal) {
        lbMerch.removeAttribute('target');
        lbMerch.removeAttribute('rel');
      } else {
        lbMerch.setAttribute('target', '_blank');
        lbMerch.setAttribute('rel', 'sponsored noopener');
      }
    }
    if (lbSources) {
      lbSources.innerHTML = '';
      const validSources = Array.isArray(sources) ? sources.filter(s => s && isSafeHttpUrl(s.url)) : [];
      if (validSources.length) {
        validSources.forEach(s => {
          const a = document.createElement('a');
          a.className = 'source-pill';
          a.href = String(s.url).trim();
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          a.textContent = (s.label || 'Source') + ' ↗';
          lbSources.appendChild(a);
        });
      } else {
        const span = document.createElement('span');
        span.style.color = 'var(--subtle)';
        span.style.fontSize = '0.78rem';
        span.textContent = 'Direct verified artwork link';
        lbSources.appendChild(span);
      }
    }
    const wasOpen = lbBg.classList.contains('open');
    lbBg.classList.add('open');
    syncKenBurns();
    if (!wasOpen && lbClose && typeof lbClose.focus === 'function') {
      try { lbClose.focus(); } catch (err) {}
    }
  }
  function closeLightbox() {
    if (!lbBg || !lbBg.classList.contains('open')) return;
    lbBg.classList.remove('open');
    if (lbImg) lbImg.classList.remove('lb-kenburns');
    activeArtIdx = -1;
    if (lastLbTrigger && typeof lastLbTrigger.focus === 'function') {
      try { lastLbTrigger.focus(); } catch (e) {}
    }
    lastLbTrigger = null;
  }
  artTiles.forEach(t => {
    t.addEventListener('click', () => {
      lastLbTrigger = t;
      const list = visibleArtTiles();
      const idx = list.indexOf(t);
      renderLightboxAt(idx >= 0 ? idx : 0);
    });
  });
  if (lbPrev) lbPrev.addEventListener('click', e => { e.stopPropagation(); renderLightboxAt(activeArtIdx - 1); });
  if (lbNext) lbNext.addEventListener('click', e => { e.stopPropagation(); renderLightboxAt(activeArtIdx + 1); });
  if (lbClose) lbClose.addEventListener('click', closeLightbox);
  if (lbBg) lbBg.addEventListener('click', e => { if (e.target === lbBg) closeLightbox(); });
  if (lbSave) lbSave.addEventListener('click', () => {
    const id = lbSave.getAttribute('data-art-id') || '';
    if (!id) return;
    if (savedArtSet.has(id)) savedArtSet.delete(id);
    else savedArtSet.add(id);
    saveSavedArt(savedArtSet);
    const isSaved = savedArtSet.has(id);
    lbSave.classList.toggle('saved', isSaved);
    lbSave.textContent = isSaved ? '♥ Saved' : '♡ Save';
    syncSavedArtUi();
    if (onlySavedArt) applyGalleryFilter();
  });
  if (lbCopy) lbCopy.addEventListener('click', () => {
    const url = lbCopy.getAttribute('data-copy-url') || '';
    if (!url) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(() => showToast('Image link copied!')).catch(() => showToast('Copy failed'));
    } else {
      const ta = document.createElement('textarea');
      ta.value = url; document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); showToast('Image link copied!'); } catch (e) { showToast('Copy failed'); }
      document.body.removeChild(ta);
    }
  });

  // Slide-Over Wishlist Drawer
  function getWishItemData(code) {
    if (wishMeta[code] && wishMeta[code].title) return wishMeta[code];
    const card = cards.find(c => (c.getAttribute('data-code') || '') === code);
    if (card) {
      const snap = extractCardMeta(card);
      if (snap) { wishMeta[code] = snap; saveWishMeta(wishMeta); return snap; }
    }
    return {
      title: 'Saved Anime Deal (' + code + ')',
      img: '',
      priceNum: 0,
      priceCur: 'INR',
      href: '/r/' + encodeURIComponent(code),
      series: 'ANIME',
      mrp: 0
    };
  }
  function safeDealHref(href, code) {
    const raw = String(href || '').trim();
    if ((raw.startsWith('/') && !raw.startsWith('//')) || isSafeHttpUrl(raw)) return raw;
    return '/r/' + encodeURIComponent(code);
  }
  function renderWishDrawer() {
    if (!wishDrawerBody) return;
    wishDrawerBody.innerHTML = '';
    const codes = Array.from(wishSet);
    let totalInr = 0;
    const waLines = [];
    if (!codes.length) {
      const empty = document.createElement('div');
      empty.className = 'wish-empty';
      const strong = document.createElement('strong');
      strong.textContent = 'No saved deals yet';
      const p = document.createElement('span');
      p.textContent = 'Tap ♡ on any hoodie, keychain, sticker pack, or wall art deal to compare prices here.';
      empty.appendChild(strong);
      empty.appendChild(p);
      wishDrawerBody.appendChild(empty);
    } else {
      codes.forEach(code => {
        const meta = getWishItemData(code);
        const bc = (meta.priceCur || 'INR').toUpperCase();
        const pNum = parseFloat(meta.priceNum) || 0;
        if (pNum > 0) totalInr += (bc === 'USD' ? pNum * USD_INR : pNum);
        const row = document.createElement('div');
        row.className = 'wish-item';
        const thumbWrap = document.createElement('div');
        if (meta.img && isSafeHttpUrl(meta.img)) {
          thumbWrap.className = 'wish-item-thumb';
          const img = document.createElement('img');
          img.src = meta.img;
          img.alt = meta.title;
          img.loading = 'lazy';
          img.decoding = 'async';
          thumbWrap.appendChild(img);
        } else {
          thumbWrap.className = 'wish-item-thumb wish-thumb-fallback';
          thumbWrap.setAttribute('aria-hidden', 'true');
          thumbWrap.textContent = '♥';
        }
        const info = document.createElement('div');
        info.className = 'wish-item-info';
        const top = document.createElement('div');
        top.className = 'wish-item-top';
        const ser = document.createElement('span');
        ser.className = 'wish-item-series';
        ser.textContent = meta.series || 'ANIME';
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.className = 'wish-item-remove';
        rm.setAttribute('aria-label', 'Remove ' + meta.title);
        rm.textContent = '✕';
        rm.addEventListener('click', () => {
          wishSet.delete(code);
          delete wishMeta[code];
          saveWishlist(wishSet);
          saveWishMeta(wishMeta);
          syncWishUi(true);
          if (activeBudget === 'saved') apply();
          if (wishDrawerClose && typeof wishDrawerClose.focus === 'function') {
            try { wishDrawerClose.focus(); } catch (e) {}
          }
        });
        top.appendChild(ser);
        top.appendChild(rm);
        const ttl = document.createElement('p');
        ttl.className = 'wish-item-title';
        ttl.textContent = meta.title;
        const bottom = document.createElement('div');
        bottom.className = 'wish-item-bottom';
        const priceEl = document.createElement('span');
        priceEl.className = 'wish-item-price';
        priceEl.textContent = pNum > 0 ? formatDisplayPrice(pNum, bc, activeCur).text : 'Live Price';
        const buy = document.createElement('a');
        buy.className = 'wish-item-buy';
        buy.href = safeDealHref(meta.href, code);
        buy.target = '_blank';
        buy.rel = 'sponsored noopener';
        buy.setAttribute('data-code', code);
        buy.textContent = 'Buy →';
        bottom.appendChild(priceEl);
        bottom.appendChild(buy);
        info.appendChild(top);
        info.appendChild(ttl);
        info.appendChild(bottom);
        row.appendChild(thumbWrap);
        row.appendChild(info);
        wishDrawerBody.appendChild(row);
        waLines.push('• ' + meta.title + ' — https://animanoizing.pages.dev/r/' + encodeURIComponent(code));
      });
    }
    if (wishDrawerTotal) {
      const sym = activeCur === 'USD' ? '$' : '₹';
      const targetVal = activeCur === 'USD' ? (totalInr / USD_INR) : totalInr;
      animateNumber(wishDrawerTotal, targetVal, v => sym + (activeCur === 'USD' ? v.toFixed(2) : Math.round(v).toLocaleString('en-IN')), activeCur);
    }
    if (wishDrawerWa) {
      const msg = waLines.length
        ? ('My Anime Deals Wishlist:\n' + waLines.join('\n'))
        : 'My Anime Deals Wishlist — https://animanoizing.pages.dev/';
      wishDrawerWa.href = 'https://wa.me/?text=' + encodeURIComponent(msg);
    }
    if (wishDrawerClear) wishDrawerClear.style.display = codes.length ? '' : 'none';
  }
  function openWishDrawer() {
    if (!wishBackdrop) return;
    if (wishHideTimer) { clearTimeout(wishHideTimer); wishHideTimer = null; }
    lastWishTrigger = wishDrawerBtn || document.activeElement;
    renderWishDrawer();
    wishBackdrop.removeAttribute('hidden');
    void wishBackdrop.offsetHeight;
    wishBackdrop.classList.add('open');
    if (wishDrawerBtn) wishDrawerBtn.setAttribute('aria-expanded', 'true');
    if (wishDrawerClose && typeof wishDrawerClose.focus === 'function') {
      try { wishDrawerClose.focus(); } catch (e) {}
    }
  }
  function closeWishDrawer() {
    if (!wishBackdrop || !wishBackdrop.classList.contains('open')) return;
    wishBackdrop.classList.remove('open');
    if (wishDrawerBtn) wishDrawerBtn.setAttribute('aria-expanded', 'false');
    if (wishHideTimer) clearTimeout(wishHideTimer);
    wishHideTimer = setTimeout(() => {
      if (wishBackdrop && !wishBackdrop.classList.contains('open')) {
        wishBackdrop.setAttribute('hidden', '');
      }
      wishHideTimer = null;
    }, prefersReducedMotion ? 0 : 240);
    if (lastWishTrigger && typeof lastWishTrigger.focus === 'function') {
      try { lastWishTrigger.focus(); } catch (e) {}
    }
    lastWishTrigger = null;
  }
  if (wishDrawerBtn) wishDrawerBtn.addEventListener('click', () => {
    if (wishBackdrop && wishBackdrop.classList.contains('open')) closeWishDrawer();
    else openWishDrawer();
  });
  if (wishDrawerClose) wishDrawerClose.addEventListener('click', closeWishDrawer);
  if (wishBackdrop) wishBackdrop.addEventListener('click', e => { if (e.target === wishBackdrop) closeWishDrawer(); });
  if (wishDrawerClear) wishDrawerClear.addEventListener('click', () => {
    wishSet.clear();
    Object.keys(wishMeta).forEach(k => delete wishMeta[k]);
    saveWishlist(wishSet);
    saveWishMeta(wishMeta);
    syncWishUi(true);
    if (activeBudget === 'saved') apply();
    showToast('Wishlist cleared');
  });

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { closeModal(); closeLightbox(); closeWishDrawer(); closeDrawer(); }
    if (e.key === 'Tab') {
      const trapRoot = (lbBg && lbBg.classList.contains('open')) ? lbBg
        : (wishBackdrop && wishBackdrop.classList.contains('open')) ? wishBackdrop
        : (modalBg && modalBg.classList.contains('open')) ? modalBg
        : null;
      if (trapRoot) {
        const focusable = Array.from(trapRoot.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
          .filter(el => el.offsetParent !== null && !el.hasAttribute('hidden') && el.getAttribute('aria-hidden') !== 'true');
        if (focusable.length) {
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      }
    }
    if (lbBg && lbBg.classList.contains('open')) {
      if (e.key === 'ArrowLeft') renderLightboxAt(activeArtIdx - 1);
      if (e.key === 'ArrowRight') renderLightboxAt(activeArtIdx + 1);
    }
  });
  if ('serviceWorker' in navigator) { navigator.serviceWorker.register('/sw.js').catch(() => {}); }
  try {
    const qParam = (new URLSearchParams(window.location.search).get('q') || '').trim();
    if (qParam && input) {
      input.value = qParam;
      apply();
      if (qParam.length >= 2) {
        sendEv(lastShownCount === 0 ? 'zero_search' : 'search', qParam, '');
      }
      const firstGrid = document.querySelector('.grid');
      if (firstGrid) firstGrid.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  } catch (e) {}

  // Top Reading / Scroll Progress Bar + Back-to-Top
  const btt = document.getElementById('bttBtn');
  const scrollProgress = document.getElementById('scrollProgress');
  let scrollRaf = 0;
  function updateScrollUi() {
    scrollRaf = 0;
    const y = window.scrollY || window.pageYOffset || 0;
    if (btt) btt.classList.toggle('show', y > 500);
    if (scrollProgress) {
      const docEl = document.documentElement;
      const max = Math.max(0, (docEl.scrollHeight || 0) - (window.innerHeight || 0));
      const ratio = max > 0 ? Math.min(1, Math.max(0, y / max)) : 0;
      scrollProgress.style.transform = 'scaleX(' + ratio.toFixed(4) + ')';
    }
  }
  function scheduleScrollUi() {
    if (!scrollRaf) scrollRaf = requestAnimationFrame(updateScrollUi);
  }
  if (btt || scrollProgress) {
    window.addEventListener('scroll', scheduleScrollUi, { passive: true });
    window.addEventListener('resize', scheduleScrollUi, { passive: true });
    updateScrollUi();
  }
  if (btt) btt.addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));

  // Animated Filter Chip Sliding Pill init
  initChipSlider(document.getElementById('storeChips'));
  initChipSlider(document.getElementById('budgetChips'));
  window.addEventListener('resize', refreshAllChipSliders, { passive: true });

  // High-Discount Badge Shimmer (>= 50% off)
  document.querySelectorAll('.badge-drop').forEach(badge => {
    const m = (badge.textContent || '').match(/(\d{1,2})\s*%/);
    let pct = m ? parseInt(m[1], 10) : 0;
    if (!pct) {
      const card = badge.closest('.card');
      if (card) pct = parseInt(card.getAttribute('data-drop-pct') || '0', 10) || 0;
    }
    if (pct >= 50) badge.classList.add('shimmer');
  });

  // Progressive-Enhancement Staggered Scroll Reveals
  if (!prefersReducedMotion && 'IntersectionObserver' in window) {
    const revealEls = Array.from(document.querySelectorAll('.card, .bento-card, .gift-card, .festival-card, .combo-card, .gallery-tile'));
    if (revealEls.length) {
      document.documentElement.classList.add('reveal-init');
      const revealBatch = el => {
        el.classList.add('in-view');
        const delay = parseInt(el.getAttribute('data-rv-delay') || '0', 10) || 0;
        if (delay > 0) el.style.transitionDelay = delay + 'ms';
        setTimeout(() => {
          el.style.transitionDelay = '';
          el.removeAttribute('data-rv-delay');
        }, delay + 460);
      };
      const vh = window.innerHeight || 800;
      let initIdx = 0;
      const toObserve = [];
      revealEls.forEach(el => {
        el.classList.add('reveal');
        const r = el.getBoundingClientRect();
        if (r.top < vh * 0.96 && r.bottom > 0) {
          el.setAttribute('data-rv-delay', String(Math.min(initIdx, 6) * 45));
          initIdx++;
          requestAnimationFrame(() => revealBatch(el));
        } else {
          toObserve.push(el);
        }
      });
      if (toObserve.length) {
        const io = new IntersectionObserver(entries => {
          let batchIdx = 0;
          entries.forEach(entry => {
            if (!entry.isIntersecting) return;
            const target = entry.target;
            target.setAttribute('data-rv-delay', String(Math.min(batchIdx, 6) * 45));
            batchIdx++;
            revealBatch(target);
            io.unobserve(target);
          });
        }, { threshold: 0.05, rootMargin: '0px 0px -20px 0px' });
        toObserve.forEach(el => io.observe(el));
      }
    }
  }

  // 3D Foil Tilt & Specular Glare (desktop hover + fine pointer only)
  if (canHoverTilt && !prefersReducedMotion) {
    document.querySelectorAll('.card, .spotlight').forEach(el => {
      el.classList.add('tilt-ready');
      let glare = el.querySelector(':scope > .tilt-glare');
      if (!glare) {
        glare = document.createElement('span');
        glare.className = 'tilt-glare';
        glare.setAttribute('aria-hidden', 'true');
        el.appendChild(glare);
      }
      let tiltRaf = 0;
      let lastX = 0;
      let lastY = 0;
      function applyTilt() {
        tiltRaf = 0;
        const r = el.getBoundingClientRect();
        if (!r.width || !r.height) return;
        const px = Math.min(1, Math.max(0, (lastX - r.left) / r.width));
        const py = Math.min(1, Math.max(0, (lastY - r.top) / r.height));
        const ry = (px - 0.5) * 8;
        const rx = (0.5 - py) * 8;
        el.style.setProperty('--glare-x', (px * 100).toFixed(1) + '%');
        el.style.setProperty('--glare-y', (py * 100).toFixed(1) + '%');
        el.style.transform = 'perspective(900px) rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg) translateZ(0)';
      }
      el.addEventListener('pointermove', ev => {
        if (prefersReducedMotion || ev.pointerType === 'touch') return;
        lastX = ev.clientX;
        lastY = ev.clientY;
        el.classList.add('is-tilting');
        if (!tiltRaf) tiltRaf = requestAnimationFrame(applyTilt);
      }, { passive: true });
      function resetTilt() {
        if (tiltRaf) { cancelAnimationFrame(tiltRaf); tiltRaf = 0; }
        el.classList.remove('is-tilting');
        el.style.transform = '';
      }
      el.addEventListener('pointerleave', resetTilt, { passive: true });
      el.addEventListener('pointercancel', resetTilt, { passive: true });
    });
  }

  // Ambient Motion Backdrop Canvas (zero video bytes)
  const ambientControllers = [];
  function createAmbientCanvas(canvas) {
    const ctx = canvas.getContext && canvas.getContext('2d');
    if (!ctx) return null;
    const theme = (canvas.getAttribute('data-ambient') || 'hero').toLowerCase();
    let w = 0;
    let h = 0;
    let particles = [];
    let rafId = 0;
    let inView = true;

    function targetCount() {
      return (window.innerWidth || 1024) < 768 ? 16 : 26;
    }
    function makeParticle(randomY) {
      const rand = () => Math.random();
      if (theme === 'festival') {
        const warm = rand() > 0.35;
        return {
          x: rand() * w,
          y: randomY ? rand() * h : h + 10,
          r: 1.8 + rand() * 3.2,
          vx: (rand() - 0.5) * 0.25,
          vy: -(0.22 + rand() * 0.42),
          a: 0.22 + rand() * 0.42,
          phase: rand() * Math.PI * 2,
          color: warm ? '245,158,11' : '252,211,77'
        };
      }
      if (theme === 'combo') {
        const em = rand() > 0.48;
        return {
          x: rand() * w,
          y: rand() * h,
          r: 22 + rand() * 38,
          vx: (rand() - 0.5) * 0.18,
          vy: (rand() - 0.5) * 0.16,
          a: 0.06 + rand() * 0.09,
          phase: rand() * Math.PI * 2,
          color: em ? '16,185,129' : '99,102,241'
        };
      }
      // hero / gallery: drifting soft indigo/violet bokeh petals
      const indigo = rand() > 0.45;
      return {
        x: rand() * w,
        y: rand() * h,
        r: 3.5 + rand() * 7.5,
        vx: 0.08 + rand() * 0.22,
        vy: -0.06 + rand() * 0.18,
        a: 0.10 + rand() * 0.22,
        angle: rand() * Math.PI * 2,
        spin: (rand() - 0.5) * 0.012,
        phase: rand() * Math.PI * 2,
        color: indigo ? '99,102,241' : '139,92,246'
      };
    }
    function resize() {
      const parent = canvas.parentElement;
      if (!parent) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(1, parent.clientWidth || 1);
      h = Math.max(1, parent.clientHeight || 1);
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const count = targetCount();
      if (particles.length !== count) {
        particles = [];
        for (let i = 0; i < count; i++) particles.push(makeParticle(true));
      }
      if (prefersReducedMotion) drawFrame(false);
    }
    function drawFrame(step) {
      ctx.clearRect(0, 0, w, h);
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        if (step) {
          p.phase += 0.016;
          p.x += p.vx + (theme === 'festival' ? Math.sin(p.phase) * 0.18 : 0);
          p.y += p.vy;
          if (theme === 'festival') {
            if (p.y < -12 || p.x < -16 || p.x > w + 16) particles[i] = makeParticle(false);
          } else if (theme === 'combo') {
            if (p.x < -p.r) p.x = w + p.r;
            if (p.x > w + p.r) p.x = -p.r;
            if (p.y < -p.r) p.y = h + p.r;
            if (p.y > h + p.r) p.y = -p.r;
          } else {
            p.angle += p.spin;
            if (p.x > w + 18) p.x = -18;
            if (p.y < -18) p.y = h + 18;
            if (p.y > h + 18) p.y = -18;
          }
        }
        const alpha = p.a * (0.78 + 0.22 * Math.sin(p.phase));
        if (theme === 'combo') {
          const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r);
          g.addColorStop(0, 'rgba(' + p.color + ',' + alpha.toFixed(3) + ')');
          g.addColorStop(1, 'rgba(' + p.color + ',0)');
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
          ctx.fill();
        } else if (theme === 'festival') {
          const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r * 2.6);
          g.addColorStop(0, 'rgba(' + p.color + ',' + alpha.toFixed(3) + ')');
          g.addColorStop(1, 'rgba(' + p.color + ',0)');
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r * 2.6, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(p.angle);
          ctx.fillStyle = 'rgba(' + p.color + ',' + alpha.toFixed(3) + ')';
          ctx.beginPath();
          ctx.ellipse(0, 0, p.r * 1.15, p.r * 0.62, 0, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }
    }
    function loop() {
      rafId = 0;
      if (prefersReducedMotion || document.hidden || !inView) return;
      drawFrame(true);
      rafId = requestAnimationFrame(loop);
    }
    function syncRun() {
      if (prefersReducedMotion || document.hidden || !inView) {
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        if (prefersReducedMotion) drawFrame(false);
      } else if (!rafId) {
        rafId = requestAnimationFrame(loop);
      }
    }
    if ('IntersectionObserver' in window) {
      const obs = new IntersectionObserver(entries => {
        entries.forEach(en => { inView = en.isIntersecting; });
        syncRun();
      }, { threshold: 0.01 });
      obs.observe(canvas);
    }
    resize();
    syncRun();
    return { resize, syncRun };
  }
  document.querySelectorAll('canvas.ambient-canvas[data-ambient]').forEach(cv => {
    const ctrl = createAmbientCanvas(cv);
    if (ctrl) ambientControllers.push(ctrl);
  });
  if (ambientControllers.length) {
    document.addEventListener('visibilitychange', () => ambientControllers.forEach(c => c.syncRun()));
    window.addEventListener('resize', () => ambientControllers.forEach(c => c.resize()), { passive: true });
  }
  if (reducedMotionMq && typeof reducedMotionMq.addEventListener === 'function') {
    reducedMotionMq.addEventListener('change', ev => {
      prefersReducedMotion = Boolean(ev.matches);
      if (prefersReducedMotion) {
        kbEnabled = false;
        document.documentElement.classList.remove('reveal-init');
      }
      syncKenBurns();
      ambientControllers.forEach(c => c.syncRun());
    });
  }

  // Pass 28 + Pass 29: Non-blocking live flags hydration (5-min sessionStorage cache, zero console errors)
  const LIVE_FLAGS_URL = '/api/live_flags';
  const LIVE_FLAGS_KEY = 'anim_live_flags_v1';
  const LIVE_FLAGS_TTL_MS = 5 * 60 * 1000;
  let lastLiveFlags = null;
  let activeModalCard = null;
  let activeModalCode = '';

  function sanitizeBotUsername(raw) {
    const cleaned = String(raw || '').trim().replace(/^@+/, '');
    if (!cleaned || !/^[A-Za-z0-9_]{5,64}$/.test(cleaned)) return '';
    return cleaned;
  }

  function extractAsin(code) {
    const raw = String(code || '').trim().replace(/^dp_/i, '');
    if (!raw || !/^[A-Za-z0-9_-]{3,32}$/.test(raw)) return '';
    return raw;
  }

  function isAmazonItem(card, code) {
    const href = card ? String(card.getAttribute('data-href') || '').toLowerCase() : '';
    const cLow = String(code || '').toLowerCase();
    if (cLow.indexOf('dp_') === 0) return true;
    if (href.indexOf('amazon') !== -1 || href.indexOf('/r/dp_') !== -1) return true;
    const stores = card ? String(card.getAttribute('data-stores') || '').toLowerCase() : '';
    return stores.indexOf('amazon') !== -1 && stores.indexOf('flipkart') === -1 && stores.indexOf('ajio') === -1;
  }

  function findSparkline(code, flags) {
    if (!flags || !flags.sparklines || typeof flags.sparklines !== 'object' || Array.isArray(flags.sparklines)) {
      return null;
    }
    const map = flags.sparklines;
    const asin = extractAsin(code);
    if (code && Object.prototype.hasOwnProperty.call(map, code) && map[code]) return map[code];
    if (asin && Object.prototype.hasOwnProperty.call(map, asin) && map[asin]) return map[asin];
    return null;
  }

  function findPriceGap(code, flags) {
    if (!flags || !flags.price_gaps) return null;
    const asin = extractAsin(code).toLowerCase();
    const cLow = String(code || '').trim().toLowerCase();
    if (Array.isArray(flags.price_gaps)) {
      for (let i = 0; i < flags.price_gaps.length; i++) {
        const g = flags.price_gaps[i];
        if (!g || typeof g !== 'object') continue;
        const gSku = String(g.sku_id || g.code || g.asin || '').trim().toLowerCase();
        const gAsin = gSku.replace(/^dp_/, '');
        if (gSku && (gSku === cLow || (asin && gAsin === asin))) return g;
      }
      return null;
    }
    if (typeof flags.price_gaps === 'object') {
      if (code && Object.prototype.hasOwnProperty.call(flags.price_gaps, code)) return flags.price_gaps[code];
      const rawAsin = extractAsin(code);
      if (rawAsin && Object.prototype.hasOwnProperty.call(flags.price_gaps, rawAsin)) return flags.price_gaps[rawAsin];
    }
    return null;
  }

  function sanitizeGapCopy(txt) {
    return String(txt || '')
      .replace(/always\s+cheaper/gi, 'lower price observed')
      .replace(/lowest\s+price\s+guaranteed/gi, 'verify live checkout price')
      .trim();
  }

  function renderGapBox(container, gap) {
    if (!container) return;
    container.innerHTML = '';
    if (!gap || typeof gap !== 'object') {
      container.setAttribute('hidden', '');
      return;
    }
    const lowStore = String(gap.low_store || '').trim();
    const highStore = String(gap.high_store || '').trim();
    const lowInr = Number(gap.low_inr);
    const highInr = Number(gap.high_inr);
    const checked = String(gap.checked_ist || '').trim();
    let label = sanitizeGapCopy(gap.label || '');
    if (!label && lowStore && highStore && !isNaN(lowInr) && !isNaN(highInr) && lowInr > 0 && highInr > 0) {
      label = lowStore + ' ₹' + Math.round(lowInr).toLocaleString('en-IN') +
        ' vs ' + highStore + ' ₹' + Math.round(highInr).toLocaleString('en-IN') +
        (checked ? ' (as of ' + checked + ')' : '');
    }
    if (!label) {
      container.setAttribute('hidden', '');
      return;
    }
    const disc = sanitizeGapCopy(gap.disclaimer || '') ||
      'Prices accurate as of timestamp shown; verify live checkout price at store.';
    const noteEl = document.createElement('div');
    noteEl.className = 'qv-gap-note';
    noteEl.textContent = label;
    const discEl = document.createElement('div');
    discEl.className = 'qv-gap-disclaimer';
    discEl.textContent = disc;
    container.appendChild(noteEl);
    container.appendChild(discEl);
    container.removeAttribute('hidden');
  }

  function buildSparklineSvg(sparkData, ariaLabel) {
    if (!sparkData || typeof sparkData !== 'object') return null;
    let ptsStr = String(sparkData.svg_points || '').trim();
    const rawPts = Array.isArray(sparkData.points) ? sparkData.points : [];
    if (!ptsStr && rawPts.length >= 2) {
      const vals = rawPts.map(p => Number(p && p.p)).filter(n => !isNaN(n) && n > 0);
      if (vals.length >= 2) {
        const minV = Math.min.apply(null, vals);
        const maxV = Math.max.apply(null, vals);
        const span = maxV - minV;
        const padX = 4;
        const padY = 5;
        const innerW = 160 - padX * 2;
        const innerH = 40 - padY * 2;
        ptsStr = vals.map((v, i) => {
          const x = padX + (innerW * i) / (vals.length - 1);
          const y = span > 0 ? (padY + innerH - ((v - minV) / span) * innerH) : (padY + innerH / 2);
          return x.toFixed(1) + ',' + y.toFixed(1);
        }).join(' ');
      }
    }
    if (!ptsStr || ptsStr.split(/\s+/).length < 2) return null;
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'qv-sparkline-svg');
    svg.setAttribute('role', 'img');
    svg.setAttribute('width', '160');
    svg.setAttribute('height', '40');
    svg.setAttribute('viewBox', '0 0 160 40');
    svg.setAttribute('aria-label', ariaLabel);
    const titleEl = document.createElementNS(ns, 'title');
    titleEl.textContent = ariaLabel;
    svg.appendChild(titleEl);
    const poly = document.createElementNS(ns, 'polyline');
    poly.setAttribute('fill', 'none');
    poly.setAttribute('stroke', '#10B981');
    poly.setAttribute('stroke-width', '2');
    poly.setAttribute('stroke-linecap', 'round');
    poly.setAttribute('stroke-linejoin', 'round');
    poly.setAttribute('points', ptsStr);
    svg.appendChild(poly);
    return svg;
  }

  function ensureModalPass29Nodes() {
    if (!modalBg) return { sparkBox: null, gapBox: null, watchBtn: null };
    const body = modalBg.querySelector('.modal-body');
    if (!body) return { sparkBox: null, gapBox: null, watchBtn: null };
    const actions = body.querySelector('.modal-actions');
    let sparkBox = document.getElementById('modalSparkline');
    if (!sparkBox) {
      sparkBox = document.createElement('div');
      sparkBox.id = 'modalSparkline';
      sparkBox.className = 'qv-sparkline-box';
      sparkBox.setAttribute('aria-live', 'polite');
      if (actions) body.insertBefore(sparkBox, actions);
      else body.appendChild(sparkBox);
    }
    let gapBox = document.getElementById('modalGap');
    if (!gapBox) {
      gapBox = document.createElement('div');
      gapBox.id = 'modalGap';
      gapBox.className = 'qv-gap-box';
      gapBox.setAttribute('hidden', '');
      if (actions) body.insertBefore(gapBox, actions);
      else body.appendChild(gapBox);
    }
    let watchBtn = document.getElementById('modalWatchBtn');
    if (!watchBtn) {
      watchBtn = document.createElement('a');
      watchBtn.id = 'modalWatchBtn';
      watchBtn.className = 'qv-watch-btn';
      watchBtn.target = '_blank';
      watchBtn.rel = 'noopener noreferrer';
      watchBtn.textContent = '🔔 Watch Restock';
      watchBtn.setAttribute('hidden', '');
      if (actions) body.insertBefore(watchBtn, actions);
      else body.appendChild(watchBtn);
    }
    return { sparkBox, gapBox, watchBtn };
  }

  function renderModalPass29(card, code) {
    activeModalCard = card || null;
    activeModalCode = String(code || '').trim();
    const nodes = ensureModalPass29Nodes();
    const flags = lastLiveFlags;
    const isAmz = isAmazonItem(card, activeModalCode);
    const approved = Boolean(flags && flags.amazon_price_tracking_approved === true);
    const spark = findSparkline(activeModalCode, flags);

    if (nodes.sparkBox) {
      nodes.sparkBox.innerHTML = '';
      const sparkAllowed = (!isAmz || approved) && spark && spark.enabled !== false;
      const checkedTs = spark && spark.checked_ist ? String(spark.checked_ist).trim() : '';
      let svgEl = null;
      if (sparkAllowed) {
        const minV = Number(spark.min);
        const maxV = Number(spark.max);
        const latestV = Number(spark.latest);
        const hasRange = !isNaN(minV) && !isNaN(maxV) && minV > 0 && maxV > 0;
        const aria = '30-day price trend' +
          (hasRange ? (': ₹' + Math.round(minV).toLocaleString('en-IN') + ' to ₹' + Math.round(maxV).toLocaleString('en-IN')) : '') +
          (checkedTs ? (', checked ' + checkedTs) : '');
        svgEl = buildSparklineSvg(spark, aria);
        if (svgEl) {
          const head = document.createElement('div');
          head.className = 'qv-sparkline-head';
          const lbl = document.createElement('span');
          lbl.textContent = '30-Day Price Trend';
          const tsSpan = document.createElement('span');
          tsSpan.textContent = checkedTs || 'Updated daily';
          head.appendChild(lbl);
          head.appendChild(tsSpan);
          nodes.sparkBox.appendChild(head);
          nodes.sparkBox.appendChild(svgEl);
          const meta = document.createElement('div');
          meta.className = 'qv-sparkline-meta';
          const parts = [];
          if (hasRange) parts.push('Range ₹' + Math.round(minV).toLocaleString('en-IN') + '–₹' + Math.round(maxV).toLocaleString('en-IN'));
          if (!isNaN(latestV) && latestV > 0) parts.push('Latest ₹' + Math.round(latestV).toLocaleString('en-IN'));
          meta.textContent = parts.join(' · ') || 'Observed store snapshots';
          nodes.sparkBox.appendChild(meta);
        }
      }
      if (!svgEl) {
        const fb = document.createElement('div');
        fb.className = 'qv-sparkline-fallback';
        fb.textContent = checkedTs
          ? ('Check live price at store (last checked ' + checkedTs + ').')
          : 'Check live price at store — verify current checkout price before ordering.';
        nodes.sparkBox.appendChild(fb);
      }
    }

    if (nodes.gapBox) {
      renderGapBox(nodes.gapBox, findPriceGap(activeModalCode, flags));
    }

    if (nodes.watchBtn) {
      const botUser = sanitizeBotUsername(flags && flags.watch_bot_username);
      const asin = extractAsin(activeModalCode);
      if (botUser && asin) {
        nodes.watchBtn.href = 'https://t.me/' + encodeURIComponent(botUser) + '?start=watch_' + encodeURIComponent(asin);
        nodes.watchBtn.removeAttribute('hidden');
      } else {
        nodes.watchBtn.setAttribute('hidden', '');
      }
    }
  }

  function toLowerSet(val) {
    const out = new Set();
    if (Array.isArray(val)) {
      val.forEach(item => {
        const s = String(item || '').trim().toLowerCase();
        if (s) out.add(s);
      });
    }
    return out;
  }

  function toCodeSet(val) {
    const out = new Set();
    if (Array.isArray(val)) {
      val.forEach(item => {
        const s = String(item || '').trim();
        if (s) out.add(s);
      });
    }
    return out;
  }

  function normalizeBundleDrops(val) {
    const out = new Set();
    if (Array.isArray(val)) {
      val.forEach(item => {
        if (typeof item === 'string') {
          const s = item.trim().toLowerCase();
          if (s) out.add(s);
        } else if (item && typeof item === 'object') {
          const id = String(item.id || item.bundle || '').trim().toLowerCase();
          if (id) out.add(id);
        }
      });
    } else if (val && typeof val === 'object') {
      Object.keys(val).forEach(k => {
        if (val[k]) out.add(String(k).trim().toLowerCase());
      });
    }
    return out;
  }

  function getPartnerKey(linkEl) {
    if (!linkEl) return '';
    if (linkEl.classList.contains('ek-link')) return 'flipkart';
    if (linkEl.classList.contains('gc-link')) return 'ajio';
    const href = (linkEl.getAttribute('href') || '').toLowerCase();
    if (href.includes('fktr.in') || href.includes('flipkart')) return 'flipkart';
    if (href.includes('grbcsh.in') || href.includes('ajio')) return 'ajio';
    return '';
  }

  function isPartnerLinkDisabled(linkEl, disabledSet) {
    if (!linkEl || !disabledSet.size) return false;
    const key = getPartnerKey(linkEl);
    if (key === 'flipkart') return disabledSet.has('flipkart') || disabledSet.has('earnkaro');
    if (key === 'ajio') return disabledSet.has('ajio') || disabledSet.has('grabcash');
    return false;
  }

  function applyLiveFlags(flags) {
    if (!flags || typeof flags !== 'object') return;
    lastLiveFlags = flags;
    const low30dSet = toCodeSet(flags.low30d_codes);
    const restockSet = toCodeSet(flags.restock_codes);
    const coupons = (flags.coupons && typeof flags.coupons === 'object' && !Array.isArray(flags.coupons)) ? flags.coupons : {};
    const storeWinners = (flags.store_winners && typeof flags.store_winners === 'object' && !Array.isArray(flags.store_winners)) ? flags.store_winners : {};
    const disabledSet = toLowerSet(flags.disabled_partners);
    const bundleDropsSet = normalizeBundleDrops(flags.bundle_drops);
    const watchBot = sanitizeBotUsername(flags.watch_bot_username);

    cards.forEach(card => {
      const code = (card.getAttribute('data-code') || '').trim();
      if (!code) return;
      const body = card.querySelector('.card-body');
      let metaPills = card.querySelector('.meta-pills');
      const needsPill = low30dSet.has(code) || restockSet.has(code) || (typeof coupons[code] === 'string' && coupons[code].trim());
      if (needsPill && !metaPills && body) {
        metaPills = document.createElement('div');
        metaPills.className = 'meta-pills';
        const actions = body.querySelector('.card-actions');
        if (actions) body.insertBefore(metaPills, actions);
        else body.appendChild(metaPills);
      }
      if (metaPills) {
        if (low30dSet.has(code) && !metaPills.querySelector('.badge-low30d')) {
          const b = document.createElement('span');
          b.className = 'badge-low30d';
          b.textContent = '⬇ 30d Low';
          metaPills.appendChild(b);
        }
        if (restockSet.has(code) && !metaPills.querySelector('.badge-restock')) {
          const b = document.createElement('span');
          b.className = 'badge-restock';
          b.textContent = '● Back in Stock';
          metaPills.appendChild(b);
        }
        if (Object.prototype.hasOwnProperty.call(coupons, code)) {
          const note = String(coupons[code] || '').trim().slice(0, 64);
          if (note && !metaPills.querySelector('.badge-coupon')) {
            const b = document.createElement('span');
            b.className = 'badge-coupon';
            b.textContent = '🏷 ' + note;
            metaPills.appendChild(b);
          }
        }
      }

      const cat = (card.getAttribute('data-cat') || '').trim().toLowerCase();
      const rawWinner = cat && Object.prototype.hasOwnProperty.call(storeWinners, cat) ? storeWinners[cat] : '';
      const winner = String(
        typeof rawWinner === 'string'
          ? rawWinner
          : (rawWinner && typeof rawWinner === 'object' ? (rawWinner.winner || '') : '')
      ).trim().toLowerCase();

      card.querySelectorAll('.partner-links a').forEach(link => {
        if (isPartnerLinkDisabled(link, disabledSet)) {
          link.classList.add('partner-disabled');
          link.setAttribute('aria-hidden', 'true');
          link.setAttribute('tabindex', '-1');
          return;
        }
        const pKey = getPartnerKey(link);
        if (pKey && winner && pKey === winner) {
          link.classList.add('store-winner');
          if (!link.querySelector('.store-winner-pill')) {
            const pill = document.createElement('span');
            pill.className = 'store-winner-pill';
            pill.textContent = '★ Top Pick';
            link.appendChild(pill);
          }
        }
      });
    });

    if (disabledSet.size) {
      document.querySelectorAll('.partner-links a').forEach(link => {
        if (isPartnerLinkDisabled(link, disabledSet)) {
          link.classList.add('partner-disabled');
          link.setAttribute('aria-hidden', 'true');
          link.setAttribute('tabindex', '-1');
        }
      });
    }

    if (bundleDropsSet.size) {
      comboCards.forEach(cc => {
        const bid = (cc.getAttribute('data-bundle') || '').trim().toLowerCase();
        if (!bid || !bundleDropsSet.has(bid)) return;
        if (cc.querySelector('.badge-bundle-drop')) return;
        const badge = document.createElement('span');
        badge.className = 'badge-bundle-drop';
        badge.textContent = 'Price Dropped';
        const heading = cc.querySelector('h2, h3');
        if (heading && heading.parentNode === cc) {
          heading.insertAdjacentElement('afterend', badge);
        } else {
          cc.insertBefore(badge, cc.firstChild);
        }
      });
    }

    // Pass 29: OOS Watch Restock CTA on cards (only when watch_bot_username is configured)
    if (watchBot) {
      cards.forEach(card => {
        if (card.getAttribute('data-in-stock') !== '0') return;
        const code = (card.getAttribute('data-code') || '').trim();
        const asin = extractAsin(code);
        if (!asin || card.querySelector('.card-watch-btn')) return;
        const body = card.querySelector('.card-body');
        if (!body) return;
        const wb = document.createElement('a');
        wb.className = 'card-watch-btn';
        wb.href = 'https://t.me/' + encodeURIComponent(watchBot) + '?start=watch_' + encodeURIComponent(asin);
        wb.target = '_blank';
        wb.rel = 'noopener noreferrer';
        wb.textContent = '🔔 Watch Restock';
        body.appendChild(wb);
      });
    }

    // Pass 29: Neutral ASCI-compliant cross-store price gap notes on /deals/weekly-top-5
    document.querySelectorAll('.top5-gap-slot[data-code]').forEach(slot => {
      const code = (slot.getAttribute('data-code') || '').trim();
      const gap = findPriceGap(code, flags);
      if (gap) {
        slot.classList.add('qv-gap-box');
        renderGapBox(slot, gap);
      } else {
        slot.innerHTML = '';
        slot.setAttribute('hidden', '');
      }
    });

    if (modalBg && modalBg.classList.contains('open') && activeModalCode) {
      renderModalPass29(activeModalCard, activeModalCode);
    }
  }

  function initLiveFlags() {
    try {
      const raw = sessionStorage.getItem(LIVE_FLAGS_KEY);
      if (raw) {
        const cached = JSON.parse(raw);
        if (cached && typeof cached === 'object' && (Date.now() - (cached.ts || 0)) < LIVE_FLAGS_TTL_MS && cached.data) {
          applyLiveFlags(cached.data);
          return;
        }
      }
    } catch (e) {}
    if (!window.fetch) return;
    try {
      fetch(LIVE_FLAGS_URL, { method: 'GET', mode: 'cors', credentials: 'omit' })
        .then(res => (res && res.ok) ? res.json() : null)
        .then(data => {
          if (!data || typeof data !== 'object') return;
          try {
            sessionStorage.setItem(LIVE_FLAGS_KEY, JSON.stringify({ ts: Date.now(), data }));
          } catch (e) {}
          applyLiveFlags(data);
        })
        .catch(() => {});
    } catch (e) {}
  }

  function initPublicStatsPill() {
    const pill = document.getElementById('livePublicStatsPill');
    if (!pill || !window.fetch) return;
    try {
      fetch('/api/public-stats', { method: 'GET', credentials: 'omit' })
        .then(res => (res && res.ok) ? res.json() : null)
        .then(data => {
          if (!data || data.ok !== true) return;
          const total = Number(data.deals_total);
          if (!Number.isFinite(total) || total <= 0) return;
          pill.textContent = '✓ ' + Math.round(total) + ' verified finds · checked daily';
          pill.hidden = false;
        })
        .catch(() => {});
    } catch (e) {}
  }

  function initPass49StitchMotion() {
    const cards = Array.from(document.querySelectorAll('.card, .bento-card, .gift-card, .combo-card'));
    cards.forEach((card) => {
      card.classList.add('deal-card-lift');
      const txt = String(card.textContent || '').toLowerCase();
      if (/\b(jujutsu kaisen|jjk|gojo|sukuna|megumi)\b/.test(txt)) {
        card.classList.add('series-accent-jjk');
      } else if (/\b(demon slayer|tanjiro|nezuko|giyu|zenitsu)\b/.test(txt)) {
        card.classList.add('series-accent-ds');
      } else if (/\b(attack on titan|aot|eren|levi)\b/.test(txt)) {
        card.classList.add('series-accent-aot');
      } else if (/\b(one piece|luffy|zoro|sanji)\b/.test(txt)) {
        card.classList.add('series-accent-op');
      }

      if (card.classList.contains('card') && !card.querySelector('.pin-it-btn')) {
        const titleEl = card.querySelector('h3, h2, .card-title');
        const imgEl = card.querySelector('img');
        const desc = titleEl ? String(titleEl.textContent || '').trim().slice(0, 180) : document.title;
        const rawSrc = imgEl ? (imgEl.getAttribute('src') || imgEl.getAttribute('data-src') || '') : '';
        const mediaUrl = rawSrc && rawSrc.startsWith('http') ? rawSrc : (window.location.origin + '/og/weekly-top-5-pin.png');
        const pinHref =
          'https://www.pinterest.com/pin/create/button/?url=' +
          encodeURIComponent(window.location.href) +
          '&media=' + encodeURIComponent(mediaUrl) +
          '&description=' + encodeURIComponent(desc);
        const actions = card.querySelector('.card-actions, .actions, .card-foot') || card;
        const a = document.createElement('a');
        a.className = 'pin-it-btn';
        a.href = pinHref;
        a.target = '_blank';
        a.rel = 'noopener noreferrer nofollow';
        a.setAttribute('aria-label', 'Save to Pinterest');
        a.textContent = '📌 Pin It';
        actions.appendChild(a);
      }
    });
  }

  function initPass51EditorialBrackets() {
    const headings = Array.from(document.querySelectorAll('main section > h2, .section-head > h2'));
    headings.forEach((h) => {
      if (!h.classList.contains('editorial-heading') && h.textContent && h.textContent.trim().length > 2) {
        h.classList.add('editorial-heading');
      }
    });
  }

  initLiveFlags();
  initPublicStatsPill();
  initPass49StitchMotion();
  initPass51EditorialBrackets();
})();
