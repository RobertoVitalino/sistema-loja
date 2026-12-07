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
