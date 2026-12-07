from django.forms import ModelForm, inlineformset_factory

from .models import BuildItem, Component, PCBuild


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
