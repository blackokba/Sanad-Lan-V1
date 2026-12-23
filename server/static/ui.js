'use strict';
// No dynamic HTML rendering. All server-provided text goes through Jinja escaping.
const shade = document.getElementById('shade');
function toggleDrawer(open) {
  document.body.classList.toggle('drawer', open);
  if (shade) shade.hidden = !open;
  document.querySelectorAll('.menu-trigger').forEach(button => button.setAttribute('aria-expanded', String(open)));
}
document.querySelectorAll('.menu-trigger').forEach(button => {
  button.addEventListener('click', () => toggleDrawer(!document.body.classList.contains('drawer')));
});
shade?.addEventListener('click', () => toggleDrawer(false));
window.addEventListener('keydown', event => { if (event.key === 'Escape') toggleDrawer(false); });
document.querySelectorAll('form[data-confirm]').forEach(form => {
  form.addEventListener('submit', event => { if (!window.confirm(form.dataset.confirm)) event.preventDefault(); });
});
document.querySelector('input[name="image"]')?.addEventListener('change', event => {
  const field = event.target;
  const image = field.files[0];
  field.setCustomValidity(image && (image.size > 4 * 1024 * 1024 || !['image/png', 'image/jpeg'].includes(image.type)) ? 'اختر صورة PNG أو JPEG بحد أقصى 4 ميبيبايت.' : '');
  field.reportValidity();
});
const purchase = document.querySelector('input[name="purchased_on"]');
if (purchase) {
  const setMin = () => { document.querySelector('input[name="warranty_end"]').min = purchase.value; };
  purchase.addEventListener('change', setMin);
  setMin();
}
document.getElementById('go-back')?.addEventListener('click', () => {
  if (history.length > 1) history.back(); else location.assign('/');
});
document.getElementById('copy-token')?.addEventListener('click', async event => {
  const input = document.getElementById('device-token');
  const button = event.currentTarget;
  input.select();
  try {
    await navigator.clipboard.writeText(input.value);
    button.textContent = 'تم النسخ';
  } catch {
    button.textContent = 'اضغط Ctrl+C لنسخ الرمز المحدد';
  }
});
const badge = document.getElementById('alert-count');
if (badge) {
  async function fetchCount() {
    if (document.hidden) return;
    try {
      const response = await fetch('/alerts/count', {cache:'no-store', redirect:'error'});
      if (!response.ok) throw Error();
      const value = await response.json();
      badge.hidden = !value.count;
      badge.textContent = String(value.count);
      badge.title = 'التنبيهات النشطة';
    } catch {
      badge.hidden = false;
      badge.textContent = '!';
      badge.title = 'تعذّر التحديث. راجع اتصالك أو سجّل الدخول مجددًا.';
    }
  }
  fetchCount();
  setInterval(fetchCount, 60000);
}
