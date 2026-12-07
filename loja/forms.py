from django import forms
from django.contrib.auth import get_user_model

from .models import (Atendimento, Cliente, Contrato, Fornecedor, ItemOrcamento, Lancamento, Orcamento,
                     OrdemServico, Produto)


class Base(forms.ModelForm):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in self.fields.values():
            if isinstance(f.widget, forms.Textarea):
                f.widget.attrs["rows"] = 3


class ProdutoForm(Base):
    class Meta:
        model = Produto
        fields = ["codigo", "ean", "nome", "categoria", "servico", "custo", "preco", "estoque", "estoque_minimo",
                  "garantia_dias", "controla_serie", "fornecedor", "ncm", "cfop", "unidade", "ativo"]


class ClienteForm(Base):
    class Meta:
        model = Cliente
        fields = ["nome", "telefone", "cpf_cnpj", "email", "endereco", "observacoes"]


class OrdemServicoForm(Base):
    class Meta:
        model = OrdemServico
        fields = ["cliente", "equipamento", "marca_modelo", "numero_serie", "senha_equipamento", "acessorios",
                  "defeito", "diagnostico", "status", "tecnico", "valor_servico", "previsao",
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


def _tecnicos():
    return get_user_model().objects.filter(is_active=True)


class FornecedorForm(Base):
    class Meta:
        model = Fornecedor
        fields = ["nome", "cnpj", "contato", "telefone", "email", "site", "observacoes"]


class OrcamentoForm(Base):
    class Meta:
        model = Orcamento
        fields = ["cliente", "titulo", "validade", "status", "desconto", "condicoes"]
        widgets = {"validade": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


ItensOrcamentoFormSet = forms.inlineformset_factory(
    Orcamento, ItemOrcamento, fields=["produto", "descricao", "quantidade", "preco_unitario"], extra=4,
    can_delete=True)


class AtendimentoForm(Base):
    class Meta:
        model = Atendimento
        fields = ["cliente", "tipo", "agendado_para", "duracao_horas", "tecnicos", "endereco", "contato_local",
                  "descricao", "relatorio", "status", "valor_servico", "deslocamento", "contrato", "garantia_dias",
                  "forma_pagamento"]
        widgets = {"agendado_para": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "tecnicos": forms.CheckboxSelectMultiple}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["tecnicos"].queryset = _tecnicos()
        self.fields["tecnicos"].label_from_instance = lambda u: u.get_full_name() or u.username
        self.fields["contrato"].queryset = Contrato.objects.filter(ativo=True)
        self.fields["endereco"].help_text = "Vazio = endereço do cadastro do cliente"


class ContratoForm(Base):
    class Meta:
        model = Contrato
        fields = ["cliente", "descricao", "valor_mensal", "dia_vencimento", "visitas_mes", "inicio", "fim",
                  "ativo", "observacoes"]
        widgets = {"inicio": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "fim": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class LancamentoForm(Base):
    class Meta:
        model = Lancamento
        fields = ["tipo", "descricao", "categoria", "valor", "vencimento", "pago_em", "forma_pagamento", "cliente",
                  "fornecedor", "observacoes"]
        widgets = {"vencimento": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "pago_em": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class ItemEstoqueForm(forms.Form):
    """Adicionar peça/material do estoque numa OS ou serviço em campo."""
    produto = forms.ModelChoiceField(Produto.objects.filter(ativo=True))
    quantidade = forms.IntegerField(min_value=1, initial=1)
    preco_unitario = forms.DecimalField(label="preço cobrado (vazio = preço de venda)", required=False, min_value=0)
    numero_serie = forms.CharField(label="nº de série", required=False)
