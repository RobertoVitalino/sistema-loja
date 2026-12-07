from django.contrib import admin

from .models import Caixa, Cliente, ItemVenda, MovimentoEstoque, OrdemServico, Produto, Venda


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ["codigo", "nome", "categoria", "preco", "estoque", "estoque_minimo", "ativo"]
    list_filter = ["categoria", "servico", "ativo"]
    search_fields = ["nome", "codigo"]


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ["nome", "telefone", "cpf_cnpj", "email"]
    search_fields = ["nome", "telefone", "cpf_cnpj"]


class ItemInline(admin.TabularInline):
    model = ItemVenda
    extra = 0
    readonly_fields = ["produto", "descricao", "quantidade", "preco_unitario", "custo_unitario"]
    can_delete = False


@admin.register(Venda)
class VendaAdmin(admin.ModelAdmin):
    list_display = ["id", "data", "cliente", "vendedor", "forma_pagamento", "total", "status", "nf_status"]
    list_filter = ["status", "forma_pagamento", "nf_status", "vendedor"]
    date_hierarchy = "data"
    inlines = [ItemInline]

    def has_change_permission(self, request, obj=None):
        return False  # vendas só mudam pelo sistema (cancelamento), nunca editadas à mão


@admin.register(OrdemServico)
class OSAdmin(admin.ModelAdmin):
    list_display = ["numero", "cliente", "equipamento", "status", "tecnico", "entrada"]
    list_filter = ["status", "tecnico"]
    search_fields = ["numero", "cliente__nome", "equipamento", "numero_serie"]


@admin.register(MovimentoEstoque)
class MovAdmin(admin.ModelAdmin):
    list_display = ["data", "produto", "tipo", "quantidade", "usuario", "observacao"]
    list_filter = ["tipo"]

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register(Caixa)

from .models import (Atendimento, Contrato, Fornecedor, ItemOrcamento, Lancamento, MaterialAtendimento,  # noqa: E402
                     Orcamento, PecaOS)


class ItemOrcInline(admin.TabularInline):
    model = ItemOrcamento
    extra = 0


@admin.register(Orcamento)
class OrcAdmin(admin.ModelAdmin):
    list_display = ["numero", "cliente", "titulo", "status", "data"]
    list_filter = ["status"]
    inlines = [ItemOrcInline]


class MatInline(admin.TabularInline):
    model = MaterialAtendimento
    extra = 0


@admin.register(Atendimento)
class AtendAdmin(admin.ModelAdmin):
    list_display = ["numero", "cliente", "tipo", "agendado_para", "status"]
    list_filter = ["status", "tipo"]
    inlines = [MatInline]


@admin.register(Lancamento)
class LancAdmin(admin.ModelAdmin):
    list_display = ["vencimento", "descricao", "tipo", "valor", "pago_em"]
    list_filter = ["tipo", "categoria"]


admin.site.register([Fornecedor, Contrato, PecaOS])

from .models import Configuracao, ItemNotaEntrada, MargemCategoria, NotaEntrada, ProdutoFornecedor  # noqa: E402


class ItemNotaInline(admin.TabularInline):
    model = ItemNotaEntrada
    extra = 0


@admin.register(NotaEntrada)
class NotaAdmin(admin.ModelAdmin):
    list_display = ["numero", "fornecedor", "emissao", "valor_total", "status"]
    list_filter = ["status"]
    inlines = [ItemNotaInline]
    exclude = ["xml"]


admin.site.register([Configuracao, MargemCategoria, ProdutoFornecedor])

from .models import Auditoria, SegundoFator, TentativaLogin  # noqa: E402


class SomenteLeitura(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Auditoria)
class AuditoriaAdmin(SomenteLeitura):
    list_display = ["data", "usuario_nome", "acao", "objeto", "ip"]
    list_filter = ["acao"]
    search_fields = ["usuario_nome", "objeto", "detalhe"]


@admin.register(TentativaLogin)
class TentativaAdmin(SomenteLeitura):
    list_display = ["data", "usuario", "ip", "sucesso"]
    list_filter = ["sucesso"]


@admin.register(SegundoFator)
class SegundoFatorAdmin(admin.ModelAdmin):
    """Para quem perdeu o celular: o gerente apaga o registro e a pessoa configura de novo."""
    list_display = ["usuario", "ativo", "criado_em"]
    fields = ["usuario", "ativo", "criado_em"]
    readonly_fields = ["usuario", "ativo", "criado_em"]

    def has_add_permission(self, request):
        return False
