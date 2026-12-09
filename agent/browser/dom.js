// Runs in the page. Tags visible interactive elements with data-shopper-id and returns what the runner needs.
// No shop-specific selectors: roles and visible text only. Hidden inputs are never returned.
() => {
  const SELECTOR = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], [role=textbox]';
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  };
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const roleOf = (el) => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button') return 'button';
    if (tag === 'select') return 'select';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      return ['button', 'submit', 'reset'].includes(type) ? 'button' : 'textbox';
    }
    return el.getAttribute('role') || 'control';
  };
  // Never echo what was typed into a text box (phone numbers, one-time codes): only labels and placeholders.
  const nameOf = (el) => clean(
    el.getAttribute('aria-label') ||
    (el.tagName === 'INPUT' && ['button', 'submit'].includes(el.type) ? el.value : '') ||
    (roleOf(el) === 'textbox' ? '' : el.innerText) ||
    el.getAttribute('placeholder') ||
    el.getAttribute('title') ||
    el.name
  );
  const contextOf = (el) => {
    // nearest ancestor whose text is short enough to be a product card or form row
    let node = el.parentElement;
    for (let depth = 0; node && depth < 4; depth++, node = node.parentElement) {
      const text = clean(node.innerText);
      if (text && text.length <= 160 && text !== nameOf(el)) return text;
    }
    return '';
  };

  document.querySelectorAll('[data-shopper-id]').forEach((el) => el.removeAttribute('data-shopper-id'));
  const elements = [];
  let id = 0;
  document.querySelectorAll(SELECTOR).forEach((el) => {
    if (!visible(el) || el.disabled) return;
    id += 1;
    el.setAttribute('data-shopper-id', String(id));
    elements.push({ id, role: roleOf(el), name: nameOf(el), context: contextOf(el) });
  });

  const errors = Array.from(document.querySelectorAll('[role=alert], .err, .error'))
    .filter(visible).map((el) => clean(el.innerText)).filter(Boolean);
  const main = document.querySelector('main') || document.body;
  return {
    title: clean(document.title),
    text: (main.innerText || '').replace(/\n{3,}/g, '\n\n').trim().slice(0, 4000),
    elements,
    errors,
  };
}
