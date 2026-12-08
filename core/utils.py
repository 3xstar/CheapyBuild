import re
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from django.db import transaction
from django.db.models import Avg, Min

from .models import AvitoListing, BuildItem, Component, RetailPrice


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


REQUIRED_PARTS = {
    'cpu': 'Процессор', 'motherboard': 'Материнская плата', 'ram': 'ОЗУ',
    'gpu': 'Видеокарта', 'ssd': 'Накопитель SSD', 'psu': 'Блок питания',
    'cooler': 'Кулер', 'case': 'Корпус',
}
CATEGORY_SLUGS = {name.casefold(): slug for slug, name in REQUIRED_PARTS.items()}
CASE_SIZES = {'atx': {'atx', 'matx', 'mini-itx'}, 'matx': {'matx', 'mini-itx'},
              'mini-itx': {'mini-itx'}, 'e-atx': {'e-atx', 'atx', 'matx', 'mini-itx'}}


def _memory_types(component):
    memory = component.memory_type.strip().casefold()
    return {f'ddr{version}' for version in re.findall(r'ddr\s*(\d+)', memory)} or ({memory} if memory else set())


def component_kind(component):
    category = component.category
    return CATEGORY_SLUGS.get(category.name.casefold(), category.slug)


def missing_build_parts(components):
    present = {component_kind(component) for component in components}
    return [name for slug, name in REQUIRED_PARTS.items() if slug not in present]


def check_build_compatibility(components):
    """Возвращает предупреждения, которые следуют из известных характеристик."""
    parts = {}
    known_tdp = []
    for component in components:
        kind = component_kind(component)
        parts.setdefault(kind, []).append(component)
        if kind != 'psu' and component.tdp_watts is not None:
            known_tdp.append(component.tdp_watts)

    warnings = []
    boards = parts.get('motherboard', [])
    if any(cpu.socket and board.socket and cpu.socket.casefold() != board.socket.casefold()
           for board in boards for cpu in parts.get('cpu', [])):
        warnings.append('Сокет процессора не совпадает с сокетом материнской платы.')
    if any(board.socket and cooler.socket and board.socket.casefold() != cooler.socket.casefold()
           for board in boards for cooler in parts.get('cooler', [])):
        warnings.append('Сокет кулера не совпадает с сокетом материнской платы.')
    if any(ram.memory_type and board.memory_type and not _memory_types(ram) & _memory_types(board)
           for board in boards for ram in parts.get('ram', [])):
        warnings.append('Тип памяти ОЗУ не совпадает с типом памяти материнской платы.')
    if any(cpu.memory_type and board.memory_type and not _memory_types(cpu) & _memory_types(board)
           for board in boards for cpu in parts.get('cpu', [])):
        warnings.append('Тип памяти процессора не совпадает с типом памяти материнской платы.')
    if any(cpu.memory_type and ram.memory_type and not _memory_types(cpu) & _memory_types(ram)
           for cpu in parts.get('cpu', []) for ram in parts.get('ram', [])):
        warnings.append('Тип памяти ОЗУ не совпадает с типом памяти процессора.')
    # Известное потребление — нижняя граница, даже если часть TDP не указана.
    required_watts = sum(known_tdp) + 150
    if known_tdp and any(
        psu.tdp_watts is not None and psu.tdp_watts < required_watts
        for psu in parts.get('psu', [])
    ):
        warnings.append('Мощность блока питания меньше суммарного потребления деталей с запасом 150 Вт.')
    for case in parts.get('case', []):
        if case.form_factor and any(
            board.form_factor and not _case_fits(case, board) for board in boards
        ):
            warnings.append('Форм-фактор материнской платы не подходит под корпус.')
            break
    return warnings


def _case_fits(case, board):
    size = case.form_factor.casefold()
    return board.form_factor.casefold() in CASE_SIZES.get(size, {size})


def round_price(price):
    return price.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if price is not None else None


def component_prices(component_ids=None):
    sources = (
        (BuildItem.Source.RETAIL, RetailPrice.objects.all(), Min('price')),
        (BuildItem.Source.AVITO, AvitoListing.objects.filter(is_suspicious=False), Avg('price')),
    )
    result = {}
    for source, offers, aggregate in sources:
        if component_ids is not None:
            offers = offers.filter(component_id__in=component_ids)
        rows = offers.order_by().values('component_id').annotate(value=aggregate)
        result[source] = {pk: round_price(price) for pk, price in rows.values_list('component_id', 'value')}
    return result


