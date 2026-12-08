from django import forms
from django.forms import ModelForm, inlineformset_factory

from .models import BuildItem, Component, PCBuild
from .utils import BUDGET_SOURCES


class BudgetField(forms.DecimalField):
    def to_python(self, value):
        if isinstance(value, str):
            value = ''.join(value.split()).replace(',', '.')
        return super().to_python(value)


class BudgetBuildForm(forms.Form):
    budget = BudgetField(
        label='Максимальный бюджет, ₽', min_value=1, max_digits=13, decimal_places=2,
        widget=forms.TextInput(attrs={'inputmode': 'decimal', 'aria-describedby': 'budget-hint budget-error'}),
    )
    priority = forms.ChoiceField(
        label='Источник цен', choices=BUDGET_SOURCES.items(), initial='mixed',
    )


class PCBuildForm(ModelForm):
    class Meta:
        model = PCBuild
        fields = ('title', 'description')


class BuildItemForm(ModelForm):
    class Meta:
        model = BuildItem
        fields = ('component', 'source')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['component'].queryset = Component.objects.order_by('name', 'pk')


BuildItemFormSet = inlineformset_factory(
    PCBuild,
    BuildItem,
    form=BuildItemForm,
    extra=1,
    can_delete=True,
)
