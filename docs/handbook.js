'use strict';
// This offline manual never runs or uploads a command; it only copies selected text.
document.getElementById('print').addEventListener('click', () => window.print());
for (const block of document.querySelectorAll('pre code.language-powershell')) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'copy';
  button.textContent = 'نسخ الأوامر';
  button.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(block.textContent.trim());
      button.textContent = 'تم النسخ';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(block);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = 'اضغط Ctrl+C';
    }
    setTimeout(() => { button.textContent = 'نسخ الأوامر'; }, 3000);
  });
  block.parentElement.before(button);
}
function highlight() {
  let active = 'start';
  for (const section of document.querySelectorAll('article')) {
    if (section.getBoundingClientRect().top < 180) active = section.id;
  }
  for (const link of document.querySelectorAll('nav a')) {
    if (link.hash === '#' + active) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
}
highlight();
window.addEventListener('scroll', highlight, { passive: true });
