import json
import os
import subprocess
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

container = json.loads(subprocess.check_output(['docker', 'inspect', 'pcforge-utils-check']))[0]
for setting in container['Config']['Env']:
    key, _, value = setting.partition('=')
    if key in {'POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD'}:
        os.environ[key] = value
os.environ.update(POSTGRES_HOST='127.0.0.1', POSTGRES_PORT=container['NetworkSettings']['Ports']['5432/tcp'][0]['HostPort'], SECRET_KEY='local-utility-check', DJANGO_SETTINGS_MODULE='config.settings')

import django
django.setup()
import requests
from django.core.management import call_command
from django.db import connection, transaction
from core.models import AvitoListing, Category, Component
from core.utils import STOP_PHRASES, calculate_suspicion, check_build_compatibility, parse_avito_prices


connection.creation.create_test_db(verbosity=0)
try:
    call_command('makemigrations', check=True, dry_run=True, verbosity=0)
except BaseException:
    connection.creation.destroy_test_db(verbosity=0)
    raise

def score(price='65', text='', reviews=1, market=D(100)):
    entry = SimpleNamespace(price=D(price), title=text, description='', seller_reviews=reviews)
    calculate_suspicion(entry, market)
    return entry.suspicion_score, entry.is_suspicious, entry.suspicion_reason


assert score(reviews=0)[:2] == (20, False)
assert score(price='64.99', reviews=0)[:2] == (60, True)
assert score(price='1', market=None, reviews=None) == (0, False, '')
for phrase in STOP_PHRASES:
    assert score(text=phrase.upper())[:2] == (40, False)
assert score('10', 'МАЙНИНГ, РЕМОНТ', 0) == (100, True, 'Цена ниже рынка более чем на 35%; Подозрительные слова в описании; Новый продавец без отзывов')


def part(slug, **fields):
    return Component(category=Category(name=slug, slug=slug), **fields)


cpu = part('cpu', socket='AM4', tdp_watts=65)
board = part('motherboard', socket='am4', memory_type='DDR4', form_factor='mATX')
ram = part('ram', memory_type='ddr4')
psu = part('psu', tdp_watts=215)
case = part('case', form_factor='ATX')
parts = [cpu, board, ram, psu, case]
assert check_build_compatibility(iter(parts)) == []
case.form_factor = 'mATX'
assert check_build_compatibility(parts) == []
board.socket, board.memory_type, board.form_factor, psu.tdp_watts = 'AM5', 'DDR5', 'ATX', 214
assert len(check_build_compatibility(parts)) == 4
assert check_build_compatibility([part('cpu'), part('motherboard'), psu, case]) == []
assert 160000 <= connection.pg_version < 170000, connection.pg_version


def card(path, price, reviews='', title='Деталь'):
    return f'''<div data-marker="item"><a data-marker="item-title" href="{path}">{title}</a>
    <span data-marker="item-price">{price}</span><span data-marker="item-address">Москва</span>
    <span data-marker="seller-reviews">{reviews}</span></div>'''


def response(html='', status=200):
    result = requests.Response()
    result.status_code = status
    result._content = ('<meta charset="utf-8">' + html).encode()
    return result


with transaction.atomic():
    cat = Category.objects.create(name='Проверка', slug=uuid4().hex)
    c = Component.objects.create(category=cat, name='Ryzen & test', brand='AMD')
    prices = c.retail_prices
    for value in (8000, 12000):
        prices.create(store_name=str(value), price=value, url='https://shop.example/1')
    c.avito_listings.create(title='Кэш', price=20000, city='Москва', url='https://www.avito.ru/cached')
    html = (card('/a?track=1', '1 000,50 ₽', '0 отзывов', 'Майнинг') + card('/b', '6 500 руб.')
            + card('https://outside.example/1', '1 ₽', '0') + card('/bad', '0 ₽'))
    with patch('core.utils.requests.get', return_value=response(html)) as get:
        assert parse_avito_prices(c)
        get.assert_called_once_with('https://www.avito.ru/rossiya', params={'q': c.name}, timeout=5)
    a = c.avito_listings.get(url='https://www.avito.ru/a')
    b = c.avito_listings.get(url='https://www.avito.ru/b')
    assert (a.price, a.suspicion_score, a.is_suspicious) == (D('1000.50'), 100, True)
    assert (b.price, b.suspicion_score, b.seller_reviews) == (D('6500'), 0, None)
    assert c.avito_listings.count() == 3
    prices.all().delete()
    with patch('core.utils.requests.get', return_value=response(card('/b?q=2', '8 612,50 ₽') + card('/c', '8 000 ₽', '0'))):
        assert parse_avito_prices(c)
    b.refresh_from_db()
    assert (b.price, b.suspicion_score) == (D('8612.50'), 0)
    assert c.avito_listings.get(url='https://www.avito.ru/c').suspicion_score == 60

    def snapshot():
        return list(c.avito_listings.order_by('pk').values())

    before = snapshot()
    for reply in (response(html, 403), response('<form action="/captcha"></form>' + html), response('<p>unexpected</p>'), response(card('/bad', '-5'))):
        with patch('core.utils.requests.get', return_value=reply):
            assert not parse_avito_prices(c)
        assert snapshot() == before
    with patch('core.utils.requests.get', side_effect=requests.Timeout):
        assert not parse_avito_prices(c)
    assert snapshot() == before
    bulk_create = AvitoListing.objects.bulk_create

    def fail_after_write(*args, **kwargs):
        bulk_create(*args, **kwargs)
        assert c.avito_listings.filter(url='https://www.avito.ru/new').exists()
        raise RuntimeError('Simulated failure after INSERT/UPDATE')

    with patch('core.utils.requests.get', return_value=response(card('/new', '8 000') + card('/b', '3 000'))), patch.object(AvitoListing.objects, 'bulk_create', side_effect=fail_after_write) as write:
        assert not parse_avito_prices(c)
        write.assert_called_once()
    assert snapshot() == before
    transaction.set_rollback(True)
print(f'Passed: thresholds, compatibility, import upsert, fallback mean, cache and rollback; PostgreSQL {connection.pg_version}')
