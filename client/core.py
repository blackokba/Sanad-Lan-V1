"""Bounded telemetry and a narrow HTTP protocol. There is no command channel."""
import json
import os
from pathlib import Path
import re
import socket
from urllib.parse import urlsplit

import psutil
import requests


class ClientError(Exception):
    """A message safe to show without request headers or credentials."""


def validate_site(value):
    value = value.strip().rstrip('/')
    try:
        spec = urlsplit(value)
        if not spec.hostname or not re.fullmatch(r'[a-z0-9.-]+(:[0-9]{1,5})?', spec.netloc) or spec.port == 0:
            raise ValueError
        if spec.path or spec.query or spec.fragment or not value.isascii():
            raise ValueError
    except ValueError:
        raise ClientError('أدخل عنوان الخادم فقط، دون مسار أو بيانات دخول.') from None
    if spec.scheme != 'https' and not (spec.scheme == 'http' and spec.hostname in {'127.0.0.1', 'localhost'}):
        raise ClientError('يلزم استخدام HTTPS خارج الحاسوب المحلي.')
    return value


def metrics():
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(Path.home().anchor or os.path.abspath(os.sep))
    net = psutil.net_io_counters()
    if net is None:
        raise ClientError('تعذّرت قراءة عدادات الشبكة.')
    return {
        'hostname': socket.gethostname(),
        'cpu_percent': psutil.cpu_percent(interval=0.35),
        'memory_percent': memory.percent,
        'memory_gib': round(memory.total / 2**30, 2),
        'disk_total_gib': round(disk.total / 2**30, 2),
        'disk_free_gib': round(disk.free / 2**30, 2),
        'sent_mib': round(net.bytes_sent / 2**20, 2),
        'received_mib': round(net.bytes_recv / 2**20, 2),
    }


class Connection:
    def __init__(self, site, token, ca_bundle=None):
        self.site = validate_site(site)
        if not re.fullmatch(r'[A-Za-z0-9_-]{54}', token):
            raise ClientError('راجع رمز الربط الذي أصدره المدير للحاسوب.')
        self.token = token
        self.trust = str(ca_bundle) if ca_bundle else True

    def _post(self, path, **kwargs):
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.post(self.site + '/api/client/' + path,
                                  headers={'Authorization': 'Bearer ' + self.token},
                                  timeout=(5, 15), verify=self.trust, allow_redirects=False,
                                  stream=True, **kwargs) as response:
                    if response.status_code == 401:
                        raise ClientError('رفض الخادم الرمز. اطلب رمزًا جديدًا من المدير.')
                    if response.status_code in (413, 422):
                        raise ClientError('تحقق من النصوص وصيغة الصورة وحجمها ثم أعد الإرسال.')
                    if response.status_code not in (200, 201):
                        raise ClientError('رفض الخادم الطلب أو تعذّر الوصول إليه.')
                    data = bytearray()
                    for chunk in response.iter_content(chunk_size=8192):
                        data.extend(chunk)
                        if len(data) > 131072:
                            raise ClientError('تجاوز الرد الحجم المسموح.')
                    payload = json.loads(data.decode('utf-8'))
                    if not isinstance(payload, dict):
                        raise ClientError('رد غير صالح من الخادم.')
                    return payload
        except requests.exceptions.SSLError:
            raise ClientError('تعذّر توثيق الشهادة. راجع شهادة الجهة المصدرة مع المدير.') from None
        except (OSError, ValueError, requests.RequestException):
            raise ClientError('تعذّر الاتصال بالخادم. راجع العنوان والشبكة وشهادة الاتصال.') from None

    def heartbeat(self, sample):
        data = self._post('heartbeat', json=sample)
        rows = data.get('announcements')
        if not isinstance(rows, list):
            raise ClientError('تعذّر قراءة الإعلانات.')
        # Unknown keys are ignored. Announcements are only displayed as plain text.
        return [(a['title'][:120], a['message'][:1200]) for a in rows[:10]
                if isinstance(a, dict) and isinstance(a.get('title'), str) and isinstance(a.get('message'), str)]

    def ticket(self, subject, body, priority, image_path=None):
        if not 3 <= len(subject.strip()) <= 140 or not 5 <= len(body.strip()) <= 4000:
            raise ClientError('العنوان 3 إلى 140 محرفًا والوصف 5 إلى 4000 محرف.')
        files = None
        if image_path:
            image = Path(image_path)
            if image.suffix.lower() not in ('.png', '.jpeg', '.jpg') or image.stat().st_size > 4 * 1024 * 1024:
                raise ClientError('اختر صورة JPEG أو PNG حتى 4 ميبيبايت.')
            with image.open('rb') as handle:
                contents = handle.read(4 * 1024 * 1024 + 1)
            files = {'image': ('support-image' + image.suffix.lower(), contents, 'application/octet-stream')}
        result = self._post('tickets', data={'subject': subject, 'description': body, 'priority': priority}, files=files)
        if type(result.get('id')) is not int or result['id'] <= 0:
            raise ClientError('تعذّر تأكيد رقم التذكرة. تحقّق منها عبر المتصفح قبل تكرار الإرسال.')
        return result['id']
