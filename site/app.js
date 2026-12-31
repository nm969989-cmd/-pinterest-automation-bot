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
          // "Newest": descending verified/catalog index (distinct from Featured ascending order)
          const va = parseInt(a.getAttribute('data-verified-idx') || a.getAttribute('data-orig-idx') || '0', 10);
          const vb = parseInt(b.getAttribute('data-verified-idx') || b.getAttribute('data-orig-idx') || '0', 10);
          return vb - va;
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
  const wishSet = loadWishlist();
  function syncWishUi() {
    document.querySelectorAll('.js-wish[data-code]').forEach(btn => {
      const code = btn.getAttribute('data-code') || '';
      const saved = wishSet.has(code);
      btn.classList.toggle('saved', saved);
      btn.setAttribute('aria-pressed', saved ? 'true' : 'false');
      btn.textContent = saved ? '♥' : '♡';
    });
    const wc = document.getElementById('wishCount');
    if (wc) wc.textContent = String(wishSet.size);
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
      if (wishSet.has(code)) wishSet.delete(code);
      else wishSet.add(code);
      saveWishlist(wishSet);
      syncWishUi();
      if (activeBudget === 'saved') apply();
    });
  });
  syncWishUi();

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
    if (totalEl) totalEl.textContent = formatAmount(total, activeCur);
    if (saveEl) {
      saveEl.textContent = savings > 0 ? ('Save ' + formatAmount(savings, activeCur)) : 'Select items';
      saveEl.style.display = savings > 0 ? '' : 'none';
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
    comboCards.forEach(updateComboCard);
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
      const card = btn.closest('.card');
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

  // Track primary buy CTA, thumbnail, and WhatsApp share clicks anonymously
  document.addEventListener('click', e => {
    const a = e.target && e.target.closest ? e.target.closest('.card .cta, .card .thumb, .card .wa-btn, .spotlight, #modalCta, .ek-link, .gc-link') : null;
    if (!a) return;
    let code = '';
    const card = a.closest('.card');
    if (card) code = card.getAttribute('data-code') || '';
    else {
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
      const isInternal = merchHref.startsWith('/') && !merchHref.startsWith('/r/');
      lbMerch.href = merchHref;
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
    if (!wasOpen && lbClose && typeof lbClose.focus === 'function') {
      try { lbClose.focus(); } catch (err) {}
    }
  }
  function closeLightbox() {
    if (!lbBg || !lbBg.classList.contains('open')) return;
    lbBg.classList.remove('open');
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

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') { closeModal(); closeLightbox(); closeDrawer(); }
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
  const btt = document.getElementById('bttBtn');
  if (btt) {
    window.addEventListener('scroll', () => {
      btt.classList.toggle('show', window.scrollY > 500);
    }, { passive: true });
    btt.addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));
  }
})();
