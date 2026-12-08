from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Category(models.Model):
    name = models.CharField('Название', max_length=100)
    slug = models.SlugField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class Component(models.Model):
    category = models.ForeignKey(
        Category, on_delete=models.CASCADE, related_name='components', verbose_name='Категория'
    )
    name = models.CharField('Название', max_length=200, db_index=True)
    brand = models.CharField('Бренд', max_length=100, db_index=True)
    socket = models.CharField('Сокет', max_length=32, blank=True)
    memory_type = models.CharField('Тип памяти', max_length=16, blank=True)
    tdp_watts = models.PositiveIntegerField('Мощность, Вт', null=True, blank=True)
    form_factor = models.CharField('Форм-фактор', max_length=16, blank=True)
    image_url = models.URLField(blank=True, default="")

    def __str__(self):
        return self.name


class RetailPrice(models.Model):
    component = models.ForeignKey(Component, on_delete=models.CASCADE, related_name='retail_prices')
    store_name = models.CharField('Магазин', max_length=100)
    price = models.DecimalField('Цена', max_digits=12, decimal_places=2)
    url = models.URLField('Ссылка', max_length=500)

    def __str__(self):
        return f'{self.store_name}: {self.price}'


class AvitoListing(models.Model):
    component = models.ForeignKey(Component, on_delete=models.CASCADE, related_name='avito_listings')
    title = models.CharField('Заголовок', max_length=255)
    description = models.TextField('Описание', blank=True)
    price = models.DecimalField('Цена', max_digits=12, decimal_places=2)
    city = models.CharField('Город', max_length=100)
    seller_reviews = models.PositiveIntegerField('Отзывы продавца', null=True, blank=True)
    url = models.URLField('Ссылка', max_length=500)
    suspicion_score = models.IntegerField(
        'Балл подозрительности', default=0, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    suspicion_reason = models.CharField('Причина подозрительности', max_length=255, blank=True)
    is_suspicious = models.BooleanField('Подозрительное объявление', default=False)

    class Meta:
        indexes = [models.Index(fields=['component', 'is_suspicious'], name='avito_component_risk_idx')]
        constraints = [
            models.UniqueConstraint(fields=['component', 'url'], name='avito_component_url_unique'),
            models.CheckConstraint(
                condition=models.Q(suspicion_score__range=(0, 100)),
                name='avito_suspicion_score_range',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(suspicion_score__lt=60, is_suspicious=False)
                    | models.Q(suspicion_score__gte=60, is_suspicious=True)
                ),
                name='avito_suspicion_flag_matches',
            ),
        ]

    def __str__(self):
        return self.title


class PCBuild(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='pc_builds')
    title = models.CharField('Название', max_length=200)
    description = models.TextField('Описание', blank=True)
    created_at = models.DateTimeField('Дата создания', auto_now_add=True)
    is_saved = models.BooleanField(default=True)

    def __str__(self):
        return self.title


class BuildItem(models.Model):
    class Source(models.TextChoices):
        RETAIL = 'retail', 'Магазин'
        AVITO = 'avito', 'Авито'

    build = models.ForeignKey(PCBuild, on_delete=models.CASCADE, related_name='items')
    component = models.ForeignKey(
        Component, on_delete=models.PROTECT, related_name='build_items', verbose_name='Комплектующее'
    )
    source = models.CharField('Источник цены', max_length=6, choices=Source.choices)
    price = models.DecimalField('Цена', max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(source__in=['retail', 'avito']), name='build_item_valid_source'
            )
        ]

    def __str__(self):
        return str(self.component)