def _ram_capacity(component):
    name = component.name.casefold()
    kit = re.search(r'(\d+)\s*[xх×]\s*(\d+)\s*(?:gb|гб)', name)
    if kit:
        return int(kit[1]) * int(kit[2])
    capacity = re.search(r'(\d+)\s*(?:gb|гб)\b', name)
    return int(capacity[1]) if capacity else 0


def _performance(component, kind):
    name = component.name.casefold()
    if kind == 'gpu':
        model = re.search(r'\b(rtx|gtx|rx)\s*(\d{3,4})', name)
        if model:
            family, number = model.groups()
            if family == 'gtx' or len(number) == 3:
                return 1
            if family == 'rx':
                if number == '7900' and 'xtx' in name:
                    return 4
                tier = int(number[2:]) if number[0] == '9' else int(number[1]) * 10
                return 3 if tier >= 70 else 2
            tier = int(number[2:])
            return 4 if tier >= 80 and int(number[0]) >= 3 else 3 if tier >= 70 else 2
        if re.search(r'\barc\s+[ab][57]\d{2}', name):
            return 2
        return 0
    cpu = re.search(r'\b(?:ryzen\s+|core\s+(?:ultra\s+)?i?|i)([3579])\b', name)
    return {'3': 1, '5': 2, '7': 3, '9': 4}[cpu[1]] if cpu else 0


def classify_build(components, total):
    parts = {kind: [] for kind in REQUIRED_PARTS}
    for component in components:
        kind = component_kind(component)
        if kind in parts:
            parts[kind].append(component)
    if not all(parts.values()):
        return None

    gpu = max(_performance(part, 'gpu') for part in parts['gpu'])
    cpu = max(_performance(part, 'cpu') for part in parts['cpu'])
    ram = sum(_ram_capacity(part) for part in parts['ram'])
    tdp = sum(part.tdp_watts or 0 for part in components if component_kind(part) != 'psu')
    if gpu >= 4 and cpu >= 3 and ram >= 32 and tdp >= 300 and total >= 130000:
        label = 'Тяжёлый 3D-рендеринг, монтаж и работа с ИИ'
        reason = 'Видеокарта старшего класса и мощный процессор подходят для ресурсоёмких задач.'
    elif gpu >= 3 and cpu >= 2 and ram >= 16 and tdp >= 180:
        label = '2K / Ультра гейминг и стриминг'
        reason = 'Уровень видеокарты, процессора и объём памяти подходят для игр в 1440p и стриминга.'
    elif gpu >= 2 and cpu >= 1 and ram >= 8:
        label = 'Full HD гейминг'
        reason = 'Уровень видеокарты и процессора позволяет ориентироваться на игры в 1080p.'
    else:
        label = 'Офис и учёба'
        reason = 'По доступным характеристикам сборка ориентирована на повседневные задачи.'
    memory = f'{ram} ГБ ОЗУ' if ram else 'объём ОЗУ не указан'
    power = f'учтённый TDP {tdp} Вт' if tdp else 'TDP не указан'
    return label, f'{reason} {memory}, {power}.'


BUDGET_SOURCES = {
    BuildItem.Source.RETAIL: 'Магазины',
    BuildItem.Source.AVITO: 'Авито',
    'mixed': 'Смешанный',
}

RETAIL_PREFERRED_PARTS = ('psu', 'ssd', 'motherboard', 'gpu')
MAX_RETAIL_MARKUP = Decimal('1.45')


