import re
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from django.db import transaction
from django.db.models import Avg

from .models import AvitoListing


STOP_PHRASES = (
    'майнинг', 'артефакты', 'не включается', 'на запчасти', 'без проверок', 'ремонт',
)
AVITO_URL = 'https://www.avito.ru'
GROUPED_NUMBER = r'([0-9]+|[0-9]{1,3}(?:\s[0-9]{3})+)'


def calculate_suspicion(listing, avg_market_price):
    """Заполняет поля скоринга объявления, не сохраняя его в БД."""
    score = 0
    reasons = []
    if avg_market_price is not None and Decimal(str(listing.price)) < (
        Decimal(str(avg_market_price)) * Decimal('0.65')
    ):
        score += 40
        reasons.append('Цена ниже рынка более чем на 35%')
    title = ' '.join(listing.title.casefold().split())
    description = ' '.join(listing.description.casefold().split())
    if any(phrase in title or phrase in description for phrase in STOP_PHRASES):
        score += 40
        reasons.append('Подозрительные слова в описании')
    if listing.seller_reviews == 0:
        score += 20
        reasons.append('Новый продавец без отзывов')
    listing.suspicion_score = score
    listing.suspicion_reason = '; '.join(reasons)
    listing.is_suspicious = score >= 60


def _parse_avito_card(card, component):
    link = card.select_one('a[data-marker="item-title"][href]')
    price_tag = (
        card.select_one('[itemprop="price"][content]')
        or card.select_one('[data-marker="item-price"]')
    )
    city_tag = card.select_one('[data-marker="item-address"], [data-marker="geo/item-address"]')
    if not (link and price_tag and city_tag):
        return None

    title = link.get_text(' ', strip=True)
    city = city_tag.get_text(' ', strip=True)
    try:
        url_parts = urlsplit(urljoin(AVITO_URL, link['href']))
    except ValueError:
        return None
    if (
        url_parts.scheme != 'https'
        or url_parts.netloc not in {'avito.ru', 'www.avito.ru'}
        or url_parts.path in {'', '/'}
        or any(char.isspace() or ord(char) < 32 or char == '\\' for char in url_parts.path)
    ):
        return None
    url = AVITO_URL + url_parts.path  # Без трекинга и фрагментов.
    if not (0 < len(title) <= 255 and 0 < len(city) <= 100 and len(url) <= 500):
        return None

    raw_price = price_tag.get('content', price_tag.get_text(' ', strip=True)).strip()
    match = re.fullmatch(rf'{GROUPED_NUMBER}(?:[,.]([0-9]{{1,2}}))?\s*(?:₽|руб\.?)?', raw_price)
    if not match:
        return None
    rubles = ''.join(match[1].split()).lstrip('0') or '0'
    if len(rubles) > 10:
        return None
    price = Decimal(f'{rubles}.{match[2] or "0"}')
    if price <= 0:
        return None

    description_tag = card.select_one('[data-marker="item-description"], [itemprop="description"]')
    description = ''
    if description_tag:
        description = description_tag.get('content', description_tag.get_text(' ', strip=True))
    if any('\x00' in value for value in (title, city, description, url)):
        return None

    reviews_tag = card.select_one(
        '[data-marker="seller-reviews"], [data-marker="item-seller-reviews"], [itemprop="reviewCount"]'
    )
    reviews = None
    if reviews_tag:
        raw_reviews = reviews_tag.get('content', reviews_tag.get_text(' ', strip=True))
        match = re.fullmatch(
            rf'{GROUPED_NUMBER}(?:\s+отзыв(?:а|ов)?)?', raw_reviews.strip().casefold()
        )
        if match:
            count = ''.join(match[1].split()).lstrip('0') or '0'
            if len(count) <= 10 and int(count) <= 2_147_483_647:
                reviews = int(count)

    return AvitoListing(
        component=component, title=title,
        description=description,
        price=price, city=city, seller_reviews=reviews, url=url,
    )


def parse_avito_prices(component):
    """Обновляет пригодные объявления; при сбое оставляет кэш нетронутым."""
    try:
        response = requests.get(f'{AVITO_URL}/rossiya', params={'q': component.name}, timeout=5)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, 'html.parser')
        if soup.select_one('#captcha, [data-marker="captcha"], form[action*="captcha"]'):
            return False

        listings = {}
        for card in soup.select('[data-marker="item"]'):
            listing = _parse_avito_card(card, component)
            if listing is not None:
                listings[listing.url] = listing
        if not listings:
            return False

        with transaction.atomic():
            market_price = component.retail_prices.aggregate(avg=Avg('price'))['avg']
            if market_price is None:
                market_price = component.avito_listings.filter(is_suspicious=False).aggregate(avg=Avg('price'))['avg']
            for listing in listings.values():
                calculate_suspicion(listing, market_price)
            AvitoListing.objects.bulk_create(
                listings.values(), update_conflicts=True, unique_fields=['component', 'url'],
                update_fields=['title', 'description', 'price', 'city', 'seller_reviews',
                               'suspicion_score', 'suspicion_reason', 'is_suspicious'],
            )
        return True
    except Exception:
        return False


def check_build_compatibility(components):
    """Возвращает предупреждения, которые следуют из известных характеристик."""
    categories = {
        'процессор': 'cpu', 'материнская плата': 'motherboard', 'озу': 'ram',
        'блок питания': 'psu', 'корпус': 'case',
    }
    parts = {}
    known_tdp = []
    for component in components:
        category = component.category
        kind = categories.get(category.name.casefold(), category.slug)
        parts.setdefault(kind, []).append(component)
        if kind != 'psu' and component.tdp_watts is not None:
            known_tdp.append(component.tdp_watts)

    warnings = []
    boards = parts.get('motherboard', [])
    if any(cpu.socket and board.socket and cpu.socket.casefold() != board.socket.casefold()
           for board in boards for cpu in parts.get('cpu', [])):
        warnings.append('Сокет процессора не совпадает с сокетом материнской платы.')
    if any(ram.memory_type and board.memory_type and ram.memory_type.casefold() != board.memory_type.casefold()
           for board in boards for ram in parts.get('ram', [])):
        warnings.append('Тип памяти ОЗУ не совпадает с типом памяти материнской платы.')
    # Известное потребление — нижняя граница, даже если часть TDP не указана.
    required_watts = sum(known_tdp) + 150
    if known_tdp and any(
        psu.tdp_watts is not None and psu.tdp_watts < required_watts
        for psu in parts.get('psu', [])
    ):
        warnings.append('Мощность блока питания меньше суммарного потребления деталей с запасом 150 Вт.')
    supported = {'atx': {'atx', 'matx'}, 'matx': {'matx'}}
    for case in parts.get('case', []):
        allowed = supported.get((case.form_factor or '').casefold())
        if allowed and any(board.form_factor and board.form_factor.casefold() not in allowed for board in boards):
            warnings.append('Форм-фактор материнской платы не подходит под корпус.')
            break
    return warnings
