from decimal import Decimal, ROUND_HALF_UP

from django import template
from django.db.models import Avg, Min, Prefetch

from core.models import AvitoListing, Component, RetailPrice
from core.utils import component_kind

register = template.Library()


@register.filter
def split_reasons(value):
    return [reason for item in (value or '').split(';') if (reason := item.strip())]


@register.simple_tag
def catalog_rows(components):
    components = list(components)
    averages = (
        AvitoListing.objects.filter(
            component_id__in=[component.pk for component in components], is_suspicious=False,
        )
        .order_by()
        .values_list('component_id')
        .annotate(average=Avg('price'))
    )
    avito_prices = {
        pk: price.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) for pk, price in averages
    }
    return [(component, avito_prices.get(component.pk)) for component in components]


@register.simple_tag
def live_catalog_rows(components, q, category):
    if not (q or category):
        rows = catalog_rows(components)
        return {'rows': [(part, price, True) for part, price in rows], 'has_matches': bool(rows)}
    visible = set(components.values_list('pk', flat=True))
    all_parts = Component.objects.select_related('category').prefetch_related(
        Prefetch('retail_prices', queryset=RetailPrice.objects.order_by('price', 'pk'),
                 to_attr='retail_offers'),
    ).order_by('name', 'pk')
    return {
        'rows': [(part, price, part.pk in visible) for part, price in catalog_rows(all_parts)],
        'has_matches': bool(visible),
    }


@register.simple_tag
def configurator_parts():
    parts = Component.objects.select_related('category').annotate(
        retail_minimum=Min('retail_prices__price'),
    ).order_by('name', 'pk')
    return [{
        'id': str(part.pk),
        'name': part.name,
        'category': component_kind(part),
        'socket': part.socket,
        'memory': part.memory_type,
        'factor': part.form_factor,
        'watts': part.tdp_watts,
        'retail': int(part.retail_minimum * 100) if part.retail_minimum is not None else None,
        'avito': int(avito_price * 100) if avito_price is not None else None,
    } for part, avito_price in catalog_rows(parts)]
