"""Arabic interface strings; the keys are stable storage codes."""
ROLES = {'admin': 'مدير', 'technician': 'فني', 'employee': 'موظف'}
KINDS = {
    'computer': 'حاسوب', 'printer': 'طابعة', 'scanner': 'ماسح ضوئي', 'display': 'شاشة',
    'ups': 'مزود طاقة UPS', 'network': 'جهاز شبكة', 'camera': 'كاميرا', 'accessory': 'ملحق',
}
ASSET_ICONS = {
    'computer': 'laptop', 'printer': 'printer', 'scanner': 'scan-line', 'display': 'monitor',
    'ups': 'battery-charging', 'network': 'network', 'camera': 'cctv', 'accessory': 'cable',
}
ASSET_STATES = {'active': 'قيد الاستخدام', 'stored': 'في المخزن', 'repair': 'قيد الصيانة', 'retired': 'خارج الخدمة'}
PRIORITIES = {'low': 'منخفضة', 'normal': 'عادية', 'high': 'مرتفعة', 'urgent': 'عاجلة'}
TICKET_STATES = {'new': 'جديدة', 'in_progress': 'قيد التنفيذ', 'resolved': 'محلولة'}
STOCK_KINDS = {'toner': 'حبر طابعة', 'part': 'قطعة غيار'}
PRINTER_STATES = {
    'pending': 'لم تُقرأ بعد', 'online': 'متصلة', 'offline': 'لا استجابة',
    'no_secret': 'إعداد القراءة ناقص', 'error': 'تعذّرت القراءة',
}
REMOTE_STATES = {
    'pending': 'بانتظار الموافقة', 'approved': 'موافقة صالحة', 'denied': 'مرفوض',
    'cancelled': 'ملغى', 'expired': 'انتهت المهلة', 'launched': 'أُحيل إلى RustDesk', 'closed': 'وُثّقت النتيجة',
}
AUDIT_ACTIONS = {
    'admin.initialized': 'إنشاء أول مدير', 'demo.initialized': 'تهيئة بيانات التدريب',
    'database.restored': 'تأمين القاعدة بعد الاستعادة', 'page.viewed': 'عرض سجل محمي',
    'login.success': 'تسجيل الدخول', 'login.failed': 'دخول غير ناجح', 'logout': 'تسجيل الخروج',
    'request.rejected': 'طلب مرفوض', 'user.created': 'إنشاء مستخدم', 'user.enable': 'تمكين الحساب',
    'user.disable': 'تعطيل الحساب', 'user.password_changed': 'تغيير كلمة المرور',
    'user.password_reset': 'إعادة تعيين كلمة المرور', 'user.grant_remote': 'منح تفويض الدعم',
    'user.revoke_remote': 'سحب تفويض الدعم', 'announcement.created': 'نشر إعلان',
    'announcement.ended': 'إنهاء إعلان', 'backup.requested': 'طلب نسخة احتياطية',
    'backup.completed': 'اكتمال النسخ الاحتياطي', 'backup.failed': 'فشل النسخ الاحتياطي',
    'asset.created': 'تسجيل أصل', 'asset.updated': 'تعديل أصل', 'ticket.created': 'فتح تذكرة',
    'ticket.commented': 'إضافة تعليق', 'ticket.updated': 'تحديث تذكرة', 'ticket.image': 'إرفاق صورة',
    'client.first_contact': 'أول اتصال للعميل', 'client.paired': 'إصدار رمز ربط',
    'client.revoked': 'إبطال رمز ربط', 'printer.configured': 'إعداد رصد الطابعة',
    'printer.removed': 'إيقاف رصد الطابعة', 'printer.read': 'طلب قراءة طابعة',
    'report.exported': 'تصدير تقرير', 'stock.created': 'إنشاء صنف', 'stock.moved': 'حركة مخزون',
    'maintenance.scheduled': 'حجز موعد صيانة', 'maintenance.completed': 'إتمام الصيانة',
    'remote.configured': 'ربط معرّف الدعم', 'remote.removed': 'إزالة معرّف الدعم',
    'remote.requested': 'طلب موافقة الموظف', 'remote.approved': 'موافقة الموظف',
    'remote.denied': 'رفض الموظف', 'remote.cancelled': 'إلغاء طلب أو إذن',
    'remote.launched': 'تسليم رابط RustDesk', 'remote.closed': 'توثيق نتيجة الإحالة',
    'remote.expired': 'انتهاء مهلة الإذن', 'remote.rejected': 'رفض طلب دعم غير صالح',
    'remote.viewed': 'عرض تذكرة تتضمن إذن دعم',
}