class BudgetCatalog:
    def __init__(self):
        self.parts = {kind: [] for kind in REQUIRED_PARTS}
        for part in Component.objects.select_related('category').order_by('pk'):
            kind = component_kind(part)
            if kind in self.parts:
                self.parts[kind].append(part)
        self.prices = component_prices()

    def select(self, priority, budget=None):
        """Ищет минимум цены или максимум оценки производительности в пределах бюджета."""
        sources = self.prices if priority == 'mixed' else (priority,)
        offers = {}
        for kind, parts in self.parts.items():
            offers[kind] = []
            for part in parts:
                prices = [(self.prices[source].get(part.pk), source) for source in sources]
                prices = [(price, source) for price, source in prices if price is not None and price > 0]
                if prices:
                    price, source = min(prices, key=lambda offer: offer[0])
                    offers[kind].append((part, source, price))
            offers[kind].sort(key=lambda offer: offer[2])

        best = None
        best_cost = None
        best_score = -1
        for board_offer in offers['motherboard']:
            board = board_offer[0]
            memory = _memory_types(board)
            if not (board.socket and memory and board.form_factor):
                continue
            groups = [
                [offer for offer in offers['cpu'] if offer[0].tdp_watts is not None
                 and offer[0].socket.casefold() == board.socket.casefold()
                 and (not offer[0].memory_type or _memory_types(offer[0]) & memory)],
                [offer for offer in offers['ram']
                 if _memory_types(offer[0]) & memory],
                [offer for offer in offers['gpu'] if offer[0].tdp_watts is not None],
                offers['ssd'],
                [offer for offer in offers['cooler'] if not offer[0].socket
                 or offer[0].socket.casefold() == board.socket.casefold()],
                [offer for offer in offers['case'] if offer[0].form_factor and _case_fits(offer[0], board)],
            ]
            power_supplies = [offer for offer in offers['psu'] if offer[0].tdp_watts]
            if not all(groups) or not power_supplies:
                continue
            max_power = max(offer[0].tdp_watts for offer in power_supplies)
            scores = [
                [3 * _performance(part, 'cpu') for part, _, _ in groups[0]],
                [min(_ram_capacity(part), 64) // 8 for part, _, _ in groups[1]],
                [6 * _performance(part, 'gpu') for part, _, _ in groups[2]],
                *([0] * len(group) for group in groups[3:]),
            ]
            min_remaining = [power_supplies[0][2]]
            max_remaining = [0]
            for group, group_scores in reversed(list(zip(groups, scores))):
                min_remaining.insert(0, min_remaining[0] + group[0][2])
                max_remaining.insert(0, max_remaining[0] + max(group_scores))
            seen = [{} for _ in min_remaining]

            def search(index, selected, cost, watts, score):
                nonlocal best, best_cost, best_score
                lower_cost = cost + min_remaining[index]
                upper_score = score + max_remaining[index] if budget is not None else 0
                if watts > max_power or (budget is not None and lower_cost > budget):
                    return
                if best is not None and (upper_score, -lower_cost) <= (best_score, -best_cost):
                    return
                cpu_memory = frozenset(_memory_types(selected[1][0])) if index == 1 else frozenset()
                state = (watts, score, cpu_memory)
                previous = seen[index].get(state)
                if previous is not None and previous <= cost:
                    return
                seen[index][state] = cost
                if index == len(groups):
                    psu = next(offer for offer in power_supplies if offer[0].tdp_watts >= watts)
                    total = cost + psu[2]
                    if budget is not None and total > budget:
                        return
                    if best is None or (score, -total) > (best_score, -best_cost):
                        best, best_cost, best_score = (*selected, psu), total, score
                    return
                for offer, quality in zip(groups[index], scores[index]):
                    if cpu_memory and not memory & cpu_memory & _memory_types(offer[0]):
                        continue
                    search(index + 1, (*selected, offer), cost + offer[2],
                           watts + (offer[0].tdp_watts or 0),
                           score + quality if budget is not None else 0)

            search(0, (board_offer,), board_offer[2], 150 + (board.tdp_watts or 0), 0)
        if best is not None and priority == 'mixed' and budget is not None:
            best = list(best)
            positions = {component_kind(part): index for index, (part, _, _) in enumerate(best)}
            for kind in RETAIL_PREFERRED_PARTS:
                index = positions[kind]
                part, source, price = best[index]
                if source != BuildItem.Source.AVITO:
                    continue
                retail = self.prices[BuildItem.Source.RETAIL].get(part.pk)
                if retail and price < retail <= price * MAX_RETAIL_MARKUP:
                    total = best_cost + retail - price
                    if total <= budget:
                        best[index] = (part, BuildItem.Source.RETAIL, retail)
                        best_cost = total
        return best, best_cost
