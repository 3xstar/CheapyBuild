from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from core.models import AvitoListing, Category, Component, RetailPrice
from core.utils import calculate_suspicion


CATEGORIES = {
    'cpu': 'Процессор',
    'gpu': 'Видеокарта',
    'motherboard': 'Материнская плата',
    'ram': 'ОЗУ',
    'psu': 'Блок питания',
    'ssd': 'SSD',
    'case': 'Корпус',
    'cooler': 'Кулер',
}

# Категория, название, бренд, сокет, память, мощность, форм-фактор, цена DNS.
COMPONENTS = (
    ('cpu', 'Ryzen 5 5600', 'AMD', 'AM4', '', 65, '', 10990),
    ('cpu', 'Ryzen 5 7600', 'AMD', 'AM5', '', 65, '', 19990),
    ('cpu', 'Core i5-13600KF', 'Intel', 'LGA1700', '', 181, '', 23990),
    ('gpu', 'GeForce RTX 4060', 'NVIDIA', '', '', 115, '', 32990),
    ('gpu', 'GeForce RTX 4070 SUPER', 'NVIDIA', '', '', 220, '', 65990),
    ('gpu', 'Radeon RX 7800 XT', 'AMD', '', '', 263, '', 59990),
    ('motherboard', 'B550 AORUS Elite V2', 'Gigabyte', 'AM4', 'DDR4', 35, 'ATX', 12990),
    ('motherboard', 'PRO B650M-A WIFI', 'MSI', 'AM5', 'DDR5', 35, 'mATX', 16990),
    ('motherboard', 'TUF Gaming B760-Plus WIFI', 'ASUS', 'LGA1700', 'DDR5', 40, 'ATX', 17990),
    ('ram', 'Fury Beast DDR4 16 GB', 'Kingston', '', 'DDR4', 6, '', 4490),
    ('ram', 'Fury Beast DDR5 32 GB', 'Kingston', '', 'DDR5', 8, '', 9990),
    ('ram', 'Vengeance DDR5 32 GB', 'Corsair', '', 'DDR5', 8, '', 10990),
    ('psu', 'System Power 10 450W', 'be quiet!', '', '', 450, '', 4890),
    ('psu', 'RM750e 750W', 'Corsair', '', '', 750, '', 11990),
    ('ssd', 'SN770 1 TB', 'Western Digital', '', '', 5, '', 6990),
    ('ssd', '990 PRO 2 TB', 'Samsung', '', '', 8, '', 14990),
    ('case', 'Pop Air', 'Fractal Design', '', '', 6, 'ATX', 8990),
    ('case', 'MasterBox Q300L', 'Cooler Master', '', '', 3, 'mATX', 4990),
    ('cooler', 'AK400', 'DeepCool', '', '', 3, '', 2990),
    ('cooler', 'Hyper 212 Halo', 'Cooler Master', '', '', 3, '', 4290),
)

# Совместимы: Ryzen 5 7600, PRO B650M-A WIFI, Fury Beast DDR5, RTX 4060,
# RM750e и Q300L. Четыре предупреждения: i5-13600KF, B550 AORUS Elite V2,
# Fury Beast DDR5, RTX 4070 SUPER, System Power 10 450W и Q300L.

STORES = (('DNS', 'dns', 100), ('Ситилинк', 'citilink', 106))

# Процент рыночной цены, отзывы, город, описание. Скоринг: 0, 20, 40, 60, 100.
LISTING_SCENARIOS = (
    (88, 34, 'Москва', 'Полный комплект. Можно проверить при встрече.'),
    (79, 0, 'Казань', 'В хорошем состоянии. Проверка при встрече.'),
    (60, 18, 'Екатеринбург', 'Работает. Продаю после обновления ПК.'),
    (76, 0, 'Санкт-Петербург', 'Продажа без проверок.'),
    (49, 0, 'Новосибирск', 'Нужен ремонт, продаю на запчасти.'),
)


class Command(BaseCommand):
    help = 'Добавляет недостающие демонстрационные комплектующие, цены и объявления.'

    @transaction.atomic
    def handle(self, *args, **options):
        categories = Category.objects.in_bulk(CATEGORIES, field_name='slug')
        new_categories = Category.objects.bulk_create([
            Category(slug=slug, name=name)
            for slug, name in CATEGORIES.items() if slug not in categories
        ])
        categories.update((category.slug, category) for category in new_categories)

        components = {}
        for component in Component.objects.filter(
            category_id__in=[category.pk for category in categories.values()],
            name__in=[row[1] for row in COMPONENTS],
        ).order_by('pk'):
            components.setdefault((component.category_id, component.name), component)

        new_components = Component.objects.bulk_create([
            Component(category=categories[slug], name=name, brand=brand, socket=socket,
                      memory_type=memory, tdp_watts=watts, form_factor=factor)
            for slug, name, brand, socket, memory, watts, factor, _ in COMPONENTS
            if (categories[slug].pk, name) not in components
        ])
        components.update(((part.category_id, part.name), part) for part in new_components)

        offers = []
        listings = []
        for slug, name, *_, base_price in COMPONENTS:
            component = components[categories[slug].pk, name]
            demo_path = f'{slug}/{slugify(name)}'
            store_prices = []
            for store_name, domain, percent in STORES:
                price = Decimal(base_price) * percent / 100
                store_prices.append(price)
                offers.append(RetailPrice(
                    component=component, store_name=store_name, price=price,
                    url=f'https://{domain}.cheapybuild.example/{demo_path}',
                ))

            market_price = sum(store_prices) / len(store_prices)
            for number, (percent, reviews, city, description) in enumerate(LISTING_SCENARIOS, 1):
                listing = AvitoListing(
                    component=component, title=name, description=description,
                    price=(market_price * percent / 100).quantize(Decimal('0.01')),
                    city=city, seller_reviews=reviews,
                    url=f'https://avito.cheapybuild.example/{demo_path}/{number}',
                )
                calculate_suspicion(listing, market_price)
                listings.append(listing)

        added_offers = self.add_missing_prices(RetailPrice, offers)
        added_listings = self.add_missing_prices(AvitoListing, listings)
        self.stdout.write(self.style.SUCCESS(
            f'Добавлено: категории — {len(new_categories)}, комплектующие — {len(new_components)}, '
            f'цены магазинов — {added_offers}, объявления — {added_listings}.\n'
            f'Демонабор: категории — {len(CATEGORIES)}, комплектующие — {len(COMPONENTS)}, '
            f'цены магазинов — {len(offers)}, объявления — {len(listings)}.'
        ))

    def add_missing_prices(self, model, rows):
        # Earlier seed runs used a different domain for the same demo records.
        legacy_urls = {
            row.url.replace('.cheapybuild.example/', '.pcforge.example/', 1): row.url
            for row in rows
        }
        existing_urls = model.objects.filter(
            component_id__in={row.component_id for row in rows},
            url__in=[*legacy_urls, *legacy_urls.values()],
        ).values_list('component_id', 'url')
        existing = {
            (component_id, legacy_urls.get(url, url))
            for component_id, url in existing_urls
        }
        missing = [row for row in rows if (row.component_id, row.url) not in existing]
        model.objects.bulk_create(missing)
        return len(missing)
