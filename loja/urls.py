from django.urls import path

from . import views

urlpatterns = [
    path("", views.painel, name="painel"),
    path("caixa/", views.pdv, name="pdv"),
    path("caixa/abrir/", views.abrir_caixa, name="abrir_caixa"),
    path("caixa/fechar/", views.fechar_caixa, name="fechar_caixa"),
    path("caixa/finalizar/", views.finalizar_venda, name="finalizar_venda"),
    path("vendas/", views.vendas, name="vendas"),
    path("vendas/<int:pk>/", views.venda_detalhe, name="venda"),
    path("vendas/<int:pk>/nota/", views.venda_emitir_nota, name="venda_nota"),
    path("vendas/<int:pk>/cancelar/", views.venda_cancelar, name="venda_cancelar"),
    path("produtos/", views.produtos, name="produtos"),
    path("produtos/novo/", views.produto_form, name="produto_novo"),
    path("produtos/<int:pk>/", views.produto_form, name="produto"),
    path("estoque/entrada/", views.entrada_estoque, name="entrada_estoque"),
    path("estoque/ajuste/", views.ajuste_estoque, name="ajuste_estoque"),
    path("estoque/historico/", views.historico_estoque, name="historico_estoque"),
    path("clientes/", views.clientes, name="clientes"),
    path("clientes/novo/", views.cliente_form, name="cliente_novo"),
    path("clientes/<int:pk>/", views.cliente_form, name="cliente"),
    path("os/", views.ordens, name="ordens"),
    path("os/nova/", views.os_form, name="os_nova"),
    path("os/<int:pk>/", views.os_form, name="os"),
    path("os/<int:pk>/avancar/", views.os_avancar, name="os_avancar"),
    path("os/<int:pk>/imprimir/", views.os_imprimir, name="os_imprimir"),
    path("relatorios/", views.relatorios, name="relatorios"),
]
