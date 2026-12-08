from decimal import Decimal, ROUND_HALF_UP

from django import template
from django.db.models import Avg

from core.models import AvitoListing

register = template.Library()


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
