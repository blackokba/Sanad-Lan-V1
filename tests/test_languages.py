def test_languages(site):
    site.login()
    for lang, word in (('fr', 'Tableau de bord'), ('en', 'Dashboard'), ('ar', 'لوحة التحكم')):
        site.get(f'/lang/{lang}')
        page = site.get('/')
        direction = 'rtl' if lang == 'ar' else 'ltr'
        assert word in page.text and f'<html lang="{lang}" dir="{direction}"' in page.text
        assert site.get('/tickets').status_code == 200
