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

from . import views_servicos as s  # noqa: E402

urlpatterns += [
    path("fornecedores/", s.fornecedores, name="fornecedores"),
    path("fornecedores/novo/", s.fornecedor_form, name="fornecedor_novo"),
    path("fornecedores/<int:pk>/", s.fornecedor_form, name="fornecedor"),
    path("orcamentos/", s.orcamentos, name="orcamentos"),
    path("orcamentos/novo/", s.orcamento_form, name="orcamento_novo"),
    path("orcamentos/<int:pk>/", s.orcamento_form, name="orcamento"),
    path("orcamentos/<int:pk>/imprimir/", s.orcamento_imprimir, name="orcamento_imprimir"),
    path("orcamentos/<int:pk>/converter/", s.orcamento_converter, name="orcamento_converter"),
    path("servicos/", s.atendimentos, name="atendimentos"),
    path("servicos/agenda/", s.agenda, name="agenda"),
    path("servicos/novo/", s.atendimento_form, name="atendimento_novo"),
    path("servicos/<int:pk>/", s.atendimento_form, name="atendimento"),
    path("servicos/<int:pk>/status/", s.atendimento_status, name="atendimento_status"),
    path("servicos/<int:pk>/material/", s.atendimento_material, name="atendimento_material"),
    path("servicos/<int:pk>/imprimir/", s.atendimento_imprimir, name="atendimento_imprimir"),
    path("os/<int:pk>/peca/", s.os_peca, name="os_peca"),
    path("contratos/", s.contratos, name="contratos"),
    path("contratos/novo/", s.contrato_form, name="contrato_novo"),
    path("contratos/<int:pk>/", s.contrato_form, name="contrato"),
    path("contratos/mensalidades/", s.gerar_mensalidades, name="gerar_mensalidades"),
    path("financeiro/", s.financeiro, name="financeiro"),
    path("financeiro/novo/", s.lancamento_form, name="lancamento_novo"),
    path("financeiro/<int:pk>/", s.lancamento_form, name="lancamento"),
    path("financeiro/<int:pk>/baixar/", s.lancamento_baixar, name="lancamento_baixar"),
    path("garantia/", s.garantia, name="garantia"),
]

from . import views_notas as n  # noqa: E402

urlpatterns += [
    path("notas/", n.notas_lista, name="notas"),
    path("notas/importar/", n.nota_importar, name="nota_importar"),
    path("notas/<int:pk>/", n.nota_conferir, name="nota"),
    path("notas/<int:pk>/descartar/", n.nota_excluir, name="nota_excluir"),
    path("precos/", n.config_precos, name="config_precos"),
]

urlpatterns += [
    path("auditoria/", n.auditoria, name="auditoria"),
    path("auditoria/backup/", n.backup, name="backup"),
]
