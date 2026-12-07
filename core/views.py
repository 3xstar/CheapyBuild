from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Min, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import BuildItemFormSet, PCBuildForm
from .models import AvitoListing, BuildItem, Category, Component, PCBuild, RetailPrice
from .utils import check_build_compatibility, parse_avito_prices


def _round_price(price):
    if price is None:
        return None
    return price.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


@require_safe
def catalog(request):
    query = request.GET.get('q', '').strip()
    category_slug = request.GET.get('category', '').strip()
    components = Component.objects.select_related('category').prefetch_related(
        Prefetch('retail_prices', queryset=RetailPrice.objects.order_by('price', 'pk'),
                 to_attr='retail_offers'),
    ).order_by('name', 'pk')
    if query:
        components = components.filter(Q(name__icontains=query) | Q(brand__icontains=query))
    if category_slug:
        components = components.filter(category__slug=category_slug)
    return render(request, 'core/catalog.html', {
        'components': components,
        'categories': Category.objects.order_by('name', 'pk'),
        'q': query,
        'selected_category': category_slug,
    })


@require_safe
def component_detail(request, pk):
    component = get_object_or_404(Component.objects.select_related('category'), pk=pk)
    retail_prices = component.retail_prices.order_by('price', 'pk')
    avito_listings = component.avito_listings.order_by('suspicion_score', 'price', 'pk')
    return render(request, 'core/component_detail.html', {
        'component': component,
        'retail_prices': retail_prices,
        'avito_listings': avito_listings,
        'min_retail_price': retail_prices.aggregate(value=Min('price'))['value'],
        'avg_avito_price': _round_price(
            avito_listings.filter(is_suspicious=False).aggregate(value=Avg('price'))['value']
        ),
    })


@require_POST
@csrf_protect
def refresh_avito(request, pk):
    component = get_object_or_404(Component, pk=pk)
    if parse_avito_prices(component):
        messages.success(request, 'Объявления Авито обновлены.')
    else:
        messages.warning(request, 'Авито недоступно или не вернуло подходящих объявлений. Показаны сохранённые данные.')
    return redirect('component_detail', pk=pk)


@require_http_methods(['GET', 'POST'])
def register(request):
    if request.user.is_authenticated:
        return redirect('build_list')
    form = UserCreationForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect('build_list')
    return render(request, 'registration/register.html', {'form': form})


def _builds_with_items():
    return PCBuild.objects.prefetch_related(Prefetch(
        'items', queryset=BuildItem.objects.select_related('component__category').order_by('pk'),
    ))


def _get_owned_build(request, pk, *, with_items=False):
    builds = _builds_with_items() if with_items else PCBuild.objects.all()
    build = get_object_or_404(builds, pk=pk)
    if build.owner_id != request.user.pk:
        raise PermissionDenied
    return build


def _retail_minimums(component_ids):
    return dict(RetailPrice.objects.filter(component_id__in=component_ids)
                .order_by().values('component_id').annotate(value=Min('price'))
                .values_list('component_id', 'value'))


def _summarize_builds(builds):
    retail_prices = _retail_minimums({item.component_id for build in builds for item in build.items.all()})
    for build in builds:
        items = list(build.items.all())
        build.total_price = sum((item.price for item in items), Decimal('0.00'))
        build.warnings = check_build_compatibility([item.component for item in items])
        build.retail_total = None
        build.savings = None
        if items and all(item.component_id in retail_prices for item in items):
            build.retail_total = sum(retail_prices[item.component_id] for item in items)
            build.savings = build.retail_total - build.total_price


@login_required
@require_safe
def build_list(request):
    builds = list(_builds_with_items().filter(owner_id=request.user.pk).order_by('-created_at', '-pk'))
    _summarize_builds(builds)
    return render(request, 'core/build_list.html', {'builds': builds})


@login_required
@require_safe
def build_detail(request, pk):
    build = _get_owned_build(request, pk, with_items=True)
    _summarize_builds([build])
    return render(request, 'core/build_detail.html', {
        'build': build,
        'items': build.items.all(),
    })


def _set_changed_item_prices(formset):
    # Один существующий объект не должен изменяться несколькими строками формы.
    seen_ids = set()
    for form in formset.initial_forms:
        item_id = form.instance.pk
        if item_id is None or item_id in seen_ids:
            form.add_error(None, 'Недопустимая или повторяющаяся позиция сборки.')
            return False
        seen_ids.add(item_id)

    changed_forms = {BuildItem.Source.RETAIL: [], BuildItem.Source.AVITO: []}
    deleted_forms = formset.deleted_forms
    for form in formset.forms:
        if form in deleted_forms or not {'component', 'source'}.intersection(form.changed_data):
            continue
        changed_forms[form.cleaned_data['source']].append(form)

    retail_ids = {form.instance.component_id for form in changed_forms[BuildItem.Source.RETAIL]}
    avito_ids = {form.instance.component_id for form in changed_forms[BuildItem.Source.AVITO]}
    prices_by_source = {
        BuildItem.Source.RETAIL: _retail_minimums(retail_ids),
        BuildItem.Source.AVITO: dict(AvitoListing.objects.filter(
            component_id__in=avito_ids, is_suspicious=False,
        ).order_by().values('component_id').annotate(value=Avg('price'))
            .values_list('component_id', 'value')),
    }
    valid = True
    for source, forms in changed_forms.items():
        for form in forms:
            price = prices_by_source[source].get(form.instance.component_id)
            if price is None:
                form.add_error('source', 'Для этой детали нет цены из выбранного источника.')
                valid = False
            else:
                form.instance.price = _round_price(price)
    return valid


def _build_form(request, build):
    data = request.POST if request.method == 'POST' else None
    form = PCBuildForm(data, instance=build)
    formset = BuildItemFormSet(data, instance=build)
    if request.method == 'POST':
        form_valid = form.is_valid()
        items_valid = formset.is_valid()
        if items_valid:
            items_valid = _set_changed_item_prices(formset)
        if form_valid and items_valid:
            with transaction.atomic():
                formset.instance = form.save()
                formset.save()
            return redirect('build_detail', pk=build.pk)
    return render(request, 'core/build_form.html', {'form': form, 'formset': formset, 'build': build})


@login_required
@require_http_methods(['GET', 'POST'])
def build_create(request):
    return _build_form(request, PCBuild(owner=request.user))


@login_required
@require_http_methods(['GET', 'POST'])
def build_edit(request, pk):
    return _build_form(request, _get_owned_build(request, pk))


@login_required
@require_http_methods(['GET', 'POST'])
def build_delete(request, pk):
    build = _get_owned_build(request, pk)
    if request.method == 'POST':
        build.delete()
        return redirect('build_list')
    return render(request, 'core/build_confirm_delete.html', {'build': build})
