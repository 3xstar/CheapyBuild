from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import AvitoListing, BuildItem, Category, Component, PCBuild, RetailPrice
from .utils import calculate_suspicion, check_build_compatibility


class PCForgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cpu = Category.objects.create(name='Процессор', slug='cpu')
        cls.processor = Component.objects.create(category=cpu, name='Ryzen 5', brand='AMD')

    def create_listing(self, price, score=0):
        return AvitoListing.objects.create(
            component=self.processor, title=f'Ryzen 5 за {price} ₽',
            price=Decimal(price), city='Москва', seller_reviews=5,
            url=f'https://avito.example/ryzen-{price}',
            suspicion_score=score, is_suspicious=score >= 60,
        )

    def test_suspicion_reasons_and_boundaries(self):
        low_price = 'Цена ниже рынка более чем на 35%'
        stop_words = 'Подозрительные слова в описании'
        no_reviews = 'Новый продавец без отзывов'
        cases = [
            ('65.00', '', '', 5, '100.00', 0, []),
            ('64.99', '', '', 5, '100.00', 40, [low_price]),
            ('65.00', '', 'НЕ ВКЛЮЧАЕТСЯ', 0, '100.00', 60, [stop_words, no_reviews]),
            ('64.99', '', '', 0, '100.00', 60, [low_price, no_reviews]),
            ('10.00', 'РЕМОНТ', 'Артефакты, на запчасти', 0, '100.00', 100,
             [low_price, stop_words, no_reviews]),
            ('10.00', 'МАЙНИНГ', '', None, None, 40, [stop_words]),
            ('10.00', '', 'БЕЗ ПРОВЕРОК', 5, '100.00', 80, [low_price, stop_words]),
            ('10.00', '', '', None, None, 0, []),
        ]
        for price, title, description, reviews, market, score, reasons in cases:
            with self.subTest(price=price, title=title, description=description, reviews=reviews):
                listing = AvitoListing(
                    price=Decimal(price), title=title, description=description, seller_reviews=reviews,
                )
                calculate_suspicion(listing, Decimal(market) if market is not None else None)
                self.assertEqual(listing.suspicion_score, score)
                self.assertEqual(listing.suspicion_reason, '; '.join(reasons))
                self.assertIs(listing.is_suspicious, score >= 60)

    def test_component_detail_excludes_suspicious_prices_from_average(self):
        first = self.create_listing('8000.00', score=0)
        second = self.create_listing('9000.00', score=59)
        suspicious = self.create_listing('1000.00', score=60)
        url = reverse('component_detail', args=[self.processor.pk])

        with patch('core.utils.requests.get', side_effect=AssertionError('Внешний запрос недопустим')) as get:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['avg_avito_price'], Decimal('8500.00'))
            self.assertCountEqual(response.context['avito_listings'], [first, second, suspicious])

            AvitoListing.objects.filter(pk__in=[first.pk, second.pk]).delete()
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.context['avg_avito_price'])
            self.assertQuerySetEqual(response.context['avito_listings'], [suspicious])
            get.assert_not_called()

    def test_build_compatibility_rules_and_exact_power_limit(self):
        cpu = Component(category=self.processor.category, socket='AM4', tdp_watts=65)
        board = Component(category=Category(slug='motherboard'), socket='AM4',
                          memory_type='DDR4', form_factor='ATX', tdp_watts=25)
        ram = Component(category=Category(slug='ram'), memory_type='DDR4', tdp_watts=10)
        gpu = Component(category=Category(slug='gpu'), tdp_watts=150)
        psu = Component(category=Category(slug='psu'), tdp_watts=400)
        case = Component(category=Category(slug='case'), form_factor='ATX')
        components = [cpu, board, ram, gpu, psu, case]
        # 250 Вт потребления + 150 Вт запаса; мощность самого БП не суммируется.
        self.assertEqual(check_build_compatibility(components), [])
        mismatches = [
            (cpu, 'socket', 'LGA1700', 'Сокет процессора не совпадает с сокетом материнской платы.'),
            (ram, 'memory_type', 'DDR5', 'Тип памяти ОЗУ не совпадает с типом памяти материнской платы.'),
            (psu, 'tdp_watts', 399, 'Мощность блока питания меньше суммарного потребления деталей с запасом 150 Вт.'),
            (case, 'form_factor', 'mATX', 'Форм-фактор материнской платы не подходит под корпус.'),
        ]
        for component, field, incompatible, warning in mismatches:
            with self.subTest(field=field):
                original = getattr(component, field)
                setattr(component, field, incompatible)
                self.assertEqual(check_build_compatibility(components), [warning])
                setattr(component, field, original)

        board.form_factor = 'mATX'
        self.assertEqual(check_build_compatibility(components), [])

    def test_editing_another_users_build_is_forbidden(self):
        users = get_user_model().objects
        owner = users.create_user(username='owner')
        visitor = users.create_user(username='visitor')
        build = PCBuild.objects.create(owner=owner, title='Сборка владельца')
        item = BuildItem.objects.create(
            build=build, component=self.processor, source=BuildItem.Source.RETAIL, price=Decimal('9500.00'),
        )
        self.client.force_login(visitor)
        url = reverse('build_edit', args=[build.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.post(url, {
            'title': 'Чужое изменение',
            'items-TOTAL_FORMS': '1', 'items-INITIAL_FORMS': '1',
            'items-0-id': item.pk, 'items-0-component': self.processor.pk,
            'items-0-source': BuildItem.Source.RETAIL, 'items-0-DELETE': 'on',
        })
        self.assertEqual(response.status_code, 403)
        build.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual((build.owner_id, build.title), (owner.pk, 'Сборка владельца'))
        self.assertEqual(list(build.items.values_list('pk', 'component_id', 'source', 'price')), [
            (item.pk, self.processor.pk, BuildItem.Source.RETAIL, Decimal('9500.00')),
        ])

    def test_creating_build_saves_owner_items_and_server_prices(self):
        users = get_user_model().objects
        buyer = users.create_user(username='buyer')
        other = users.create_user(username='other')
        for store, price, slug in [('DNS', '9900.00', 'dns'), ('Ситилинк', '9500.00', 'citilink')]:
            RetailPrice.objects.create(
                component=self.processor, store_name=store, price=Decimal(price),
                url=f'https://{slug}.example/ryzen',
            )
        self.create_listing('8000.00')
        self.create_listing('8500.01')
        self.create_listing('1000.00', score=60)
        self.client.force_login(buyer)
        response = self.client.post(reverse('build_create'), {
            'title': 'Сравнение источников', 'description': 'Две позиции', 'owner': other.pk,
            'items-TOTAL_FORMS': '2', 'items-INITIAL_FORMS': '0',
            'items-0-component': self.processor.pk, 'items-0-source': BuildItem.Source.RETAIL,
            'items-0-price': '1.00',
            'items-1-component': self.processor.pk, 'items-1-source': BuildItem.Source.AVITO,
            'items-1-price': '1.00',
        })
        self.assertEqual(response.status_code, 302)
        build = PCBuild.objects.get()
        self.assertRedirects(response, reverse('build_detail', args=[build.pk]))
        self.assertEqual(build.owner_id, buyer.pk)
        self.assertEqual(build.title, 'Сравнение источников')
        self.assertCountEqual(build.items.values_list('component_id', 'source', 'price'), [
            (self.processor.pk, BuildItem.Source.RETAIL, Decimal('9500.00')),
            (self.processor.pk, BuildItem.Source.AVITO, Decimal('8250.01')),
        ])
