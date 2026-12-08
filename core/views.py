from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Min, Prefetch, Q, prefetch_related_objects
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import BudgetBuildForm, BuildItemFormSet, PCBuildForm
from .models import BuildItem, Category, Component, PCBuild, RetailPrice
from .utils import (
    BUDGET_SOURCES, BudgetCatalog, check_build_compatibility, classify_build,
    component_kind, component_prices, missing_build_parts, parse_avito_prices,
)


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


@require_http_methods(['GET', 'HEAD', 'POST'])
def component_detail(request, pk):
    if request.method == 'POST':
        return _add_component(request, pk)
    component = get_object_or_404(Component.objects.select_related('category'), pk=pk)
    retail_prices = component.retail_prices.order_by('price', 'pk')
    avito_listings = component.avito_listings.order_by('suspicion_score', 'price', 'pk')
    prices = component_prices([pk])
    retail = prices[BuildItem.Source.RETAIL].get(pk)
    avito = prices[BuildItem.Source.AVITO].get(pk)
    retail_markup = None
    if retail is not None and avito is not None:
        if avito > 0:
            retail_markup = max(0, min(50, (retail - avito) * 100 / avito))
        else:
            retail_markup = 50 if retail > avito else 0
    return render(request, 'core/component_detail.html', {
        'component': component,
        'retail_prices': retail_prices,
        'avito_listings': avito_listings,
        'min_retail_price': retail,
        'avg_avito_price': avito,
        'retail_markup': retail_markup,
        'avito_difference': abs(retail - avito) if retail is not None and avito is not None else None,
        'user_builds': request.user.pc_builds.filter(is_saved=True).order_by('-created_at', '-pk')
        if request.user.is_authenticated else (),
    })


@login_required
@csrf_protect
def _add_component(request, pk):
    component = get_object_or_404(Component.objects.select_related('category'), pk=pk)
    source = request.POST.get('source')
    price = component_prices([pk]).get(source, {}).get(pk)
    target = request.POST.get('build', '')
    if price is None or (target != 'new' and not (target.isascii() and target.isdecimal() and len(target) <= 18)):
        messages.error(request, 'Выберите сборку и доступный источник цены.')
        return redirect('component_detail', pk=pk)

    with transaction.atomic():
        if target == 'new':
            build = PCBuild.objects.create(owner=request.user, title=f'Сборка с {component.name}'[:200])
        else:
            build = _get_owned_build(request, int(target), lock=True)
        kind = component_kind(component)
        same_kind = [
            item for item in build.items.select_related('component__category').order_by('pk')
            if component_kind(item.component) == kind
        ]
        item = next((item for item in same_kind if item.component_id == pk and item.source == source), None)
        if item is None:
            same_part = next((item for item in same_kind if item.component_id == pk), None)
            if same_part:
                item = same_part
            elif same_kind and kind not in {'ram', 'ssd'}:
                item = same_kind[0]
            else:
                item = BuildItem(build=build)
        item.component, item.source, item.price = component, source, price
        item.save()
    messages.success(request, f'{component.name} добавлен в сборку «{build.title}».')
    return redirect('build_detail', pk=build.pk)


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


def _build_items_prefetch():
    return Prefetch('items', queryset=BuildItem.objects.select_related('component__category').order_by('pk'))


def _get_owned_build(request, pk, *, lock=False, allow_preview=False):
    queryset = PCBuild.objects.select_for_update() if lock else PCBuild.objects.all()
    if not allow_preview:
        queryset = queryset.filter(is_saved=True)
    build = get_object_or_404(queryset, pk=pk)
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
        components = [item.component for item in items]
        build.warnings = check_build_compatibility(components)
        build.missing_parts = missing_build_parts(components)
        build.purpose = classify_build(components, build.total_price) if not build.warnings else None
        build.retail_total = None
        build.savings = None
        if items and all(item.component_id in retail_prices for item in items):
            build.retail_total = sum(retail_prices[item.component_id] for item in items)
            build.savings = build.retail_total - build.total_price


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def build_list(request):
    budget_form = BudgetBuildForm(
        request.POST if request.method == 'POST' else None,
        initial=request.session.get('autobuild_settings'),
    )
    budget_catalog = BudgetCatalog()
    minimums = {priority: budget_catalog.select(priority)[1] for priority in BUDGET_SOURCES}
    if request.method == 'POST' and budget_form.is_valid():
        priority = budget_form.cleaned_data['priority']
        budget = budget_form.cleaned_data['budget']
        minimum = minimums[priority]
        if minimum is None:
            budget_form.add_error(None, 'Для выбранного источника нет полного совместимого комплекта.')
        elif budget < minimum:
            budget_form.add_error('budget', 'Бюджет ниже минимальной стоимости совместимой сборки.')
        else:
            selection, _ = budget_catalog.select(priority, budget)
            with transaction.atomic():
                build = PCBuild.objects.create(
                    owner=request.user, title='Автосборка по бюджету', is_saved=False,
                )
                BuildItem.objects.bulk_create(
                    BuildItem(build=build, component=part, source=source, price=price)
                    for part, source, price in selection
                )
            request.session['autobuild_settings'] = {'budget': str(budget), 'priority': priority}
            return redirect('build_detail', pk=build.pk)

    builds = list(PCBuild.objects.filter(owner_id=request.user.pk, is_saved=True)
                  .prefetch_related(_build_items_prefetch()).order_by('-created_at', '-pk'))
    _summarize_builds(builds)
    return render(request, 'core/build_list.html', {
        'builds': builds, 'budget_form': budget_form, 'minimums': minimums,
        'minimum_budget': minimums.get(budget_form['priority'].value()),
    })


@login_required
@require_safe
def build_detail(request, pk):
    build = _get_owned_build(request, pk, allow_preview=True)
    prefetch_related_objects([build], _build_items_prefetch())
    _summarize_builds([build])
    return render(request, 'core/build_detail.html', {
        'build': build,
        'items': build.items.all(),
    })


@login_required
@require_POST
def build_save(request, pk):
    build = _get_owned_build(request, pk, allow_preview=True)
    if PCBuild.objects.filter(pk=build.pk, is_saved=False).update(is_saved=True):
        messages.success(request, 'Сборка сохранена в «Мои сборки».')
    return redirect('build_detail', pk=pk)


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

    prices_by_source = component_prices({
        form.instance.component_id for forms in changed_forms.values() for form in forms
    })
    valid = True
    for source, forms in changed_forms.items():
        for form in forms:
            price = prices_by_source[source].get(form.instance.component_id)
            if price is None:
                form.add_error('source', 'Для этой детали нет цены из выбранного источника.')
                valid = False
            else:
                form.instance.price = price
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
    if request.method == 'POST':
        with transaction.atomic():
            return _build_form(request, _get_owned_build(request, pk, lock=True))
    return _build_form(request, _get_owned_build(request, pk))


@login_required
@require_http_methods(['GET', 'POST'])
def build_delete(request, pk):
    build = _get_owned_build(request, pk)
    if request.method == 'POST':
        build.delete()
        return redirect('build_list')
    return render(request, 'core/build_confirm_delete.html', {'build': build})
