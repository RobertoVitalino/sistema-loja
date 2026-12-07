from django import forms
from django.contrib.auth import get_user_model

from .models import Cliente, OrdemServico, Produto


class Base(forms.ModelForm):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in self.fields.values():
            if isinstance(f.widget, forms.Textarea):
                f.widget.attrs.setdefault("rows", 3)


class ProdutoForm(Base):
    class Meta:
        model = Produto
        fields = ["codigo", "nome", "categoria", "servico", "custo", "preco", "estoque", "estoque_minimo",
                  "garantia_dias", "ncm", "cfop", "unidade", "ativo"]


class ClienteForm(Base):
    class Meta:
        model = Cliente
        fields = ["nome", "telefone", "cpf_cnpj", "email", "endereco", "observacoes"]


class OrdemServicoForm(Base):
    class Meta:
        model = OrdemServico
        fields = ["cliente", "equipamento", "marca_modelo", "numero_serie", "senha_equipamento", "acessorios",
                  "defeito", "diagnostico", "status", "tecnico", "valor_servico", "valor_pecas", "previsao",
                  "garantia_dias", "forma_pagamento"]
        widgets = {"previsao": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["tecnico"].queryset = get_user_model().objects.filter(is_active=True)
        self.fields["tecnico"].label_from_instance = lambda u: u.get_full_name() or u.username


class EntradaEstoqueForm(forms.Form):
    produto = forms.ModelChoiceField(Produto.objects.filter(servico=False, ativo=True))
    quantidade = forms.IntegerField(min_value=1)
    custo = forms.DecimalField(label="novo preço de custo (opcional)", required=False, min_value=0)
    observacao = forms.CharField(label="nota do fornecedor / observação", required=False)


class AjusteEstoqueForm(forms.Form):
    produto = forms.ModelChoiceField(Produto.objects.filter(servico=False))
    contado = forms.IntegerField(label="quantidade contada na prateleira", min_value=0)
    observacao = forms.CharField(label="motivo", required=False)


class AbrirCaixaForm(forms.Form):
    valor_inicial = forms.DecimalField(label="troco inicial (R$)", min_value=0, initial=0)


class FecharCaixaForm(forms.Form):
    valor_contado = forms.DecimalField(label="dinheiro contado na gaveta (R$)", min_value=0)
