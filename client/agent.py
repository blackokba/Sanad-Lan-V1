"""Interactive Windows tray program. Run with python -m client.agent."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import sys
from threading import Thread
from tkinter import filedialog, messagebox
import webbrowser

import customtkinter as ui
from PIL import Image, ImageDraw
import pystray
import win32crypt

from client.core import ClientError, Connection, metrics

APP_DIR = Path(os.environ['LOCALAPPDATA']) / 'Sanad'
CONFIG = APP_DIR / 'pairing.dat'
CA = APP_DIR / 'ca.pem'
LEVELS = {'عادية': 'normal', 'منخفضة': 'low', 'مرتفعة': 'high', 'عاجلة': 'urgent'}


def save_config(site, token):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({'site': site, 'token': token}).encode('utf-8')
    encrypted = win32crypt.CryptProtectData(raw, 'Sanad pairing', None, None, None, 1)
    temp = CONFIG.with_suffix('.new')
    temp.write_bytes(encrypted)
    temp.replace(CONFIG)


def connect(site, token):
    return Connection(site, token, CA if CA.is_file() else None)


def load_config():
    if not CONFIG.is_file():
        return None
    _, data = win32crypt.CryptUnprotectData(CONFIG.read_bytes(), None, None, None, 1)
    record = json.loads(data.decode('utf-8'))
    return connect(record['site'], record['token'])


def tray_image():
    image = Image.new('RGBA', (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((2, 2, 62, 62), radius=16, fill='#245be8')
    draw.polygon([(10, 23), (32, 11), (54, 23), (32, 35)], fill='white')
    for y in (32, 41):
        draw.line([(12, y), (32, y+11), (52, y)], fill='white', width=4)
    return image


class Agent(ui.CTk):
    def __init__(self):
        super().__init__()
        self.title('سند | الدعم الفني')
        self.geometry('540x715')
        self.minsize(440, 550)
        self.events = Queue()
        self.link = None
        self.image_path = None
        self.checking = False
        self.tray_ready = False
        self.sending = False
        self.generation = 0
        self.protocol('WM_DELETE_WINDOW', self.hide)
        self.main_font = ui.CTkFont('Segoe UI', 16)
        self.heading_font = ui.CTkFont('Segoe UI', 21, 'bold')
        self.status = ui.CTkLabel(self, text='سند  ·  الدعم الفني', font=self.heading_font, text_color='#2555cc')
        self.status.pack(fill='x', padx=14, pady=(16, 4))
        self.panel = ui.CTkScrollableFrame(self, fg_color='transparent')
        self.panel.pack(fill='both', expand=True, padx=15, pady=8)
        self.tray = pystray.Icon('Sanad', tray_image(), 'سند · الدعم الفني', menu=pystray.Menu(
            pystray.MenuItem('إظهار سند وإرسال تذكرة', lambda: self.events.put(('show',)), default=True),
            pystray.MenuItem('تحديث الحالة', lambda: self.events.put(('refresh',))),
            pystray.MenuItem('خروج', lambda: self.events.put(('quit',))),
        ))
        Thread(target=self.tray_loop, daemon=True).start()
        self.after(100, self.drain)
        self.after(60000, self.periodic)
        try:
            self.link = load_config()
        except Exception:
            messagebox.showwarning('سند', 'تعذّرت قراءة الربط المحمي. أعد الربط من حساب Windows الحالي.')
        if self.link:
            self.form()
            self.refresh()
        else:
            self.setup()

    def tray_loop(self):
        def visible(icon):
            icon.visible = True
            self.events.put(('ready',))
        try:
            self.tray.run(setup=visible)
        except Exception:
            self.events.put(('tray_failed',))

    def label(self, value, **kw):
        widget = ui.CTkLabel(self.panel, text=value, font=self.main_font, anchor='e', justify='right', wraplength=395, **kw)
        widget.pack(fill='x', padx=12, pady=5)
        return widget

    def entry(self, **kw):
        widget = ui.CTkEntry(self.panel, font=self.main_font, height=39, **kw)
        widget.pack(fill='x', padx=12, pady=4)
        return widget

    def button(self, title, callback, alt=False):
        button = ui.CTkButton(self.panel, text=title, height=39, font=self.main_font, command=callback,
                              fg_color='#e6edff' if alt else '#245be8', hover_color='#d5def5' if alt else '#1145bb',
                              text_color='#1a3976' if alt else 'white')
        button.pack(fill='x', padx=12, pady=5)
        return button

    def clear(self):
        for widget in self.panel.winfo_children():
            widget.destroy()
        self.image_path = None

    def setup(self):
        self.clear()
        self.label('ربط جهاز Windows بالخادم المحلي')
        self.label('عند الربط يُرسل اسم الحاسوب وحالة المعالج والذاكرة وقرص المستخدم وعدادات الشبكة كل دقيقة. لا تُلتقط صور تلقائيًا.')
        self.label('عنوان الخادم الداخلي مع HTTPS')
        self.site = self.entry()
        self.label('رمز الحاسوب الذي أصدره المدير')
        self.token = self.entry(show='•')
        self.button('حفظ الرمز المحمي وبدء الإبلاغ', self.pair)
        self.button('خروج', self.quit_agent, True)

    def pair(self):
        try:
            link = connect(self.site.get().strip(), self.token.get().strip())
            save_config(link.site, link.token)
            self.link = link
            self.generation += 1
            self.form()
            self.refresh()
        except ClientError as error:
            messagebox.showerror('سند', str(error))
        except Exception:
            messagebox.showerror('سند', 'تعذّر حفظ الرمز بأمان في حساب Windows.')

    def forget(self):
        if self.sending or not messagebox.askyesno('سند', 'إزالة الربط من هذا الحساب؟ اطلب من المدير إبطال الرمز على الخادم أيضًا.'):
            return
        try:
            CONFIG.unlink(missing_ok=True)
        except OSError:
            messagebox.showerror('سند', 'تعذّر حذف ملف الربط.')
            return
        self.link = None
        self.generation += 1
        self.checking = False
        self.setup()

    def form(self):
        self.clear()
        self.connection_state = self.label('بانتظار القراءة الأولى…')
        self.announcements = self.label('')
        self.label('تذكرة جديدة  ·  العنوان')
        self.subject = self.entry(justify='right')
        self.label('وصف المشكلة')
        self.body = ui.CTkTextbox(self.panel, height=98, font=self.main_font, wrap='word')
        self.body.pack(fill='x', padx=12, pady=5)
        self.priority = ui.CTkOptionMenu(self.panel, values=list(LEVELS), font=self.main_font)
        self.priority.pack(fill='x', padx=12, pady=5)
        self.attach = self.button('إرفاق صورة أو لقطة محفوظة', self.choose_image, True)
        self.send_btn = self.button('إرسال التذكرة', self.send)
        self.button('فتح الموقع لمتابعة التذاكر والموافقات', lambda: webbrowser.open(self.link.site + '/'), True)
        self.button('تصغير إلى شريط النظام', self.hide, True)
        self.button('إزالة الربط المحلي', self.forget, True)
        self.button('خروج', self.quit_agent, True)

    def choose_image(self):
        if self.image_path:
            self.image_path = None
            self.attach.configure(text='إرفاق صورة أو لقطة محفوظة')
            return
        selected = filedialog.askopenfilename(title='صورة المشكلة', filetypes=[('PNG / JPEG', '*.png *.jpg *.jpeg')])
        if selected:
            self.image_path = selected
            self.attach.configure(text='إزالة المرفق: ' + Path(selected).name[:34])

    def send(self):
        if not self.link or self.sending:
            return
        self.sending = True
        self.send_btn.configure(state='disabled', text='جارٍ الإرسال…')
        payload = (self.subject.get(), self.body.get('1.0', 'end').strip(), LEVELS[self.priority.get()], self.image_path)
        self.run_job('sent', self.link.ticket, *payload)

    def periodic(self):
        self.refresh()
        self.after(60000, self.periodic)

    def run_job(self, kind, fn, *args):
        generation = self.generation
        def worker():
            try:
                self.events.put((kind, generation, fn(*args), None))
            except ClientError as exc:
                self.events.put((kind, generation, None, str(exc)))
            except Exception:
                self.events.put((kind, generation, None, 'تعذّر إكمال العملية. راجع الشبكة والملف المحدد.'))
        Thread(target=worker, daemon=True).start()

    def refresh(self):
        if self.link and not self.checking:
            self.checking = True
            link = self.link
            self.run_job('pulse', lambda: link.heartbeat(metrics()))

    def drain(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == 'ready':
                    self.tray_ready = True
                elif kind == 'tray_failed':
                    self.tray_ready = False
                    self.deiconify()
                    messagebox.showwarning('سند', 'تعذّر تشغيل الأيقونة. أبقِ هذه النافذة ظاهرة أو اخرج.')
                elif kind == 'show':
                    self.deiconify()
                    self.lift()
                elif kind == 'refresh':
                    self.refresh()
                elif kind == 'quit':
                    self.quit_agent()
                    return
                elif event[1] == self.generation and self.link:
                    data, error = event[2:]
                    if kind == 'pulse':
                        self.checking = False
                        self.connection_state.configure(text=error or 'متصل  ·  إرسال حالة الجهاز كل دقيقة')
                        self.announcements.configure(text='' if error else ('\n\n'.join(t + '\n' + m for t, m in data) or 'لا توجد إعلانات جديدة.'))
                    elif kind == 'sent':
                        self.sending = False
                        self.send_btn.configure(state='normal', text='إرسال التذكرة')
                        if error:
                            messagebox.showerror('سند', error)
                        else:
                            self.subject.delete(0, 'end')
                            self.body.delete('1.0', 'end')
                            if self.image_path:
                                self.choose_image()
                            messagebox.showinfo('سند', f'سُجّلت التذكرة رقم {data}')
        except Empty:
            self.after(120, self.drain)

    def hide(self):
        if self.tray_ready:
            self.withdraw()
        else:
            self.iconify()

    def quit_agent(self):
        if self.tray_ready:
            self.tray.stop()
        self.destroy()


if __name__ == '__main__':
    if sys.platform != 'win32':
        raise SystemExit('Windows is required for the tray application.')
    ui.set_appearance_mode('light')
    Agent().mainloop()
